//! Whether a change a request asks for may happen where the helper resolved
//! its path: in a folder at `FolderLevel::Change`, never on a folder's root
//! when it would move it, and never through a link.
use super::admission::{FolderReport, RequestedPath, Said, accessible, holder};
use super::{
    EntryKind, FileCause, Folder, FolderLevel, FolderLevels, MAX_NAME_BYTES, WriteMode, level_of,
};
use crate::refusal::{Expected, Parameter, Refusal};

/// What a change asks of one of its paths.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Changing {
    Write(WriteMode),
    MakeFolder,
    /// What a move takes from where it is.
    MoveFrom,
    /// Where a move puts it.
    MoveTo,
    Trash,
}

/// A path a change may reach, with what the helper works from.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AdmittedChange {
    /// The folder that holds it, by id: the innermost, with nested folders.
    pub folder: String,
    /// `parent` and `name` together.
    pub path: String,
    /// The canonical folder it is in.
    pub parent: String,
    pub name: String,
}

/// The last name of a path a change reaches, or why it cannot be one: not
/// empty (a path ending in `/`), not `.` or `..`, at most `MAX_NAME_BYTES`.
pub fn change_name(path: &str) -> Result<&str, Refusal> {
    let name = path.rsplit('/').next().unwrap_or(path);
    if name.is_empty() || name == "." || name == ".." || name.len() > MAX_NAME_BYTES {
        return Err(Refusal::InvalidParameter {
            parameter: Parameter::Request,
            expected: Expected::FileName {
                bytes: name.len() as u64,
                max_bytes: MAX_NAME_BYTES as u64,
            },
        });
    }
    Ok(name)
}

fn joined(parent: &str, name: &str) -> String {
    format!("{}/{name}", parent.trim_end_matches('/'))
}

/// The decision for one path of a change, on the folders as the helper found
/// them and the levels the person chose (`level_of`: none is `Read`).
///
/// The path is where the helper resolved its folder (links and `..`
/// followed) and then its last name, not followed. Outside the folders the
/// refusal is the one a read gets, and says nothing more of what exists. In
/// a folder at `Read`, the refusal names that folder and its level. The root
/// of a folder is never moved or sent to the Trash.
pub fn admit_change(
    changing: Changing,
    requested_path: &str,
    saved: &[Folder],
    levels: &FolderLevels,
    reports: &[FolderReport],
    entry: Option<&RequestedPath>,
) -> Result<AdmittedChange, Refusal> {
    let said = Said::new(requested_path, saved, reports);
    let name = change_name(requested_path)?;
    let entry = entry.ok_or(Refusal::HelperReplyInvalid {
        field: "entries".into(),
        expected: "assistant_folders.entries".into(),
        received_type: "absent".into(),
    })?;
    let (path, kind) = match entry {
        RequestedPath::Found { path, kind, .. } => (path.clone(), Some(*kind)),
        RequestedPath::ParentFound { parent } => (joined(parent, name), None),
        RequestedPath::NotFound => return Err(said.not_found(FileCause::ParentNotFound)),
        RequestedPath::Unavailable { cause } => return Err(said.unavailable(cause)),
    };
    let Some((folder, root)) = holder(&path, reports) else {
        return Err(said.outside_from(&path));
    };
    let level = level_of(levels, folder);
    if level == FolderLevel::Read {
        return Err(Refusal::FolderReadOnly {
            path: requested_path.to_owned(),
            folder: root.to_owned(),
            level,
        });
    }
    if matches!(changing, Changing::MoveFrom | Changing::Trash)
        && accessible(reports).any(|(_, root)| root == path)
    {
        return Err(Refusal::FolderRoot {
            path: requested_path.to_owned(),
        });
    }
    if let Some(cause) = wrong_entry(changing, kind) {
        return Err(said.file(cause));
    }
    let (parent, name) = path.rsplit_once('/').unwrap_or(("", name));
    Ok(AdmittedChange {
        folder: folder.to_owned(),
        parent: if parent.is_empty() {
            "/".into()
        } else {
            parent.to_owned()
        },
        name: name.to_owned(),
        path,
    })
}

/// What is (`Some`) or is not (`None`) at the path, against what the change
/// needs there: something new goes where nothing is, an edit needs a file,
/// a move or the Trash a file or a folder. A link is never changed.
fn wrong_entry(changing: Changing, kind: Option<EntryKind>) -> Option<FileCause> {
    match (changing, kind) {
        (_, Some(EntryKind::Link)) => Some(FileCause::Link),
        (
            Changing::Write(WriteMode::Create) | Changing::MakeFolder | Changing::MoveTo,
            Some(EntryKind::File | EntryKind::Folder | EntryKind::Other),
        ) => Some(FileCause::AlreadyExists),
        (Changing::Write(WriteMode::Create) | Changing::MakeFolder | Changing::MoveTo, None) => {
            None
        }
        (
            Changing::Write(WriteMode::Replace | WriteMode::Append)
            | Changing::MoveFrom
            | Changing::Trash,
            None,
        ) => Some(FileCause::NotFound),
        (Changing::Write(WriteMode::Replace | WriteMode::Append), Some(EntryKind::File)) => None,
        (
            Changing::Write(WriteMode::Replace | WriteMode::Append),
            Some(EntryKind::Folder | EntryKind::Other),
        ) => Some(FileCause::NotAFile),
        (Changing::MoveFrom | Changing::Trash, Some(EntryKind::File | EntryKind::Folder)) => None,
        (Changing::MoveFrom | Changing::Trash, Some(EntryKind::Other)) => Some(FileCause::NotAFile),
    }
}
