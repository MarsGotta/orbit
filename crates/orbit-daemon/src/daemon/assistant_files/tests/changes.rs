//! Each folder's level and the changes it lets the assistant make, through
//! the real command, `device_request_raw` and helper lines. Invented folders.
use super::*;
use orbit_core::refusal::Refusal;

const NUBARIA: &str = "/Users/ana/Proyectos/Nubaria";
const NUBARIA_BOOKMARK: &str = "bnViYXJpYS1zb2xvLWxlZXI=";
const RENEWED: &str = "bnViYXJpYS1sZWVyLXktY2FtYmlhcg==";

fn reader(mac: &Mac) -> Result<orbit_store::ReadOnlyStore> {
    let paths = crate::config::Paths::resolve(Some(mac.directory.path().to_owned()))?;
    crate::daemon::store_actor::open_reader(&paths.store, [0x42; 32])
}

async fn mac_with_nubaria() -> Result<(Mac, String)> {
    let mut mac = mac().await?;
    let id = mac.add_folder(NUBARIA, NUBARIA_BOOKMARK).await?;
    Ok((mac, id))
}

fn level_order(id: &str, level: &str) -> Value {
    json!({"command":"assistant_folder_set_level","id":id,"level":level})
}

/// Nubaria raised to «Leer y cambiar», its bookmark renewed by the helper.
async fn mac_with_nubaria_to_change() -> Result<(Mac, String)> {
    let (mut mac, id) = mac_with_nubaria().await?;
    mac.command(level_order(&id, "change")).await?;
    let renew = mac.helper_command("assistant_folder_renew")?;
    mac.answer(&renew, json!({"path":NUBARIA,"bookmark_base64":RENEWED}))
        .await?;
    Ok((mac, id))
}

/// The resolution step of a change, answered with `entries`.
async fn resolve_entries(mac: &mut Mac, id: &str, entries: Value) -> Result<Value> {
    let check = mac.helper_command("assistant_folders")?;
    mac.answer(
        &check,
        json!({"folders":[{"state":"accessible","id":id,"path":NUBARIA}],"entries":entries}),
    )
    .await?;
    Ok(check)
}

fn file(path: &str) -> Value {
    json!({"state":"found","path":path,"kind":"file","size_bytes":12})
}

#[tokio::test]
async fn a_new_folder_is_read_only_and_raising_it_renews_its_bookmark_first() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria().await?;
    assert_eq!(mac.folders_topic()?["value"][0]["level"], "read");
    mac.command(level_order(&id, "change")).await?;
    let renew = mac.helper_command("assistant_folder_renew")?;
    assert_eq!(
        renew["folder"],
        json!({"id":id,"bookmark_base64":NUBARIA_BOOKMARK})
    );
    // Until the helper answers, the level is as it was and says why.
    let shown = &mac.folders_topic()?["value"][0];
    assert_eq!(shown["level"], "read");
    assert_eq!(shown["level_state"], json!({"state":"renewing"}));
    // No other change of level meanwhile.
    assert!(mac.command(level_order(&id, "read")).await.is_err());
    mac.answer(&renew, json!({"path":NUBARIA,"bookmark_base64":RENEWED}))
        .await?;
    let shown = mac.folders_topic()?["value"][0].clone();
    assert_eq!(shown["level"], "change", "{shown}");
    assert!(shown.get("level_state").is_none(), "{shown}");
    let store = reader(&mac)?;
    assert_eq!(store.load_assistant_folders()?[0].bookmark_base64, RENEWED);
    assert_eq!(
        store.load_assistant_folder_levels()?.get(&id),
        Some(&orbit_core::assistant_files::FolderLevel::Change)
    );
    Ok(())
}

#[tokio::test]
async fn a_renewal_the_helper_refuses_leaves_the_level_and_says_why_in_the_row() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria().await?;
    mac.command(level_order(&id, "change")).await?;
    let renew = mac.helper_command("assistant_folder_renew")?;
    mac.refuse(
        &renew,
        "assistant_folder_unavailable",
        json!({"id":id,"cause":{"kind":"bookmark_unresolvable","domain":"NSCocoaErrorDomain","code":4}}),
    )
    .await?;
    let shown = mac.folders_topic()?["value"][0].clone();
    assert_eq!(shown["level"], "read");
    assert_eq!(
        shown["level_state"],
        json!({"state":"refused","refusal":{"kind":"folder_unavailable",
            "cause":{"kind":"bookmark_unresolvable","domain":"NSCocoaErrorDomain","code":4}}})
    );
    let store = reader(&mac)?;
    assert_eq!(
        store.load_assistant_folders()?[0].bookmark_base64,
        NUBARIA_BOOKMARK
    );
    assert!(store.load_assistant_folder_levels()?.is_empty());
    Ok(())
}

