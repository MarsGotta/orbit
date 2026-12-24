//! Changes in the folders: decided on the folders as the helper found them
//! and the level the person chose for each, without a disk. Invented folders.
use super::super::*;
use crate::refusal::{Expected, Parameter, Refusal};

const NUBARIA: &str = "/Users/ana/Proyectos/Nubaria";
const ARCHIVO: &str = "/Users/ana/Archivo";

fn folder(id: &str, path: &str) -> Folder {
    Folder {
        id: id.into(),
        path: path.into(),
        bookmark_base64: "Ym9va21hcms=".into(),
    }
}

fn saved() -> Vec<Folder> {
    vec![folder("nubaria", NUBARIA), folder("archivo", ARCHIVO)]
}

fn open(id: &str, path: &str) -> FolderReport {
    FolderReport::Accessible {
        id: id.into(),
        path: path.into(),
        renewed_bookmark_base64: None,
    }
}

fn reports() -> Vec<FolderReport> {
    vec![open("nubaria", NUBARIA), open("archivo", ARCHIVO)]
}

/// Nubaria at «Leer y cambiar», Archivo at none (so «Solo leer»).
fn levels() -> FolderLevels {
    with_level(&FolderLevels::new(), "nubaria", FolderLevel::Change)
}

fn found(path: &str, kind: EntryKind) -> RequestedPath {
    RequestedPath::Found {
        path: path.into(),
        kind,
        size_bytes: 12,
        modified_ms: None,
    }
}

fn parent(path: &str) -> RequestedPath {
    RequestedPath::ParentFound {
        parent: path.into(),
    }
}

fn decide(changing: Changing, path: &str, entry: RequestedPath) -> Result<AdmittedChange, Refusal> {
    admit_change(
        changing,
        path,
        &saved(),
        &levels(),
        &reports(),
        Some(&entry),
    )
}

#[test]
fn every_change_inside_a_folder_at_change_is_admitted_with_where_the_helper_works() {
    let new = format!("{NUBARIA}/notas/acta.md");
    for changing in [
        Changing::Write(WriteMode::Create),
        Changing::MakeFolder,
        Changing::MoveTo,
    ] {
        assert_eq!(
            decide(changing, &new, parent(&format!("{NUBARIA}/notas"))),
            Ok(AdmittedChange {
                folder: "nubaria".into(),
                path: new.clone(),
                parent: format!("{NUBARIA}/notas"),
                name: "acta.md".into(),
            }),
            "{changing:?}"
        );
    }
    let plan = format!("{NUBARIA}/plan.md");
    for changing in [
        Changing::Write(WriteMode::Replace),
        Changing::Write(WriteMode::Append),
        Changing::MoveFrom,
        Changing::Trash,
    ] {
        let admitted = decide(changing, &plan, found(&plan, EntryKind::File));
        assert_eq!(
            admitted.map(|admitted| (admitted.parent, admitted.name)),
            Ok((NUBARIA.to_owned(), "plan.md".to_owned())),
            "{changing:?}"
        );
    }
    // A folder is moved and sent to the Trash like a file.
    let notes = format!("{NUBARIA}/notas");
    assert!(decide(Changing::Trash, &notes, found(&notes, EntryKind::Folder)).is_ok());
}

#[test]
fn a_folder_at_read_refuses_every_change_naming_the_folder_and_its_level() {
    let path = format!("{ARCHIVO}/2026/informe.md");
    let refusal = Refusal::FolderReadOnly {
        path: path.clone(),
        folder: ARCHIVO.into(),
        level: FolderLevel::Read,
    };
    assert_eq!(
        decide(
            Changing::Write(WriteMode::Create),
            &path,
            parent(&format!("{ARCHIVO}/2026"))
        ),
        Err(refusal.clone())
    );
    assert_eq!(
        decide(Changing::Trash, &path, found(&path, EntryKind::File)),
        Err(refusal)
    );
}

#[test]
fn a_folder_with_no_level_chosen_is_read_only() {
    assert_eq!(level_of(&FolderLevels::new(), "nubaria"), FolderLevel::Read);
    let path = format!("{NUBARIA}/plan.md");
    assert!(matches!(
        admit_change(
            Changing::Write(WriteMode::Replace),
            &path,
            &saved(),
            &FolderLevels::new(),
            &reports(),
            Some(&found(&path, EntryKind::File)),
        ),
        Err(Refusal::FolderReadOnly { .. })
    ));
}

