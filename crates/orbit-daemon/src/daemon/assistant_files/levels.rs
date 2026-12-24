//! Each folder's level, «Solo leer» or «Leer y cambiar», as Ajustes sets it:
//! kept in its own encrypted row, lowered at once, raised once the helper has
//! renewed the folder's bookmark without read-only scope. Nothing else asks,
//! expires or switches it: the level is the person's whole decision.
use super::*;
use crate::daemon::store_actor::StoreActor;
use files::{FolderLevel, LevelOrder, LevelRefusal, RenewReply};
use orbit_core::refusal::Resource;

/// The bookmark being renewed to raise `folder_id` to `Change`.
#[derive(Debug)]
pub(super) struct Renewal {
    native_id: String,
    folder_id: String,
    started: Instant,
}

impl FilesHandle {
    /// The levels as they are, every folder `Read` when they could not be read.
    pub(super) fn current_levels(&self) -> FolderLevels {
        match &self.levels {
            Some(Ok(levels)) => levels.clone(),
            Some(Err(_)) | None => FolderLevels::new(),
        }
    }

    /// What Ajustes says beside folder `id`'s level, if anything.
    fn level_state(&self, id: &str) -> Option<LevelState> {
        self.level_states
            .get(id)
            .cloned()
            .or_else(|| match &self.levels {
                Some(Err(cause)) => Some(LevelState::StoredUnreadable {
                    cause: cause.clone(),
                }),
                Some(Ok(_)) | None => None,
            })
    }

    /// The folders as the control topic publishes them.
    pub(in crate::daemon) fn folders_knowledge(&self) -> Knowledge<Vec<FolderView>> {
        let levels = self.current_levels();
        match &self.folders {
            None => Knowledge::Unknown {
                why: TopicPending::NotObservedYet,
            },
            Some(Err(cause)) => Knowledge::Absent {
                refusal: Refusal::StorageFailed {
                    operation: Operation::Files,
                    cause: Some(cause.clone().into()),
                },
            },
            Some(Ok(folders)) => Knowledge::Present {
                value: folders
                    .iter()
                    .map(|folder| FolderView {
                        id: folder.id.clone(),
                        path: folder.path.clone(),
                        access: self
                            .access
                            .get(&folder.id)
                            .cloned()
                            .unwrap_or(FolderAccess::Unknown),
                        level: files::level_of(&levels, &folder.id),
                        level_state: self.level_state(&folder.id).map(LevelState::bounded),
                    })
                    .collect(),
                as_of_ms: None,
            },
        }
    }

    pub(super) async fn store_folders(
        &mut self,
        store: &StoreActor,
        folders: Vec<Folder>,
    ) -> Result<()> {
        let kept = folders.clone();
        store
            .run(move |store| Ok(store.save_assistant_folders(&kept)?))
            .await
            .context("Could not save assistant folders")?;
        self.folders = Some(Ok(folders));
        Ok(())
    }

    /// Keeps `levels`, without any of a folder that is no longer one: an id
    /// that is not a folder is ignored, and not kept either.
    async fn store_levels(&mut self, store: &StoreActor, levels: FolderLevels) -> Result<()> {
        let levels = match &self.folders {
            Some(Ok(folders)) => files::levels_without(&levels, folders),
            Some(Err(_)) | None => levels,
        };
        let kept = levels.clone();
        store
            .run(move |store| Ok(store.save_assistant_folder_levels(&kept)?))
            .await
            .context("Could not save assistant folder levels")?;
        self.levels = Some(Ok(levels));
        Ok(())
    }

    /// The levels without a folder just removed, and nothing more said of it.
    pub(super) async fn forget_level(&mut self, store: &StoreActor, id: &str) -> Result<()> {
        self.level_states.remove(id);
        self.renewal.take_if(|renewal| renewal.folder_id == id);
        let levels = self.current_levels();
        if levels.contains_key(id) {
            self.store_levels(store, files::with_level(&levels, id, FolderLevel::Read))
                .await?;
        }
        Ok(())
    }

    /// `order` for a folder that is one of the user's: lowering is kept at
    /// once; raising asks `helper` for a bookmark without read-only scope,
    /// and is kept when it comes (`on_renewed`). Until then the folder says it
    /// is being renewed, and no other change of level is taken.
    async fn set_level(
        &mut self,
        store: &StoreActor,
        helper: &mut crate::daemon::helper::HelperHandle,
        helper_running: bool,
        folder: &Folder,
        level: FolderLevel,
    ) -> Result<()> {
        if self.renewal.is_some() {
            return Err(Refusal::Busy {
                operation: Operation::Files,
                retry_after_ms: None,
            }
            .into());
        }
        let levels = self.current_levels();
        self.level_states.remove(&folder.id);
        if level == FolderLevel::Read {
            return self
                .store_levels(store, files::with_level(&levels, &folder.id, level))
                .await;
        }
        if files::level_of(&levels, &folder.id) == FolderLevel::Change {
            return Ok(());
        }
        if !helper_running {
            self.refuse_level(&folder.id, LevelRefusal::HelperNotRunning);
            return Ok(());
        }
        let bookmark = FolderBookmark::from(folder);
        let native_id =
            helper.send_files_command("assistant_folder_renew", json!({"folder":bookmark}))?;
        self.renewal = Some(Renewal {
            native_id,
            folder_id: folder.id.clone(),
            started: Instant::now(),
        });
        self.level_states
            .insert(folder.id.clone(), LevelState::Renewing);
        Ok(())
    }