#[tokio::test]
async fn lowering_asks_nothing_and_an_unknown_folder_is_refused_with_its_cause() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    mac.command(level_order(&id, "read")).await?;
    mac.no_helper_command("assistant_folder_renew")?;
    assert_eq!(mac.folders_topic()?["value"][0]["level"], "read");
    assert!(reader(&mac)?.load_assistant_folder_levels()?.is_empty());
    let refused = mac
        .command(level_order(
            "00000000-0000-4000-8000-000000000999",
            "change",
        ))
        .await
        .err()
        .context("an unknown folder was accepted")?;
    let refusal = refused
        .downcast_ref::<Refusal>()
        .context("not a typed refusal")?;
    assert_eq!(
        refusal,
        &Refusal::NotFound {
            resource: orbit_core::refusal::Resource::Folder
        }
    );
    Ok(())
}

#[tokio::test]
async fn removing_a_folder_removes_its_level() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    mac.command(json!({"command":"assistant_folder_remove","id":id}))
        .await?;
    assert!(reader(&mac)?.load_assistant_folder_levels()?.is_empty());
    Ok(())
}

#[tokio::test]
async fn a_write_goes_from_the_request_to_the_helper_and_back_with_what_it_did() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    let acta = format!("{NUBARIA}/acta.md");
    mac.request(
        "write",
        "files_write",
        json!({"path":acta,"text":"# Acta\n","mode":"create"}),
    )
    .await?;
    let check = resolve_entries(
        &mut mac,
        &id,
        json!([{"state":"parent_found","parent":NUBARIA}]),
    )
    .await?;
    assert_eq!(check["entries"], json!([acta]));
    assert!(check.get("path").is_none(), "{check}");
    let write = mac.helper_command("assistant_files_write")?;
    assert_eq!(
        write["target"],
        json!({"folder":{"id":id,"bookmark_base64":RENEWED},"parent":NUBARIA,"name":"acta.md"})
    );
    assert_eq!(
        (write["text"].as_str(), write["mode"].as_str()),
        (Some("# Acta\n"), Some("create"))
    );
    let done =
        json!({"change":"written","path":acta,"mode":"create","bytes_written":7,"size_bytes":7});
    mac.answer(&write, done.clone()).await?;
    assert_eq!(mac.reply("write")?["result"], done);
    Ok(())
}

#[tokio::test]
async fn a_folder_left_read_only_refuses_a_change_with_its_level() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria().await?;
    let plan = format!("{NUBARIA}/plan.md");
    mac.request("trash", "files_trash", json!({"path":plan}))
        .await?;
    resolve_entries(&mut mac, &id, json!([file(&plan)])).await?;
    let reply = mac.reply("trash")?;
    assert_eq!(
        reply["refusal"],
        json!({"code":"folder_read_only","path":plan,"folder":NUBARIA,"level":"read",
            "retry":{"kind":"after_fix"}}),
        "{reply}"
    );
    mac.no_helper_command("assistant_files_trash")?;
    Ok(())
}

#[tokio::test]
async fn a_move_a_new_folder_and_the_trash_reach_the_helper_admitted() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    let (from, to) = (format!("{NUBARIA}/a.md"), format!("{NUBARIA}/b.md"));
    mac.request("move", "files_move", json!({"from":from,"to":to}))
        .await?;
    resolve_entries(
        &mut mac,
        &id,
        json!([file(&from), {"state":"parent_found","parent":NUBARIA}]),
    )
    .await?;
    let moving = mac.helper_command("assistant_files_move")?;
    assert_eq!(
        (
            moving["from"]["name"].as_str(),
            moving["to"]["name"].as_str()
        ),
        (Some("a.md"), Some("b.md"))
    );
    mac.answer(&moving, json!({"change":"moved","from":from,"to":to}))
        .await?;
    assert_eq!(mac.reply("move")?["result"]["change"], "moved");
    // A move over what is there never reaches the helper.
    mac.request("over", "files_move", json!({"from":from,"to":to}))
        .await?;
    resolve_entries(&mut mac, &id, json!([file(&from), file(&to)])).await?;
    assert_eq!(
        mac.reply("over")?["refusal"]["cause"],
        json!({"kind":"already_exists"})
    );
    mac.no_helper_command("assistant_files_move")?;
    // The root of the folder is never sent to the Trash.
    mac.request("root", "files_trash", json!({"path":NUBARIA}))
        .await?;
    resolve_entries(
        &mut mac,
        &id,
        json!([{"state":"found","path":NUBARIA,"kind":"folder","size_bytes":0}]),
    )
    .await?;
    assert_eq!(mac.reply("root")?["refusal"]["code"], "folder_root");
    let new = format!("{NUBARIA}/2026");
    mac.request("folder", "files_make_folder", json!({"path":new}))
        .await?;
    resolve_entries(
        &mut mac,
        &id,
        json!([{"state":"parent_found","parent":NUBARIA}]),
    )
    .await?;
    let make = mac.helper_command("assistant_files_make_folder")?;
    // An answer for another change is not passed on as this one's.
    mac.answer(
        &make,
        json!({"change":"folder_made","path":format!("{NUBARIA}/otra")}),
    )
    .await?;
    let reply = mac.reply("folder")?;
    assert_eq!(reply["refusal"]["code"], "file_change_unknown", "{reply}");
    assert_eq!(reply["refusal"]["cause"]["kind"], "reply_invalid");
    Ok(())
}