#[test]
fn a_change_outside_every_folder_is_the_refusal_a_read_gets() {
    let path = "/Users/ana/Privado/claves.txt";
    assert_eq!(
        decide(
            Changing::Write(WriteMode::Create),
            path,
            parent("/Users/ana/Privado")
        ),
        Err(Refusal::OutsideFolders {
            path: path.into(),
            resolved: None,
            folders: vec![NUBARIA.into(), ARCHIVO.into()],
        })
    );
    // Written inside, led out by a link on the way: told where it led.
    let through = format!("{NUBARIA}/atajo/claves.txt");
    assert_eq!(
        decide(
            Changing::Write(WriteMode::Create),
            &through,
            parent("/Users/ana/Privado")
        ),
        Err(Refusal::OutsideFolders {
            path: through.clone(),
            resolved: Some(path.into()),
            folders: vec![NUBARIA.into(), ARCHIVO.into()],
        })
    );
}

#[test]
fn the_root_of_a_folder_is_never_moved_nor_sent_to_the_trash() {
    for changing in [Changing::MoveFrom, Changing::Trash] {
        assert_eq!(
            decide(changing, NUBARIA, found(NUBARIA, EntryKind::Folder)),
            Err(Refusal::FolderRoot {
                path: NUBARIA.into()
            }),
            "{changing:?}"
        );
    }
    // Nor written over: it already is.
    assert_eq!(
        decide(
            Changing::MakeFolder,
            NUBARIA,
            found(NUBARIA, EntryKind::Folder)
        ),
        Err(Refusal::FileUnavailable {
            path: NUBARIA.into(),
            cause: FileCause::AlreadyExists
        })
    );
}

#[test]
fn a_parent_that_does_not_exist_is_said_inside_a_folder_and_outside_is_outside() {
    let inside = format!("{NUBARIA}/no-existe/acta.md");
    assert_eq!(
        decide(
            Changing::Write(WriteMode::Create),
            &inside,
            RequestedPath::NotFound
        ),
        Err(Refusal::FileUnavailable {
            path: inside,
            cause: FileCause::ParentNotFound
        })
    );
    assert!(matches!(
        decide(
            Changing::MakeFolder,
            "/Users/ana/Otra/nueva",
            RequestedPath::NotFound
        ),
        Err(Refusal::OutsideFolders { resolved: None, .. })
    ));
}

#[test]
fn an_invalid_last_name_is_refused_before_the_helper_with_its_bytes() {
    for path in [
        format!("{NUBARIA}/"),
        format!("{NUBARIA}/."),
        format!("{NUBARIA}/.."),
        format!("{NUBARIA}/{}", "n".repeat(MAX_NAME_BYTES + 1)),
    ] {
        let bytes = path.rsplit('/').next().map_or(0, str::len) as u64;
        assert_eq!(
            change_name(&path),
            Err(Refusal::InvalidParameter {
                parameter: Parameter::Request,
                expected: Expected::FileName {
                    bytes,
                    max_bytes: MAX_NAME_BYTES as u64,
                },
            }),
            "{path}"
        );
    }
    let longest = format!("{NUBARIA}/{}", "n".repeat(MAX_NAME_BYTES));
    assert_eq!(change_name(&longest).map(str::len), Ok(MAX_NAME_BYTES));
}

#[test]
fn a_move_needs_both_paths_in_folders_at_change() {
    let from = format!("{NUBARIA}/plan.md");
    let to = format!("{ARCHIVO}/plan.md");
    assert!(decide(Changing::MoveFrom, &from, found(&from, EntryKind::File)).is_ok());
    assert_eq!(
        decide(Changing::MoveTo, &to, parent(ARCHIVO)),
        Err(Refusal::FolderReadOnly {
            path: to,
            folder: ARCHIVO.into(),
            level: FolderLevel::Read,
        })
    );
}

#[test]
fn nothing_new_goes_over_what_is_there_and_nothing_is_changed_through_a_link() {
    let plan = format!("{NUBARIA}/plan.md");
    for changing in [
        Changing::Write(WriteMode::Create),
        Changing::MakeFolder,
        Changing::MoveTo,
    ] {
        assert_eq!(
            decide(changing, &plan, found(&plan, EntryKind::File)),
            Err(Refusal::FileUnavailable {
                path: plan.clone(),
                cause: FileCause::AlreadyExists
            }),
            "{changing:?}"
        );
    }
    let link = format!("{NUBARIA}/atajo");
    for changing in [
        Changing::Write(WriteMode::Append),
        Changing::MoveFrom,
        Changing::Trash,
        Changing::Write(WriteMode::Create),
    ] {
        assert_eq!(
            decide(changing, &link, found(&link, EntryKind::Link)),
            Err(Refusal::FileUnavailable {
                path: link.clone(),
                cause: FileCause::Link
            }),
            "{changing:?}"
        );
    }
    let notes = format!("{NUBARIA}/notas");
    assert_eq!(
        decide(
            Changing::Write(WriteMode::Replace),
            &notes,
            found(&notes, EntryKind::Folder)
        ),
        Err(Refusal::FileUnavailable {
            path: notes,
            cause: FileCause::NotAFile
        })
    );
    assert_eq!(
        decide(Changing::Write(WriteMode::Append), &plan, parent(NUBARIA)),
        Err(Refusal::FileUnavailable {
            path: plan,
            cause: FileCause::NotFound
        })
    );
}

