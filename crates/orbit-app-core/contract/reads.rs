use orbit_core::topics::{Knowledge, Page};

/// A paged assistant reply exposed by the desktop commands.
pub type ReadPage<T> = Knowledge<Page<T>>;

#[test]
fn export_read_page() -> Result<(), ts_rs::ExportError> {
    use ts_rs::TS;

    ReadPage::<()>::export_all()
}
