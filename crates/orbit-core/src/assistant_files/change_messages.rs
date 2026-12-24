//! What the helper is asked and answers when it changes something inside
//! the folders, and what the answer says to the hub.
use super::FolderBookmark;
use serde::{Deserialize, Serialize};

/// How `files_write` writes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WriteMode {
    /// A new file; refused when something is already there.
    Create,
    /// The whole text of a file that exists, at once: written beside it in
    /// the same folder and renamed over it, so a reader sees one or the other.
    Replace,
    /// At the end of a file that exists.
    Append,
}

/// One admitted place for the helper: the folder whose bookmark opens it, the
/// canonical folder it is in and its last name. The helper works from that
/// folder's descriptor while it is still canonical, never through a link.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ChangeTarget {
    pub folder: FolderBookmark,
    pub parent: String,
    pub name: String,
}

/// What a change did, as the helper answers it and the hub receives it.
/// Every path is the canonical one the change reached.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "change", rename_all = "snake_case", deny_unknown_fields)]
pub enum FilesChanged {
    Written {
        path: String,
        mode: WriteMode,
        bytes_written: u64,
        /// The file's size after the write.
        size_bytes: u64,
    },
    FolderMade {
        path: String,
    },
    Moved {
        from: String,
        to: String,
    },
    /// Sent to the Trash, where it is now (`trashed_to`): it can be put back.
    Trashed {
        path: String,
        trashed_to: String,
    },
}

/// Why a change sent to the helper has no answer.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ChangeInterruption {
    /// The helper did not answer within `HELPER_REQUEST_TIMEOUT_MS`.
    Timeout { waited_ms: u64, deadline_ms: u64 },
    /// The helper restarted before answering.
    HelperRestarted,
    /// The helper went away and has not started again.
    HelperGone,
    /// The helper answered with what Orbit cannot read, or with another
    /// change than the one asked.
    ReplyInvalid,
    /// The request ended on the Mac before the helper answered (the privacy
    /// stop, a lost hub); the reply's `interruption` says which.
    Interrupted,
}

/// The helper's answer to `assistant_folder_renew`: a new bookmark of the
/// folder, created without `.securityScopeAllowOnlyReadAccess`, and where the
/// folder is now.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RenewReply {
    pub path: String,
    pub bookmark_base64: String,
}
