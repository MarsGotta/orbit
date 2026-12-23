//! «Reproducir» plays this Mac's copy of a voice note, or else the hub's,
//! and every refusal names its cause; a conversation's page says a note can
//! play when either has it. The hub is the synthetic one of
//! `voice_fake_hub`; ids and audio are invented.
use super::voice_fake_hub::{self as fake, Answer};
use super::voice_upload_tests::{keep_voice_note, mac_with_hub, wav_of};
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use orbit_core::refusal::{Refusal, Resource};

#[tokio::test]
async fn a_note_this_mac_keeps_plays_without_asking_the_hub() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    keep_voice_note(&mut mac.runtime, "nota-local", "submitted")?;
    let audio = mac.runtime.voice_note_audio("nota-local").await?;
    assert_eq!(audio.message_id, "nota-local");
    assert_eq!(audio.format, "wav");
    assert_eq!(STANDARD.decode(audio.bytes_base64)?, wav_of("nota-local"));
    assert!(fake::lock(&mac.hub).received.is_empty());
    Ok(())
}

#[tokio::test]
async fn a_note_only_on_the_hub_plays_from_there_and_is_not_kept() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mac = mac_with_hub(directory.path(), None).await?;
    fake::lock(&mac.hub)
        .stored
        .insert("nota-de-otro-mac".into(), wav_of("nota-de-otro-mac"));
    let audio = mac.runtime.voice_note_audio("nota-de-otro-mac").await?;
    assert_eq!(
        STANDARD.decode(audio.bytes_base64)?,
        wav_of("nota-de-otro-mac")
    );
    let gets = fake::requests(&mac.hub, "GET");
    assert_eq!(gets.len(), 1);
    assert_eq!(gets[0].path, "/v1/voice-notes/nota-de-otro-mac");
    assert!(gets[0].headers["authorization"].starts_with("Bearer "));
    assert!(mac.runtime.stored_voice_note("nota-de-otro-mac")?.is_none());
    Ok(())
}

#[tokio::test]
async fn each_refusal_of_playback_names_its_cause() -> Result<()> {
    let neither = Refusal::NotFound {
        resource: Resource::VoiceNote,
    };
    for (answer, expected) in [
        (Answer::Contract, neither.clone()),
        (
            Answer::Refused(404, "voice_note_audio_missing"),
            neither.clone(),
        ),
        (Answer::WithoutRoute, neither),
        (
            Answer::Declared(9_000_000),
            Refusal::TooLarge {
                resource: Resource::Audio,
                bytes: 9_000_000,
                max_bytes: orbit_core::MAX_VOICE_NOTE_BYTES as u64,
            },
        ),
        (
            Answer::WrongSha256,
            Refusal::HubReplyInvalid {
                field: "sha256".into(),
                received_bytes: Some(wav_of("nota-x").len() as u64),
            },
        ),
    ] {
        let directory = tempfile::tempdir()?;
        let mac = mac_with_hub(directory.path(), None).await?;
        {
            let mut hub = fake::lock(&mac.hub);
            hub.answer = answer;
            if matches!(hub.answer, Answer::WrongSha256) {
                hub.stored.insert("nota-x".into(), wav_of("nota-x"));
            }
        }
        let refused = mac.runtime.voice_note_audio("nota-x").await;
        assert_eq!(refused, Err(expected));
    }
    Ok(())
}

#[tokio::test]
async fn without_the_hub_a_note_this_mac_lacks_says_the_hub_is_missing() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    crate::daemon::authority_fixture::set(
        &mut mac.runtime.state,
        "connection",
        json!(orbit_core::Connection::Offline),
    );
    assert_eq!(
        mac.runtime.voice_note_audio("nota-x").await,
        Err(Refusal::HubUnreachable { since_ms: None })
    );
    mac.runtime.settings.device_id = None;
    assert_eq!(
        mac.runtime.voice_note_audio("nota-x").await,
        Err(Refusal::NotPaired)
    );
    assert!(fake::lock(&mac.hub).received.is_empty());
    // This Mac's own copy still plays without the hub.
    keep_voice_note(&mut mac.runtime, "nota-local", "submitted")?;
    assert!(mac.runtime.voice_note_audio("nota-local").await.is_ok());
    Ok(())
}

