//! A voice note's audio on the hub: this Mac uploads it (`PUT
//! /v1/voice-notes/{message_id}`) once the hub keeps its message, and any Mac
//! reads it back (`GET`) to play it. Each confirmed by the audio's sha256.
//! When to upload and how to retry are the caller's.
use super::*;

/// Room for a message id in a path: the Mac's ids are UUIDs (36 bytes).
/// Only letters, digits, `-` and `_` go into the URL, so an id can never
/// name another route.
const MAX_MESSAGE_ID_BYTES: usize = 128;

#[derive(Debug, thiserror::Error)]
#[error("The voice note's id is not one this Mac makes")]
pub struct InvalidVoiceNoteId;

fn voice_note_url(base: &HubOrigin, message_id: &str) -> Result<reqwest::Url> {
    if message_id.is_empty()
        || message_id.len() > MAX_MESSAGE_ID_BYTES
        || !message_id
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
    {
        return Err(InvalidVoiceNoteId.into());
    }
    Ok(base.0.join(&format!("v1/voice-notes/{message_id}"))?)
}

/// The note's WAV to the hub, confirmed only by its receipt for the same
/// note and sha256. A refusal keeps the hub's status and code
/// ([`Refused`], [`HubCode`]); a hub out of space, its numbers.
pub async fn put_voice_note(
    base: &HubOrigin,
    token: &str,
    message_id: &str,
    wav: Vec<u8>,
    op: &Op,
) -> Result<()> {
    let sha256 = orbit_core::wire::sha256(&wav);
    let response = request(
        reqwest::Method::PUT,
        voice_note_url(base, message_id)?,
        Some(token),
        op,
    )?
    .header("Content-Type", "audio/wav")
    .header("X-Orbit-SHA256", &sha256)
    .body(wav)
    .send()
    .await
    .map_err(TransportFailure::from)?;
    let response = super::check_response(response).await?;
    let receipt = bounded_json(response).await?;
    if receipt["stored"] != true
        || receipt["sha256"] != sha256.as_str()
        || receipt["message_id"] != message_id
    {
        bail!("The hub did not confirm the voice note's audio");
    }
    Ok(())
}

/// Why the hub's copy of a voice note could not be read.
#[derive(Debug, thiserror::Error)]
pub enum VoiceNoteFetchError {
    #[error(transparent)]
    Transport(#[from] TransportFailure),
    /// The hub has no audio for it: its message is unknown there
    /// (`voice_note_unknown`), the message has none
    /// (`voice_note_audio_missing`), or the hub has no such route (404
    /// without a code, up to 0.18.3).
    #[error("The hub does not have this voice note's audio ({})", code.as_deref().unwrap_or("404"))]
    NotOnHub { code: Option<String> },
    #[error(transparent)]
    TooLarge(#[from] HubBodyTooLarge),
    /// The audio that came is not the one its `x-orbit-sha256` names, or it
    /// named none.
    #[error("The voice note's {received_bytes} bytes do not match its sha256")]
    Sha256Mismatch { received_bytes: u64 },
    #[error("The hub refused the voice note with HTTP {status}")]
    Status { status: u16 },
    #[error(transparent)]
    Request(#[from] anyhow::Error),
}

/// The hub's copy of the voice note `message_id`, at most `max_bytes`, and
/// only if it is the audio its sha256 names. Nothing is kept on this Mac.
pub async fn fetch_voice_note(
    base: &HubOrigin,
    token: &str,
    message_id: &str,
    max_bytes: usize,
    op: &Op,
) -> std::result::Result<Vec<u8>, VoiceNoteFetchError> {
    let response = request(
        reqwest::Method::GET,
        voice_note_url(base, message_id)?,
        Some(token),
        op,
    )?
    .send()
    .await
    .map_err(TransportFailure::from)?;
    let status = response.status().as_u16();
    if status == 404 {
        let code = read_refusal(response, MAX_HUB_HTTP_BODY_BYTES)
            .await
            .ok()
            .and_then(|said| said.code)
            .filter(|code| hub_code(code).is_some());
        return Err(VoiceNoteFetchError::NotOnHub { code });
    }
    if !response.status().is_success() {
        return Err(VoiceNoteFetchError::Status { status });
    }
    let named = response
        .headers()
        .get("x-orbit-sha256")
        .and_then(|value| value.to_str().ok())
        .map(str::to_owned);
    let wav = bounded_body(response, max_bytes)
        .await
        .map_err(|error| match error {
            BodyError::TooLarge(size) => VoiceNoteFetchError::TooLarge(size),
            BodyError::Cut { source, .. } => VoiceNoteFetchError::Transport(
                TransportFailure::with_request_deadline(&source, HUB_HTTP_TIMEOUT),
            ),
        })?;
    if named.as_deref() != Some(orbit_core::wire::sha256(&wav).as_str()) {
        return Err(VoiceNoteFetchError::Sha256Mismatch {
            received_bytes: wav.len() as u64,
        });
    }
    Ok(wav)
}