    fn refuse_level(&mut self, id: &str, refusal: LevelRefusal) {
        self.level_states
            .insert(id.to_owned(), LevelState::Refused { refusal });
    }

    pub(super) fn is_renewal(&self, native_id: &str) -> bool {
        self.renewal
            .as_ref()
            .is_some_and(|renewal| renewal.native_id == native_id)
    }

    /// The helper's renewed bookmark: kept with the level, or the refusal
    /// said beside the folder and the level as it was. `false` when what
    /// came could not be saved.
    pub(super) async fn on_renewed(
        &mut self,
        store: &StoreActor,
        response: &NativeResponseFields,
    ) -> bool {
        let Some(renewal) = self.renewal.take() else {
            return true;
        };
        let id = renewal.folder_id;
        match self.renewed_folders(&id, response) {
            Ok(Some(folders)) => {
                let levels = files::with_level(&self.current_levels(), &id, FolderLevel::Change);
                if self.store_folders(store, folders).await.is_err()
                    || self.store_levels(store, levels).await.is_err()
                {
                    self.refuse_level(&id, LevelRefusal::NotSaved);
                    return false;
                }
                self.level_states.remove(&id);
                self.access.insert(id, FolderAccess::Accessible);
            }
            // Removed while the helper renewed it: nothing to keep.
            Ok(None) => {}
            Err(refusal) => self.refuse_level(&id, refusal),
        }
        true
    }

    /// The folders with `id`'s renewed bookmark and path, `None` when it is no
    /// longer one of them.
    fn renewed_folders(
        &self,
        id: &str,
        response: &NativeResponseFields,
    ) -> Result<Option<Vec<Folder>>, LevelRefusal> {
        let failed = |code: &str| LevelRefusal::HelperFailed { code: code.into() };
        if !response.ok {
            let error = response.error.as_ref();
            let cause = error
                .filter(|error| error.code == "assistant_folder_unavailable")
                .and_then(|error| error.detail.as_ref()?.get("cause").cloned())
                .and_then(|cause| serde_json::from_value::<FolderCause>(cause).ok());
            return Err(match cause {
                Some(cause) => LevelRefusal::FolderUnavailable { cause },
                None => failed(error.map_or("helper_reply_invalid", |error| error.code.as_str())),
            });
        }
        let reply = response
            .result
            .as_ref()
            .and_then(|result| {
                decode_result_body::<RenewReply>("assistant_folder_renew", result).ok()
            })
            .ok_or_else(|| failed("helper_reply_invalid"))?;
        let Some(Ok(saved)) = &self.folders else {
            return Err(LevelRefusal::NotSaved);
        };
        if !saved.iter().any(|folder| folder.id == id) {
            return Ok(None);
        }
        let renewed = Folder {
            id: id.to_owned(),
            path: reply.path,
            bookmark_base64: reply.bookmark_base64,
        };
        files::check_folder(&renewed).map_err(|refusal| {
            if let Refusal::FolderUnavailable { cause, .. } = refusal {
                LevelRefusal::FolderUnavailable { cause }
            } else {
                failed(refusal.code().name())
            }
        })?;
        Ok(Some(
            saved
                .iter()
                .map(|folder| {
                    if folder.id == id {
                        renewed.clone()
                    } else {
                        folder.clone()
                    }
                })
                .collect(),
        ))
    }

    /// A renewal the helper has not answered within its bound is refused
    /// with both numbers; the level stays as it was.
    pub(super) fn check_renewal_timeout(&mut self) {
        let expired = self
            .renewal
            .as_ref()
            .is_some_and(|renewal| renewal.started.elapsed() >= REQUEST_TIMEOUT);
        if let Some(renewal) = self.renewal.take_if(|_| expired) {
            let waited_ms =
                u64::try_from(renewal.started.elapsed().as_millis()).unwrap_or(u64::MAX);
            self.refuse_level(
                &renewal.folder_id,
                LevelRefusal::Timeout {
                    waited_ms,
                    deadline_ms: files::HELPER_REQUEST_TIMEOUT_MS,
                },
            );
        }
    }

    /// A helper that went away renews nothing: the level stays as it was.
    pub(super) fn renewal_lost(&mut self, restarted: bool) {
        if let Some(renewal) = self.renewal.take() {
            let refusal = if restarted {
                LevelRefusal::HelperRestarted
            } else {
                LevelRefusal::HelperNotRunning
            };
            self.refuse_level(&renewal.folder_id, refusal);
        }
    }
}

impl Runtime {
    /// `assistant_folder_set_level`: refused for a folder that is not one of
    /// the user's and under the privacy stop; otherwise as `set_level` says.
    pub(in crate::daemon) async fn set_assistant_folder_level(
        &mut self,
        order: LevelOrder,
    ) -> Result<()> {
        let saved = self.saved_folders()?;
        let Some(folder) = saved.iter().find(|folder| folder.id == order.id) else {
            return Err(Refusal::NotFound {
                resource: Resource::Folder,
            }
            .into());
        };
        if order.level == FolderLevel::Change && self.state.privacy_stopped() {
            return Err(Refusal::PrivacyStopped { since_ms: None }.into());
        }
        let helper_running = self.state.capabilities().native_helper();
        self.files
            .set_level(
                &self.store_actor,
                &mut self.helper,
                helper_running,
                folder,
                order.level,
            )
            .await
    }
}
