//! The rules of the hub's snapshot and of an answered question that decide
//! which turn and which question stay open, one by one. The turns, the
//! conversations and the questions are invented.
use super::*;
use crate::daemon::kernel::Persisted;
use crate::daemon::saving_tests::{all_is_written, refuse_snapshots};

/// A Mac with the conversation «selected» open, nothing under way in it and
/// nothing owed to the disk.
async fn opened(directory: &std::path::Path) -> Result<Runtime> {
    let (mut runtime, _) = fixture(directory)?;
    crate::daemon::authority_fixture::set(&mut runtime.state, "session_id", json!("selected"));
    runtime.store_actor.snapshot(&runtime.state).await?;
    runtime.persisted = Persisted::new(&runtime.state);
    Ok(runtime)
}

fn live(revision: u64, pending: Value) -> Value {
    turn_snapshot(revision, "selected", TURN, "streaming", pending)
}

fn active(runtime: &Runtime) -> Option<&str> {
    runtime.state.durable.assistant.active_request.as_deref()
}

fn open_question(runtime: &Runtime) -> Option<&Approval> {
    runtime.state.durable.assistant.pending_approval.as_ref()
}

/// Only a snapshot that decided something, or one with no conversation open
/// to decide about, makes the ones before it old.
#[tokio::test]
async fn a_snapshot_that_decides_nothing_does_not_make_the_next_one_old() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut runtime = opened(directory.path()).await?;
    let omitted = turn_snapshot(9, "another-session", TURN, "streaming", json!([]));
    runtime.reconcile_snapshot(&omitted).await?;
    runtime.state.durable.assistant.active_request = Some(NEW_TURN.into());
    let another_turn = turn_snapshot(8, "selected", TURN, "completed", json!([question()]));
    runtime.reconcile_snapshot(&another_turn).await?;
    assert_eq!(active(&runtime), Some(NEW_TURN));
    assert_eq!(runtime.assistant.snapshot_revision, None);

    let decided = turn_snapshot(2, "selected", NEW_TURN, "completed", json!([]));
    runtime.reconcile_snapshot(&decided).await?;
    assert_eq!(active(&runtime), None);
    assert_eq!(runtime.assistant.snapshot_revision, Some(2));

    crate::daemon::authority_fixture::set(&mut runtime.state, "session_id", Value::Null);
    runtime.reconcile_snapshot(&live(7, json!([]))).await?;
    assert_eq!(active(&runtime), None);
    assert_eq!(runtime.assistant.snapshot_revision, Some(7));
    Ok(())
}

#[tokio::test]
async fn a_snapshot_out_of_bounds_changes_nothing_and_names_what_it_broke() -> Result<()> {
    let session = |id: &str| json!({"session_id":id,"status":"idle","pending":[]});
    let with = |change: &dyn Fn(&mut Value)| {
        let mut value = live(5, json!([question()]));
        change(&mut value["sessions"][0]);
        value
    };
    let turn = |id: &str, user: usize, answer: usize| {
        let message = |role: &str, bytes: usize| json!({"id":id,"role":role,"text":"a".repeat(bytes),"complete":true});
        json!({"user":message("user", user),"answer":message("assistant", answer)})
    };
    let max = orbit_core::MAX_TEXT_BYTES;
    let many: Vec<Value> = (0..129).map(|n| session(&format!("s{n}"))).collect();
    let cases = [
        (
            json!({"revision":5,"sessions":many,"omitted":false}),
            "129 sessions",
        ),
        (
            with(&|s| s["pending"] = json!(vec![question(); 129])),
            "129 pending",
        ),
        (with(&|s| s["turn_id"] = Value::Null), "no identity"),
        (
            with(&|s| s["turn_id"] = json!("turno")),
            "Incompatible turn identity",
        ),
        (
            with(&|s| s["turn"] = turn(NEW_TURN, 1, 1)),
            "differs from turn_id",
        ),
        (with(&|s| s["turn"] = turn(TURN, max + 1, 1)), "user.text"),
        (
            with(&|s| s["turn"] = turn(TURN, 1, max * 3 + 1)),
            "answer.text",
        ),
        (
            with(&|s| s["pending"][0]["request_id"] = json!("")),
            "0 bytes",
        ),
        (
            with(&|s| s["pending"][0]["request_id"] = json!("a".repeat(161))),
            "161 bytes",
        ),
        (
            with(&|s| s["pending"][0]["kind"] = json!("otra")),
            "Incompatible interaction",
        ),
        (
            with(&|s| s["pending"][0]["state"] = json!("resolved")),
            "Incompatible interaction",
        ),
        (
            with(&|s| s["pending"][0]["description"] = Value::Null),
            "no description",
        ),
        (
            with(&|s| s["pending"][0]["description"] = json!("a".repeat(16_001))),
            "16001 bytes",
        ),
    ];
    let directory = tempfile::tempdir()?;
    let mut runtime = opened(directory.path()).await?;
    let before = runtime.state.clone();
    for (value, named) in cases {
        let refused = runtime.reconcile_snapshot(&value).await.err();
        let refused = refused.with_context(|| format!("{named}: taken"))?;
        assert!(format!("{refused:#}").contains(named), "{refused:#}");
        assert_eq!(runtime.state, before, "{named}");
        assert_eq!(runtime.assistant.snapshot_revision, None, "{named}");
    }
    Ok(())
}

