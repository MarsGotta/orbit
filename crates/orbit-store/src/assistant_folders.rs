//! The folders the user gave the assistant, one encrypted setting, and their
//! levels, another. Each folder carries the macOS bookmark that finds it
//! again; the panel choice that produced it and the level chosen in Ajustes
//! are the user's whole decision, so nothing here expires.
//!
//! The levels are a row of their own (`assistant_folder_levels_v1`, folder id
//! → level) and not a field of each folder, because `Folder` refuses unknown
//! fields: an Orbit that predates levels, opened on this store after going
//! back, would no longer read the folder list. It ignores this row, and sees
//! every folder as read-only.
use crate::{
    Result, Store,
    crypto::OVERHEAD,
    validation::{bounded_json, bounded_setting},
};
use orbit_core::assistant_files::{
    Folder, FolderLevels, MAX_BOOKMARK_BYTES, MAX_FOLDERS, MAX_PATH_BYTES,
};

const CONTEXT: &[u8] = b"orbit:assistant-folders:v1";
const KEY: &str = "assistant_folders_v1";
const LEVELS_CONTEXT: &[u8] = b"orbit:assistant-folder-levels:v1";
const LEVELS_KEY: &str = "assistant_folder_levels_v1";

/// The largest levels row: every folder's id (a UUID, 36 bytes; 64 allows
/// for one chosen elsewhere) with the longest level and the JSON around it.
/// It only refuses a row that cannot be the levels of `MAX_FOLDERS` folders.
const MAX_LEVELS_BYTES: usize = MAX_FOLDERS * (64 + 16) + 2;

/// The largest list a row may hold: every folder at its longest path and
/// bookmark (base64 is 4/3 of it), its id and the JSON around them. It only
/// refuses a row that cannot be this list; it is not a limit the user reaches
/// before `MAX_FOLDERS` does.
const MAX_BYTES: usize =
    MAX_FOLDERS * (MAX_BOOKMARK_BYTES.div_ceil(3) * 4 + MAX_PATH_BYTES * 6 + 256) + 2;

impl Store {
    /// The folders, or none when the user never chose one. A row that cannot
    /// be read is an error, never an empty list.
    pub fn load_assistant_folders(&self) -> Result<Vec<Folder>> {
        let Some(bytes) = bounded_setting(
            &self.connection,
            KEY,
            MAX_BYTES + OVERHEAD,
            "The stored assistant folders",
        )?
        else {
            return Ok(Vec::new());
        };
        let clear = self.cipher.decrypt(CONTEXT, &bytes)?;
        Ok(serde_json::from_slice(&clear)?)
    }

    /// Replaces the whole list; an empty list is kept as such.
    pub fn save_assistant_folders(&mut self, folders: &[Folder]) -> Result<()> {
        let bytes = bounded_json(&folders, MAX_BYTES)?;
        let payload = self.cipher.encrypt(CONTEXT, &bytes)?;
        self.connection.execute(
            "INSERT INTO settings(key,value)VALUES(?1,?2)
            ON CONFLICT(key)DO UPDATE SET value=excluded.value",
            rusqlite::params![KEY, payload],
        )?;
        Ok(())
    }
}

impl Store {
    /// The folders' levels, by id; none when no folder was ever opened to
    /// changes. A row that cannot be read is an error, never «all read»: the
    /// caller decides, and says why.
    pub fn load_assistant_folder_levels(&self) -> Result<FolderLevels> {
        let Some(bytes) = bounded_setting(
            &self.connection,
            LEVELS_KEY,
            MAX_LEVELS_BYTES + OVERHEAD,
            "The stored assistant folder levels",
        )?
        else {
            return Ok(FolderLevels::new());
        };
        let clear = self.cipher.decrypt(LEVELS_CONTEXT, &bytes)?;
        Ok(serde_json::from_slice(&clear)?)
    }