#[tokio::test]
async fn text_over_its_ceiling_is_refused_before_the_helper_with_both_numbers() -> Result<()> {
    let (mut mac, _id) = mac_with_nubaria_to_change().await?;
    let text = "a".repeat(orbit_core::assistant_files::MAX_FILE_WRITE_BYTES + 1);
    mac.request(
        "long",
        "files_write",
        json!({"path":format!("{NUBARIA}/largo.md"),"text":text,"mode":"create"}),
    )
    .await?;
    let reply = mac.reply("long")?;
    assert_eq!(
        reply["refusal"]["expected"],
        json!({"kind":"text_length","bytes":48_001,"max_bytes":48_000}),
        "{reply}"
    );
    mac.no_helper_command("assistant_folders")?;
    Ok(())
}

#[tokio::test]
async fn a_change_the_helper_never_answers_is_unknown_never_to_be_asked_again() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    let plan = format!("{NUBARIA}/plan.md");
    mac.request(
        "silent",
        "files_write",
        json!({"path":plan,"text":"más\n","mode":"append"}),
    )
    .await?;
    resolve_entries(&mut mac, &id, json!([file(&plan)])).await?;
    mac.helper_command("assistant_files_write")?;
    let Some(request) = mac.runtime.files.request.as_mut() else {
        bail!("no request in flight");
    };
    request.started = std::time::Instant::now()
        .checked_sub(Duration::from_millis(
            orbit_core::assistant_files::HELPER_REQUEST_TIMEOUT_MS + 1,
        ))
        .context("the clock cannot go back that far")?;
    mac.runtime.check_files_timeout();
    let reply = mac.reply("silent")?;
    assert_eq!(reply["refusal"]["code"], "file_change_unknown", "{reply}");
    assert_eq!(reply["refusal"]["path"], plan);
    assert_eq!(reply["refusal"]["cause"]["kind"], "timeout");
    assert_eq!(
        reply["refusal"]["cause"]["deadline_ms"],
        orbit_core::assistant_files::HELPER_REQUEST_TIMEOUT_MS
    );
    assert_eq!(reply["refusal"]["retry"]["kind"], "check_outcome");
    Ok(())
}

#[tokio::test]
async fn a_helper_that_restarts_with_a_change_leaves_it_unknown() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    let plan = format!("{NUBARIA}/plan.md");
    mac.request("restart", "files_trash", json!({"path":plan}))
        .await?;
    resolve_entries(&mut mac, &id, json!([file(&plan)])).await?;
    mac.helper_command("assistant_files_trash")?;
    mac.runtime.files_helper_restarted();
    let reply = mac.reply("restart")?;
    assert_eq!(reply["refusal"]["code"], "file_change_unknown", "{reply}");
    assert_eq!(reply["refusal"]["cause"]["kind"], "helper_restarted");
    Ok(())
}

#[tokio::test]
async fn under_the_privacy_stop_no_change_reaches_the_helper() -> Result<()> {
    let (mut mac, id) = mac_with_nubaria_to_change().await?;
    let plan = format!("{NUBARIA}/plan.md");
    // Stopped with a change already with the helper: unknown, and why.
    mac.request("held", "files_trash", json!({"path":plan}))
        .await?;
    resolve_entries(&mut mac, &id, json!([file(&plan)])).await?;
    mac.helper_command("assistant_files_trash")?;
    mac.runtime
        .privacy_stop(orbit_core::privacy_stop::UserStop::Order)
        .await;
    let reply = mac.reply("held")?;
    assert_eq!(reply["refusal"]["code"], "file_change_unknown", "{reply}");
    assert_eq!(reply["refusal"]["interruption"]["code"], "privacy_stopped");
    // Stopped: a change the hub sends is not even read, and nothing goes
    // to the helper nor back to the hub.
    mac.runtime
        .hub_event(crate::hub::HubEvent::Frame(
            json!({"v":1,"event":"device.request",
            "data":{"request_id":"after","capability":"files_write",
                "parameters":{"path":plan,"text":"x","mode":"append"}}}),
        ))
        .await?;
    assert!(mac.reply("after").is_err());
    mac.no_helper_command("assistant_folders")?;
    mac.no_helper_command("assistant_files_write")?;
    Ok(())
}