/// The hub's turn takes the place of the one here; a snapshot without it
/// leaves the one here. What ends takes its question and its retry with it,
/// never what was said.
#[tokio::test]
async fn a_live_turn_brings_what_was_said_and_its_end_leaves_it() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut runtime = opened(directory.path()).await?;
    let mut value = live(1, json!([question()]));
    value["sessions"][0]["retry"] = json!("retrying_openai");
    value["sessions"][0]["turn"] = json!({
        "user":{"id":TURN,"role":"user","text":"Pregunta sintética","complete":true},
        "answer":{"id":"respuesta","role":"assistant","text":"A medias","complete":false}});
    runtime.reconcile_snapshot(&value).await?;
    let said = runtime.state.durable.assistant.turn.clone();
    let answer = said.as_ref().and_then(|turn| turn.answer.as_ref());
    assert_eq!(answer.context("no answer")?.text, "A medias");
    assert!(open_question(&runtime).is_some());
    assert!(runtime.assistant.retry.is_some());

    runtime.reconcile_snapshot(&live(2, json!([]))).await?;
    assert_eq!(active(&runtime), Some(TURN));
    assert_eq!(runtime.state.durable.assistant.turn, said);
    assert!(open_question(&runtime).is_none());
    assert!(runtime.assistant.retry.is_none());

    value["revision"] = json!(3);
    runtime.reconcile_snapshot(&value).await?;
    value["revision"] = json!(4);
    value["sessions"][0]["status"] = json!("completed");
    value["sessions"][0]["turn"]["answer"]["text"] = json!("Entera");
    runtime.reconcile_snapshot(&value).await?;
    assert_eq!(active(&runtime), None);
    assert!(open_question(&runtime).is_none());
    assert!(runtime.assistant.retry.is_none());
    assert_eq!(runtime.state.durable.assistant.turn, said);
    Ok(())
}

/// The first question is the one shown and the notice counts them all;
/// without any, nothing is said.
#[tokio::test]
async fn the_recovered_questions_are_counted_and_the_first_is_shown() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut runtime = opened(directory.path()).await?;
    runtime.reconcile_snapshot(&live(1, json!([]))).await?;
    assert_eq!(runtime.state.durable.notice, None);
    runtime.begin_fresh_turn(orbit_core::notice::ReportSource::Hub);
    let mut second = question();
    second["request_id"] = json!("question-two");
    runtime
        .reconcile_snapshot(&live(2, json!([question(), second])))
        .await?;
    let shown = open_question(&runtime).context("no question")?;
    assert_eq!(shown.request_id, "question-one");
    let code = runtime.state.notice_code();
    assert_eq!(code, Some(NoticeCode::ApprovalsRecovered));
    assert_eq!(datum(&runtime, NoticeKey::Count), Some(DataValue::Int(2)));
    let notice = runtime.state.durable.notice.as_ref();
    let op = notice.and_then(|notice| notice.op.as_ref());
    assert_eq!(op, Some(runtime.op()));
    Ok(())
}

/// Interrupted here, the turn still live there brings neither its question
/// nor a notice; and an answer nobody is waiting for is not called uncertain.
#[tokio::test]
async fn a_turn_nobody_waits_for_says_nothing() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut runtime = opened(directory.path()).await?;
    runtime.remember_interrupted_turn(TURN);
    let interrupted = live(1, json!([question()]));
    runtime.reconcile_snapshot(&interrupted).await?;
    let unknown = turn_snapshot(2, "selected", TURN, "outcome_unknown", json!([]));
    runtime.reconcile_snapshot(&unknown).await?;
    assert_eq!(active(&runtime), None);
    assert!(open_question(&runtime).is_none());
    assert_eq!(runtime.state.durable.notice, None);
    assert_eq!(runtime.assistant.snapshot_revision, Some(2));
    Ok(())
}

