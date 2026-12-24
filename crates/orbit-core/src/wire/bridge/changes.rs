//! The parameters of the four requests that change the assistant's folders.
//! Each is checked again on the Mac before the helper hears of it: the path
//! (`assistant_files::check_requested_path`), its last name (`change_name`)
//! and the text (`check_write_text`).
use crate::assistant_files::WriteMode;
use serde::{Deserialize, Serialize};

/// `text` written to `path` as `mode` says.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FilesWriteParameters {
    pub path: String,
    pub text: String,
    pub mode: WriteMode,
}

/// A new folder at `path`, inside a folder that exists.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FilesMakeFolderParameters {
    pub path: String,
}

/// What is at `from` moved or renamed to `to`, where nothing is.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FilesMoveParameters {
    pub from: String,
    pub to: String,
}

/// What is at `path` sent to the Trash.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FilesTrashParameters {
    pub path: String,
}
