//! How far the assistant may go in each folder: read it, or also change it.
//!
//! The level is the person's choice in Ajustes, kept beside the folders and
//! not in them (`assistant_folder_levels_v1`): an Orbit that predates levels
//! still reads the folder list, and sees every folder as read-only. A folder
//! with no level chosen, or whose level cannot be read, is `Read`.
use super::{FolderCause, MAX_FILE_WRITE_BYTES};
use crate::refusal::{Expected, Parameter, Refusal};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

/// «Solo leer» or «Leer y cambiar».
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(rename_all = "snake_case")]
pub enum FolderLevel {
    /// List, search and read.
    #[default]
    Read,
    /// Also create, edit, move, rename and send to the Trash.
    Change,
}

/// Each folder's level, by folder id. An id that is not a folder is ignored.
pub type FolderLevels = BTreeMap<String, FolderLevel>;

/// The level of folder `id`: `Read` when none was chosen.
pub fn level_of(levels: &FolderLevels, id: &str) -> FolderLevel {
    levels.get(id).copied().unwrap_or_default()
}

/// The levels with folder `id` at `level`. `Read` is kept as no entry, so
/// the row holds only the folders the person opened to changes.
pub fn with_level(levels: &FolderLevels, id: &str, level: FolderLevel) -> FolderLevels {
    let mut levels = levels.clone();
    match level {
        FolderLevel::Read => levels.remove(id),
        FolderLevel::Change => levels.insert(id.to_owned(), level),
    };
    levels
}

/// The levels of the folders still kept: one removed takes its level along.
pub fn levels_without(levels: &FolderLevels, kept: &[super::Folder]) -> FolderLevels {
    levels
        .iter()
        .filter(|(id, _)| kept.iter().any(|folder| folder.id == **id))
        .map(|(id, level)| (id.clone(), *level))
        .collect()
}

/// The app's order for one folder's level (`assistant_folder_set_level`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(deny_unknown_fields)]
pub struct LevelOrder {
    pub id: String,
    pub level: FolderLevel,
}

/// What Ajustes says beside a folder's level.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum LevelState {
    /// Raising it to `Change`: the helper is renewing its bookmark. No other
    /// change of level is taken meanwhile.
    Renewing,
    /// The last change to `Change` did not happen; the level is as it was.
    Refused { refusal: LevelRefusal },
    /// The stored levels could not be read: this folder counts as `Read`.
    StoredUnreadable { cause: String },
}

/// The longest text kept in a `LevelState`: the store's cause and a
/// helper's error code, in bytes.
///
/// Protects: the control topic, which carries a state for every folder and
/// holds eight of them at this length beside the rest within its 80 KiB
/// (`maximal_recent_record_fits_the_control_topic_ceiling`). Why 80: the
/// store names its failures in under 70 bytes («encrypted storage could not
/// be authenticated; key or content differs» is the longest), a helper code
/// in under forty. A longer one is replaced by a fixed label, never cut into
/// something that reads as another cause.
pub const MAX_LEVEL_TEXT_BYTES: usize = 80;

impl LevelState {
    /// The state with its text bounded (`MAX_LEVEL_TEXT_BYTES`).
    pub fn bounded(self) -> Self {
        match self {
            Self::StoredUnreadable { cause } if cause.len() > MAX_LEVEL_TEXT_BYTES => {
                Self::StoredUnreadable {
                    cause: "stored_levels_unreadable".into(),
                }
            }
            Self::Refused {
                refusal: LevelRefusal::HelperFailed { code },
            } if code.len() > MAX_LEVEL_TEXT_BYTES => Self::Refused {
                refusal: LevelRefusal::HelperFailed {
                    code: "helper_code_too_long".into(),
                },
            },
            Self::Refused {
                refusal: LevelRefusal::FolderUnavailable { cause },
            } => Self::Refused {
                refusal: LevelRefusal::FolderUnavailable {
                    cause: cause.bounded(),
                },
            },
            other => other,
        }
    }
}

/// Why raising a folder to `Change` did not happen.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum LevelRefusal {
    /// Its bookmark no longer opens it: the folder has to be added again.
    FolderUnavailable { cause: FolderCause },
    /// The helper that renews it is not running.
    HelperNotRunning,
    /// The helper restarted before answering.
    HelperRestarted,
    /// The helper did not answer within its bound.
    Timeout {
        #[cfg_attr(feature = "ts", ts(type = "number"))]
        waited_ms: u64,
        #[cfg_attr(feature = "ts", ts(type = "number"))]
        deadline_ms: u64,
    },
    /// The helper answered with this error code, or with what Orbit does not
    /// read (`helper_reply_invalid`).
    HelperFailed { code: String },
    /// The renewed bookmark or the level could not be saved.
    NotSaved,
}

/// Whether `text` may be written as one `files_write`: at most
/// `MAX_FILE_WRITE_BYTES`, and plain text. A control character other than
/// tab, line feed and carriage return is refused: text files do not hold
/// them, and their JSON escape (six bytes for one) is what the request body's
/// bound in the hub could not cover.
pub fn check_write_text(text: &str) -> Result<(), Refusal> {
    if text.len() > MAX_FILE_WRITE_BYTES {
        return Err(Refusal::InvalidParameter {
            parameter: Parameter::Text,
            expected: Expected::TextLength {
                bytes: text.len() as u64,
                max_bytes: MAX_FILE_WRITE_BYTES as u64,
            },
        });
    }
    if let Some((index, character)) = text
        .char_indices()
        .find(|(_, character)| *character < ' ' && !matches!(character, '\t' | '\n' | '\r'))
    {
        return Err(Refusal::InvalidParameter {
            parameter: Parameter::Text,
            expected: Expected::PlainText {
                code_point: u32::from(character),
                byte_index: index as u64,
            },
        });
    }
    Ok(())
}