/// A receipt ends only the question it names. One that expired ends whole,
/// whatever it lists; another command's receipt ends nothing.
#[tokio::test]
async fn a_receipt_ends_only_the_question_it_answers() -> Result<()> {
    let receipt = |id: &str, applied: bool| {
        json!({"id":id,"data":{"status":if applied {"ok"} else {"expired"},"applied":applied,
            "resolved":u8::from(applied),"remaining":["hora"],"request_id":"question-one",
            "session_id":"selected"}})
    };
    let mut one_of_two = clarification();
    one_of_two["request_id"] = json!("question-one");
    let mut another = question();
    another["request_id"] = json!("question-two");
    for (pending, event, id, left, said) in [
        (
            &another,
            "interaction.resolved",
            "response",
            true,
            Some(NoticeCode::ApprovalApplied),
        ),
        (
            &one_of_two,
            "interaction.expired",
            "response",
            false,
            Some(NoticeCode::ApprovalExpired),
        ),
        (&one_of_two, "interaction.resolved", "otra", true, None),
    ] {
        let directory = tempfile::tempdir()?;
        let mut runtime = opened(directory.path()).await?;
        runtime
            .reconcile_snapshot(&live(1, json!([pending])))
            .await?;
        runtime.assistant.interaction_response = Some(pending_response(true));
        let before = runtime.state.clone();
        let applied = event == "interaction.resolved";
        runtime
            .interaction_result(event, &receipt(id, applied))
            .await?;
        let after = open_question(&runtime);
        assert_eq!(after.is_some(), left, "{event} {id}");
        if left {
            let was = before.durable.assistant.pending_approval.as_ref();
            assert_eq!(after, was, "{event} {id}");
        }
        match said {
            Some(code) => assert_eq!(runtime.state.notice_code(), Some(code)),
            None => assert_eq!(runtime.state, before),
        }
    }
    Ok(())
}

/// What the hub says of the conversation has happened there: a disk that
/// refuses it does not hide a question that waits for an answer, and gets it
/// as soon as it recovers.
#[tokio::test]
async fn a_question_the_hub_has_open_is_shown_whatever_the_disk_does() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut runtime = opened(directory.path()).await?;
    let disk = refuse_snapshots(&runtime)?;
    runtime
        .reconcile_snapshot(&live(1, json!([question()])))
        .await?;
    assert_eq!(active(&runtime), Some(TURN));
    assert!(open_question(&runtime).is_some());
    assert_eq!(runtime.assistant.snapshot_revision, Some(1));
    disk.execute_batch("DROP TRIGGER refuse_snapshots;")?;
    all_is_written(&runtime).await?;
    let saved: orbit_core::State = runtime
        .fixture_store
        .load_snapshot()?
        .context("snapshot absent")?;
    assert_eq!(saved.durable, runtime.state.durable);
    Ok(())
}

/// The end of a turn may come first, or only, in a snapshot: its work ends
/// then, with or without steps, and its own event does not end it again.
#[tokio::test]
async fn a_turn_that_ends_in_a_snapshot_ends_its_work_once() -> Result<()> {
    for (status, steps) in [("completed", true), ("failed", true), ("completed", false)] {
        let directory = tempfile::tempdir()?;
        let mut runtime = opened(directory.path()).await?;
        in_turn(&mut runtime);
        if steps {
            let item = json!({"v":1,"id":TURN,"event":"chat.item","data":{
                "session_id":"selected","item_id":"llamada-1","kind":"tool","phase":"started",
                "label":"Leyendo el calendario","subject":"el calendario"}});
            runtime.hub_event(HubEvent::Frame(item)).await?;
        }
        let snapshot = json!({"v":1,"id":null,"event":"state.snapshot",
            "data":turn_snapshot(1, "selected", TURN, status, json!([]))});
        runtime.hub_event(HubEvent::Frame(snapshot)).await?;
        let ended = runtime.assistant.work.clone().context("work absent")?;
        assert_eq!(ended.turn_id, TURN);
        assert!(ended.ended_at_ms.is_some(), "{status}: {ended:?}");
        let completed = json!({"v":1,"id":TURN,"event":"chat.completed","data":{
            "session_id":"selected","text":"Respuesta sintética"}});
        runtime.hub_event(HubEvent::Frame(completed)).await?;
        assert_eq!(runtime.assistant.work, Some(ended), "{status}");
    }
    Ok(())
}

/// A dictated question whose turn ends in a snapshot has no answer to read
/// aloud, and the next one, typed, is not read in its place.
#[tokio::test]
async fn an_answer_nobody_asked_to_hear_is_not_read_after_a_snapshot() -> Result<()> {
    for ends_in_a_snapshot in [false, true] {
        let directory = tempfile::tempdir()?;
        let mut runtime = opened(directory.path()).await?;
        runtime.link.token = Some("synthetic-not-a-credential".into());
        in_turn(&mut runtime);
        runtime.assistant.speak_next = true;
        if ends_in_a_snapshot {
            let ended = turn_snapshot(1, "selected", TURN, "completed", json!([]));
            let snapshot = json!({"v":1,"id":null,"event":"state.snapshot","data":ended});
            runtime.hub_event(HubEvent::Frame(snapshot)).await?;
            in_turn(&mut runtime);
        }
        let completed = json!({"v":1,"id":TURN,"event":"chat.completed","data":{
            "session_id":"selected","text":"Respuesta sintética"}});
        runtime.hub_event(HubEvent::Frame(completed)).await?;
        assert_eq!(runtime.assistant.read_aloud.is_none(), ends_in_a_snapshot);
    }
    Ok(())
}
