//! A change in the folders: checked before the helper hears of it, admitted
//! on each folder's level once the helper resolved its paths, handed to the
//! helper, and its answer passed on as it came. Once the change is with the
//! helper, an answer that does not come is `file_change_unknown`: it may have
//! been applied, so it is never repeated and never called refused.
use super::*;
use files::{ChangeTarget, Changing, FilesChanged};

/// The ask of a change request, its paths, last names and text checked.
pub(super) fn ask(request: &BridgeRequest) -> Result<FilesAsk, Refusal> {
    let ask = match request {
        BridgeRequest::FilesWrite { parameters } => {
            files::check_write_text(&parameters.text)?;
            FilesAsk::Write {
                path: parameters.path.clone(),
                text: parameters.text.clone(),
                mode: parameters.mode,
            }
        }
        BridgeRequest::FilesMakeFolder { parameters } => FilesAsk::MakeFolder {
            path: parameters.path.clone(),
        },
        BridgeRequest::FilesMove { parameters } => FilesAsk::Move {
            from: parameters.from.clone(),
            to: parameters.to.clone(),
        },
        BridgeRequest::FilesTrash { parameters } => FilesAsk::Trash {
            path: parameters.path.clone(),
        },
        BridgeRequest::Screenshot { .. }
        | BridgeRequest::ScreenSources { .. }
        | BridgeRequest::SelectedText { .. }
        | BridgeRequest::ControlTools { .. }
        | BridgeRequest::PerformAction { .. }
        | BridgeRequest::CalendarRead { .. }
        | BridgeRequest::FilesList { .. }
        | BridgeRequest::FilesSearch { .. }
        | BridgeRequest::FilesRead { .. } => {
            return Err(Refusal::InvalidParameter {
                parameter: Parameter::Request,
                expected: Expected::ValidIdentifier,
            });
        }
    };
    for (_, path) in changing(&ask) {
        files::check_requested_path(path)?;
        files::change_name(path)?;
    }
    Ok(ask)
}

/// What a change asks of each of its paths, in order; none for a read.
pub(super) fn changing(ask: &FilesAsk) -> Vec<(Changing, &str)> {
    match ask {
        FilesAsk::Write { path, mode, .. } => vec![(Changing::Write(*mode), path)],
        FilesAsk::MakeFolder { path } => vec![(Changing::MakeFolder, path)],
        FilesAsk::Move { from, to } => vec![(Changing::MoveFrom, from), (Changing::MoveTo, to)],
        FilesAsk::Trash { path } => vec![(Changing::Trash, path)],
        FilesAsk::List { .. } | FilesAsk::Search { .. } | FilesAsk::Read { .. } => Vec::new(),
    }
}

/// The paths the helper resolves to their folder for a change.
pub(super) fn entries(ask: &FilesAsk) -> Vec<&str> {
    changing(ask).into_iter().map(|(_, path)| path).collect()
}

/// For a request whose change is with the helper, the refusal that says its
/// outcome is unknown, and why; `None` for any other request or stage.
pub(super) fn unknown(
    request: &InFlight,
    cause: impl FnOnce() -> ChangeInterruption,
) -> Option<Refusal> {
    matches!(request.stage, Stage::Changing { .. }).then(|| Refusal::FileChangeUnknown {
        path: request.ask.path().unwrap_or_default().to_owned(),
        cause: cause(),
    })
}

/// Where the helper works for one admitted path.
fn target(request: &InFlight, admitted: &AdmittedChange) -> Result<ChangeTarget, Refusal> {
    let folder = steps::bookmark(request, &admitted.folder).ok_or(Refusal::HelperReplyInvalid {
        field: "assistant_folders.folders.id".into(),
        expected: "a folder of the request".into(),
        received_type: "unknown_id".into(),
    })?;
    Ok(ChangeTarget {
        folder,
        parent: admitted.parent.clone(),
        name: admitted.name.clone(),
    })
}