#[test]
fn text_of_48000_bytes_is_written_and_48001_is_refused_with_both_numbers() {
    assert_eq!(check_write_text(&"a".repeat(MAX_FILE_WRITE_BYTES)), Ok(()));
    assert_eq!(MAX_FILE_WRITE_BYTES, 48_000);
    assert_eq!(MAX_FILE_WRITE_BYTES as u32, MAX_TEXT_PAGE_BYTES);
    assert_eq!(
        check_write_text(&"a".repeat(MAX_FILE_WRITE_BYTES + 1)),
        Err(Refusal::InvalidParameter {
            parameter: Parameter::Text,
            expected: Expected::TextLength {
                bytes: 48_001,
                max_bytes: 48_000,
            },
        })
    );
    // Prose with tabs, line ends and any letter is text; a control
    // character is not, and the refusal says which and where.
    assert_eq!(check_write_text("Acta\tñ\r\nfin 🎉"), Ok(()));
    assert_eq!(
        check_write_text("ab\u{1}c"),
        Err(Refusal::InvalidParameter {
            parameter: Parameter::Text,
            expected: Expected::PlainText {
                code_point: 1,
                byte_index: 2,
            },
        })
    );
    assert!(check_write_text("a\0").is_err());
}

#[test]
fn a_removed_folder_takes_its_level_along_and_read_is_kept_as_no_entry() {
    let both = with_level(&levels(), "archivo", FolderLevel::Change);
    assert_eq!(both.len(), 2);
    let kept = levels_without(&both, &[folder("archivo", ARCHIVO)]);
    assert_eq!(kept.keys().collect::<Vec<_>>(), vec!["archivo"]);
    assert!(with_level(&kept, "archivo", FolderLevel::Read).is_empty());
}

#[test]
fn a_change_result_and_the_level_travel_as_the_contracts_say() -> Result<(), serde_json::Error> {
    let written = FilesChanged::Written {
        path: format!("{NUBARIA}/acta.md"),
        mode: WriteMode::Append,
        bytes_written: 5,
        size_bytes: 12,
    };
    assert_eq!(
        serde_json::to_value(&written)?,
        serde_json::json!({"change":"written","path":format!("{NUBARIA}/acta.md"),
            "mode":"append","bytes_written":5,"size_bytes":12})
    );
    let trashed: FilesChanged = serde_json::from_value(serde_json::json!({"change":"trashed",
        "path":format!("{NUBARIA}/viejo.md"),"trashed_to":"/Users/ana/.Trash/viejo.md"}))?;
    assert!(matches!(trashed, FilesChanged::Trashed { .. }));
    assert_eq!(serde_json::to_value(FolderLevel::Change)?, "change");
    assert_eq!(
        serde_json::to_value(Refusal::FolderReadOnly {
            path: format!("{ARCHIVO}/x.md"),
            folder: ARCHIVO.into(),
            level: FolderLevel::Read,
        })?,
        serde_json::json!({"code":"folder_read_only","path":format!("{ARCHIVO}/x.md"),
            "folder":ARCHIVO,"level":"read","retry":{"kind":"after_fix"}})
    );
    // A change whose answer was lost is the one to check, never to repeat.
    let unknown = Refusal::FileChangeUnknown {
        path: format!("{NUBARIA}/acta.md"),
        cause: ChangeInterruption::Timeout {
            waited_ms: 20_000,
            deadline_ms: 20_000,
        },
    };
    assert_eq!(
        serde_json::to_value(&unknown)?["retry"]["kind"],
        "check_outcome"
    );
    let partly = Refusal::FileUnavailable {
        path: format!("{NUBARIA}/acta.md"),
        cause: FileCause::PartlyWritten {
            written_bytes: 4096,
            errno: 28,
        },
    };
    assert_eq!(
        serde_json::to_value(&partly)?["retry"]["kind"],
        "check_outcome"
    );
    Ok(())
}
