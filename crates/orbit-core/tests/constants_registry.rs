#![allow(clippy::expect_used)]
#[path = "../examples/export_constants.rs"]
mod export_constants;

use std::collections::BTreeSet;

#[test]
fn registry_matches_rust() {
    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../contracts/constants.json");
    let source = std::fs::read_to_string(&path).expect("registry is checked in");
    let entries: Vec<serde_json::Value> = serde_json::from_str(&source).expect("registry parses");
    let names = entries
        .iter()
        .map(|entry| entry["name"].as_str().expect("name"))
        .collect::<BTreeSet<_>>();
    assert_eq!(names.len(), entries.len(), "each resource needs one name");
    assert!(entries.iter().all(|entry| {
        let valid_value = if entry["unit"] == "path" {
            entry["value"]
                .as_str()
                .is_some_and(|value| !value.is_empty())
        } else if entry["unit"] == "url" {
            entry["value"]
                .as_str()
                .is_some_and(|value| url::Url::parse(value).is_ok())
        } else if entry["unit"] == "texts" {
            entry["value"].as_array().is_some_and(|texts| {
                !texts.is_empty()
                    && texts
                        .iter()
                        .all(|text| text.as_str().is_some_and(|text| !text.is_empty()))
            })
        } else if entry["unit"] == "tools" {
            // Tools by group: every group names at least one.
            entry["value"].as_object().is_some_and(|groups| {
                !groups.is_empty()
                    && groups.values().all(|tools| {
                        tools.as_array().is_some_and(|tools| {
                            !tools.is_empty()
                                && tools
                                    .iter()
                                    .all(|tool| tool.as_str().is_some_and(|tool| !tool.is_empty()))
                        })
                    })
            })
        } else if entry["unit"] == "groups" {
            // Each name's group: a non-empty name for every key.
            entry["value"].as_object().is_some_and(|groups| {
                !groups.is_empty()
                    && groups
                        .values()
                        .all(|group| group.as_str().is_some_and(|group| !group.is_empty()))
            })
        } else {
            entry["value"].as_u64().is_some_and(|value| value > 0)
        };
        valid_value
            && entry["resource"]
                .as_str()
                .is_some_and(|resource| !resource.is_empty())
            && entry["unit"].as_str().is_some_and(|unit| !unit.is_empty())
            && entry["copies"].is_array()
    }));
    assert_eq!(
        source,
        export_constants::render_registry(&source).expect("registry renders"),
        "contracts/constants.json differs from the Rust registry; run cargo run -p orbit-core --example export_constants --locked"
    );
}
