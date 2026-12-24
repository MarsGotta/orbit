//! Files: the folders the user gave the assistant, and what it may read and
//! change in them.

macro_rules! files_refusals {
    ([$next:ident $(, $rest:ident)*] ; $($entries:tt)*) => {
        $next! { [$($rest),*] ; $($entries)*
            // The assistant asked for a file and the user has given it no folder.
            NoFolders = 43 => "no_folders", retry Retry::AfterFix;
            // The path, as asked and as it resolves on the Mac (links and `..`
            // followed), is in none of the folders. Names them all so the caller can
            // correct its path.
            OutsideFolders = 44 => "outside_folders" {
                path: String,
                resolved: Option<String>,
                folders: Vec<String>,
            }, retry Retry::AfterFix;
            // The folder's bookmark does not open it, and why.
            FolderUnavailable = 45 => "folder_unavailable" {
                path: String,
                cause: crate::assistant_files::FolderCause,
            }, retry Retry::AfterFix;
            // A path inside a folder that cannot be read or changed as asked,
            // and why. A write that stopped part way and could not be undone
            // is the one cause whose effect has to be checked.
            FileUnavailable = 46 => "file_unavailable" {
                path: String,
                cause: crate::assistant_files::FileCause,
            }, retry cause.retry();
            // A PDF or an image over the size Orbit reads, with both sizes.
            FileTooLarge = 47 => "file_too_large" {
                path: String,
                content: crate::assistant_files::ContentKind,
                bytes: u64,
                max_bytes: u64,
            }, retry Retry::AfterFix;
            // A change asked in a folder the person left in «Solo leer»: names
            // the folder and its level, which they can change in Ajustes.
            // Not `outside_folders`: the path is inside one.
            FolderReadOnly = 51 => "folder_read_only" {
                path: String,
                folder: String,
                level: crate::assistant_files::FolderLevel,
            }, retry Retry::AfterFix;
            // The root of a shared folder is never moved, renamed or sent to
            // the Trash: it is the person's choice in Ajustes, not a file in it.
            FolderRoot = 52 => "folder_root" {
                path: String,
            }, retry Retry::AfterFix;
            // A change was sent to the helper and its answer never came: it
            // may or may not have been applied, and is never repeated by Orbit.
            FileChangeUnknown = 53 => "file_change_unknown" {
                path: String,
                cause: crate::assistant_files::ChangeInterruption,
            }, retry Retry::CheckOutcome;
        }
    };
}
pub(super) use files_refusals;