#[tokio::test]
async fn a_page_says_a_note_plays_when_this_mac_or_the_hub_has_it() -> Result<()> {
    const SESSION: &str = "5f0c1a3e-9d2b-4c1e-8f3a-000000000002";
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    keep_voice_note(&mut mac.runtime, "solo-aqui", "submitted")?;
    keep_voice_note(&mut mac.runtime, "en-los-dos", "submitted")?;
    keep_voice_note(&mut mac.runtime, "aqui-hub-viejo", "submitted")?;
    let note = |id: &str, stored: Option<bool>| {
        let mut message = json!({"id": 1, "role": "user", "text": "Texto inventado",
            "at_ms": 1, "kind": "voice", "duration_ms": 1_000, "client_id": id});
        if let Some(stored) = stored {
            message["audio_stored"] = json!(stored);
        }
        message
    };
    fake::lock(&mac.hub).messages = json!({"next": null, "total": 6, "messages": [
        note("solo-aqui", Some(false)),
        note("solo-en-el-hub", Some(true)),
        note("en-los-dos", Some(true)),
        note("en-ninguno", Some(false)),
        note("aqui-hub-viejo", None),
        note("en-ninguno-hub-viejo", None),
    ]});
    let page = super::reads::HubReadContext::capture(&mac.runtime, 0)
        .messages(SESSION.into(), None, mac.runtime.voice_audio_reader.clone())
        .await;
    let orbit_core::topics::Knowledge::Present { value, .. } = page else {
        bail!("the page was not read: {page:?}");
    };
    let available = value
        .items
        .iter()
        .map(|item| {
            (
                item["id"].as_str().unwrap_or_default().to_owned(),
                item["voice"]["audio_available"].as_bool(),
            )
        })
        .collect::<Vec<_>>();
    assert_eq!(
        available,
        [
            ("solo-aqui".into(), Some(true)),
            ("solo-en-el-hub".into(), Some(true)),
            ("en-los-dos".into(), Some(true)),
            ("en-ninguno".into(), Some(false)),
            ("aqui-hub-viejo".into(), Some(true)),
            ("en-ninguno-hub-viejo".into(), Some(false)),
        ]
    );
    Ok(())
}

#[tokio::test]
async fn the_order_is_answered_off_the_loop_when_the_hub_is_slow() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    let release = std::sync::Arc::new(tokio::sync::Notify::new());
    {
        let mut hub = fake::lock(&mac.hub);
        hub.stored.insert("nota-lenta".into(), wav_of("nota-lenta"));
        hub.hold = Some(release.clone());
    }
    let (calls, mut orders) = tokio::sync::mpsc::channel(4);
    let (_ended, ended) = tokio::sync::watch::channel(None);
    let client = orbit_ipc::LocalClient::new(calls, &Default::default(), ended);
    let asked = tokio::spawn(async move { client.voice_note_audio("nota-lenta".into()).await });
    let call = orders.recv().await.context("the order never came")?;
    let orbit_core::protocol::Command::VoiceNoteAudio { message_id } = &call.request.body else {
        bail!("another order came");
    };
    let read = mac.runtime.voice_note_audio(message_id);
    tokio::spawn(super::voice_notes::answer_voice_note_audio(
        Ok(read),
        call.request.id.clone(),
        call.reply,
        directory.path().to_owned(),
    ));
    // The loop is free while the hub has not answered: it plays a note of
    // its own meanwhile.
    keep_voice_note(&mut mac.runtime, "nota-aqui", "submitted")?;
    assert!(mac.runtime.voice_note_audio("nota-aqui").await.is_ok());
    assert!(!asked.is_finished());
    release.notify_one();
    let audio = asked.await??;
    assert_eq!(STANDARD.decode(audio.bytes_base64)?, wav_of("nota-lenta"));
    Ok(())
}

#[tokio::test]
async fn a_refused_order_says_why_through_the_reply() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mac = mac_with_hub(directory.path(), None).await?;
    let (calls, mut orders) = tokio::sync::mpsc::channel(4);
    let (_ended, ended) = tokio::sync::watch::channel(None);
    let client = orbit_ipc::LocalClient::new(calls, &Default::default(), ended);
    let asked = tokio::spawn(async move { client.voice_note_audio("nota-x".into()).await });
    let call = orders.recv().await.context("the order never came")?;
    let read = mac.runtime.voice_note_audio("nota-x");
    tokio::spawn(super::voice_notes::answer_voice_note_audio(
        Ok(read),
        call.request.id.clone(),
        call.reply,
        directory.path().to_owned(),
    ));
    let error = asked.await?.err().context("audio came from nowhere")?;
    assert_eq!(
        error.downcast_ref::<Refusal>(),
        Some(&Refusal::NotFound {
            resource: Resource::VoiceNote
        })
    );
    Ok(())
}