/// The change admitted on the folders the helper resolved and the levels as
/// they are now, and the helper's order for it.
pub(super) fn order_change(
    request: &InFlight,
    reply: &FoldersReply,
    levels: &FolderLevels,
) -> Result<(&'static str, Value, Vec<AdmittedChange>), Refusal> {
    let admitted = changing(&request.ask)
        .into_iter()
        .enumerate()
        .map(|(index, (changing, path))| {
            files::admit_change(
                changing,
                path,
                &request.saved,
                levels,
                &reply.folders,
                reply.entries.get(index),
            )
        })
        .collect::<Result<Vec<_>, _>>()?;
    let first = admitted.first().ok_or(Refusal::HelperReplyInvalid {
        field: "entries".into(),
        expected: "assistant_folders.entries".into(),
        received_type: "absent".into(),
    })?;
    let first_target = target(request, first)?;
    let (name, fields) = match &request.ask {
        FilesAsk::Write { text, mode, .. } => (
            "assistant_files_write",
            json!({"target":first_target,"text":text,"mode":mode}),
        ),
        FilesAsk::MakeFolder { .. } => (
            "assistant_files_make_folder",
            json!({"target":first_target}),
        ),
        FilesAsk::Move { .. } => {
            let to = admitted.get(1).ok_or(Refusal::HelperReplyInvalid {
                field: "entries".into(),
                expected: "assistant_folders.entries".into(),
                received_type: "one_entry".into(),
            })?;
            (
                "assistant_files_move",
                json!({"from":first_target,"to":target(request, to)?}),
            )
        }
        FilesAsk::Trash { .. } => ("assistant_files_trash", json!({"target":first_target})),
        FilesAsk::List { .. } | FilesAsk::Search { .. } | FilesAsk::Read { .. } => {
            return Err(Refusal::InvalidParameter {
                parameter: Parameter::Request,
                expected: Expected::ValidSelection,
            });
        }
    };
    Ok((name, fields, admitted))
}

/// Whether what the helper says it did is the change that was asked, at the
/// paths that were admitted.
fn answers(ask: &FilesAsk, admitted: &[AdmittedChange], changed: &FilesChanged) -> bool {
    let at = |index: usize, path: &str| admitted.get(index).is_some_and(|one| one.path == path);
    match (ask, changed) {
        (
            FilesAsk::Write { mode, .. },
            FilesChanged::Written {
                path, mode: done, ..
            },
        ) => mode == done && at(0, path),
        (FilesAsk::MakeFolder { .. }, FilesChanged::FolderMade { path })
        | (FilesAsk::Trash { .. }, FilesChanged::Trashed { path, .. }) => at(0, path),
        (FilesAsk::Move { .. }, FilesChanged::Moved { from, to }) => at(0, from) && at(1, to),
        (
            FilesAsk::Write { .. }
            | FilesAsk::MakeFolder { .. }
            | FilesAsk::Move { .. }
            | FilesAsk::Trash { .. }
            | FilesAsk::List { .. }
            | FilesAsk::Search { .. }
            | FilesAsk::Read { .. },
            _,
        ) => false,
    }
}

impl FilesHandle {
    /// For request `ask_id`, released on the Mac (the privacy stop, a lost
    /// hub) while its change is with the helper: the refusal that says its
    /// outcome is unknown.
    pub(in crate::daemon) fn change_left_unknown(&self, ask_id: &str) -> Option<Refusal> {
        self.request
            .as_ref()
            .filter(|request| request.ask_id == ask_id)
            .and_then(|request| unknown(request, || ChangeInterruption::Interrupted))
    }
}

impl FilesHandle {
    /// The second step of a change, once its paths are resolved: admitted on
    /// the levels as they are now and handed to `helper`.
    pub(super) fn start_change(
        &mut self,
        helper: &mut crate::daemon::helper::HelperHandle,
        request: &InFlight,
        reply: &FoldersReply,
    ) -> Result<(), Refusal> {
        let levels = self.current_levels();
        let (name, fields, changes) = order_change(request, reply, &levels)?;
        let native_id = helper.send_files_command(name, fields)?;
        self.request = Some(InFlight {
            native_id,
            stage: Stage::Changing { changes },
            ..request.clone()
        });
        Ok(())
    }
}

/// The helper's answer to a change, passed on as it came: a folder removed
/// meanwhile does not undo what was done in it.
pub(super) fn changed(
    request: &InFlight,
    changes: &[AdmittedChange],
    response: &NativeResponseFields,
) -> Result<BridgeResult, Refusal> {
    if let Some(refusal) = Runtime::helper_refusal(request, response) {
        return Err(refusal);
    }
    // The helper had the change: an answer Orbit cannot read leaves it as
    // unknown as one that never came.
    let unreadable = || Refusal::FileChangeUnknown {
        path: request.ask.path().unwrap_or_default().to_owned(),
        cause: ChangeInterruption::ReplyInvalid,
    };
    response
        .result
        .as_ref()
        .and_then(|result| {
            decode_result_body::<FilesChanged>("assistant_files_change", result).ok()
        })
        .filter(|changed| answers(&request.ask, changes, changed))
        .map(BridgeResult::FilesChanged)
        .ok_or_else(unreadable)
}