    /// Replaces every level; the folder list is not touched.
    pub fn save_assistant_folder_levels(&mut self, levels: &FolderLevels) -> Result<()> {
        let bytes = bounded_json(levels, MAX_LEVELS_BYTES)?;
        let payload = self.cipher.encrypt(LEVELS_CONTEXT, &bytes)?;
        self.connection.execute(
            "INSERT INTO settings(key,value)VALUES(?1,?2)
            ON CONFLICT(key)DO UPDATE SET value=excluded.value",
            rusqlite::params![LEVELS_KEY, payload],
        )?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use orbit_core::assistant_files::FolderLevel;

    fn folder(index: usize) -> Folder {
        Folder {
            id: format!("00000000-0000-4000-8000-{index:012}"),
            path: format!("/Users/ejemplo/Carpeta{index}"),
            bookmark_base64: "Ym9va21hcms=".into(),
        }
    }

    #[test]
    fn folders_survive_reopening_encrypted_and_none_is_an_empty_list() -> Result<()> {
        let directory = tempfile::tempdir()?;
        {
            let mut store = Store::open(directory.path(), [7; 32])?;
            assert_eq!(store.load_assistant_folders()?, Vec::new());
            store.save_assistant_folders(&[folder(1), folder(2)])?;
        }
        let store = Store::open(directory.path(), [7; 32])?;
        assert_eq!(store.load_assistant_folders()?, vec![folder(1), folder(2)]);
        // The path is not in the database in clear.
        let raw: Vec<u8> = store.connection.query_row(
            "SELECT value FROM settings WHERE key = ?1",
            [KEY],
            |row| row.get(0),
        )?;
        assert!(!raw.windows(8).any(|window| window == b"/Users/e"));
        Ok(())
    }

    fn levels(ids: &[usize]) -> FolderLevels {
        ids.iter()
            .map(|index| (folder(*index).id, FolderLevel::Change))
            .collect()
    }

    #[test]
    fn levels_survive_reopening_encrypted_beside_the_folders() -> Result<()> {
        let directory = tempfile::tempdir()?;
        {
            let mut store = Store::open(directory.path(), [7; 32])?;
            assert_eq!(store.load_assistant_folder_levels()?, FolderLevels::new());
            store.save_assistant_folders(&[folder(1), folder(2)])?;
            store.save_assistant_folder_levels(&levels(&[2]))?;
        }
        let mut store = Store::open(directory.path(), [7; 32])?;
        assert_eq!(store.load_assistant_folder_levels()?, levels(&[2]));
        assert_eq!(store.load_assistant_folders()?, vec![folder(1), folder(2)]);
        // A removed folder's level goes with it, and the folders stay.
        store.save_assistant_folder_levels(&FolderLevels::new())?;
        assert_eq!(store.load_assistant_folder_levels()?, FolderLevels::new());
        assert_eq!(store.load_assistant_folders()?.len(), 2);
        // The longest row fits.
        store.save_assistant_folder_levels(&levels(&(0..MAX_FOLDERS).collect::<Vec<_>>()))?;
        Ok(())
    }

    #[test]
    fn an_unreadable_levels_row_is_an_error_and_leaves_the_folders_readable() -> Result<()> {
        let directory = tempfile::tempdir()?;
        let mut store = Store::open(directory.path(), [7; 32])?;
        store.save_assistant_folders(&[folder(1)])?;
        store.connection.execute(
            "INSERT INTO settings(key,value)VALUES(?1,?2)",
            rusqlite::params![LEVELS_KEY, b"no es una fila cifrada".to_vec()],
        )?;
        assert!(store.load_assistant_folder_levels().is_err());
        assert_eq!(store.load_assistant_folders()?, vec![folder(1)]);
        Ok(())
    }

    /// Going back: Orbit 0.18.4 reads `assistant_folders_v1` into a `Folder`
    /// that refuses unknown fields, and knows no other row of folders. This is
    /// that `Folder`, as it is in 0.18.4, reading the store a newer Orbit left
    /// with levels saved: every folder is there, and none carries a level.
    #[test]
    fn an_orbit_without_levels_still_reads_the_folders_after_levels_were_saved() -> Result<()> {
        #[derive(Debug, PartialEq, serde::Deserialize)]
        #[serde(deny_unknown_fields)]
        struct FolderOf0184 {
            id: String,
            path: String,
            bookmark_base64: String,
        }
        let directory = tempfile::tempdir()?;
        {
            let mut store = Store::open(directory.path(), [7; 32])?;
            store.save_assistant_folders(&[folder(1), folder(2)])?;
            store.save_assistant_folder_levels(&levels(&[1, 2]))?;
        }
        let store = Store::open(directory.path(), [7; 32])?;
        let bytes: Vec<u8> = store.connection.query_row(
            "SELECT value FROM settings WHERE key = ?1",
            [KEY],
            |row| row.get(0),
        )?;
        let old: Vec<FolderOf0184> =
            serde_json::from_slice(&store.cipher.decrypt(CONTEXT, &bytes)?)?;
        assert_eq!(old.len(), 2);
        assert_eq!(old[0].id, folder(1).id);
        assert_eq!(
            (old[0].path.as_str(), old[0].bookmark_base64.as_str()),
            ("/Users/ejemplo/Carpeta1", "Ym9va21hcms=")
        );
        Ok(())
    }

    #[test]
    fn the_longest_list_fits_its_row() -> Result<()> {
        let directory = tempfile::tempdir()?;
        let mut store = Store::open(directory.path(), [7; 32])?;
        let longest: Vec<Folder> = (0..MAX_FOLDERS)
            .map(|index| Folder {
                id: format!("00000000-0000-4000-8000-{index:012}"),
                path: format!("/{}", "\u{01}".repeat(MAX_PATH_BYTES - 1)),
                bookmark_base64: "A".repeat(MAX_BOOKMARK_BYTES.div_ceil(3) * 4),
            })
            .collect();
        store.save_assistant_folders(&longest)?;
        assert_eq!(store.load_assistant_folders()?, longest);
        Ok(())
    }
}
