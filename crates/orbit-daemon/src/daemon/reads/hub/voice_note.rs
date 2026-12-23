//! «Reproducir» for a voice note this Mac does not keep: its audio, read
//! from the hub off the loop, under the read's deadline and a voice note's
//! own ceiling, and played only if it is the audio its sha256 names.
use super::*;
use crate::hub::VoiceNoteFetchError;

impl HubReadContext {
    /// The hub's copy of the voice note `message_id`, or why there is
    /// none: no hub to ask, nothing there, too large, or not the audio its
    /// sha256 names. Nothing is kept on this Mac.
    pub(in crate::daemon) async fn voice_note(self, message_id: &str) -> Result<Vec<u8>, Refusal> {
        let token = self.refused_before_asking()?;
        let base = crate::config::validate_hub_url(
            self.settings.hub_url.as_deref().unwrap_or_default(),
            self.development,
        )
        .map_err(|_| Refusal::NotPaired)?;
        let started = Instant::now();
        match tokio::time::timeout(
            SESSION_READ_DEADLINE,
            crate::hub::fetch_voice_note(
                &base,
                &token,
                message_id,
                orbit_core::MAX_VOICE_NOTE_BYTES,
                &self.op,
            ),
        )
        .await
        {
            Ok(Ok(wav)) => Ok(wav),
            Ok(Err(error)) => Err(voice_note_refusal(error, started)),
            Err(_) => Err(timed_out(
                started,
                Operation::Playback,
                SESSION_READ_DEADLINE,
            )),
        }
    }
}

/// Why the hub's copy could not be played, with its numbers.
fn voice_note_refusal(error: VoiceNoteFetchError, started: Instant) -> Refusal {
    use crate::hub::TransportFailure;
    match error {
        VoiceNoteFetchError::Transport(TransportFailure::Timeout { deadline }) => {
            timed_out(started, Operation::Playback, deadline)
        }
        VoiceNoteFetchError::Transport(
            TransportFailure::Connection
            | TransportFailure::ConnectionTimeout { .. }
            | TransportFailure::Cut,
        ) => Refusal::HubUnreachable { since_ms: None },
        // Neither this Mac (asked first) nor the hub has it.
        VoiceNoteFetchError::NotOnHub { .. } => Refusal::NotFound {
            resource: Resource::VoiceNote,
        },
        VoiceNoteFetchError::TooLarge(size) => Refusal::TooLarge {
            resource: Resource::Audio,
            bytes: size.bytes,
            max_bytes: size.max_bytes,
        },
        VoiceNoteFetchError::Sha256Mismatch { received_bytes } => Refusal::HubReplyInvalid {
            field: "sha256".into(),
            received_bytes: Some(received_bytes),
        },
        VoiceNoteFetchError::Status { status } => Refusal::UpstreamFailed {
            service: orbit_core::refusal::Service::Hub,
            status: Some(status),
        },
        VoiceNoteFetchError::Request(error) if error.is::<crate::hub::InvalidVoiceNoteId>() => {
            Refusal::InvalidParameter {
                parameter: Parameter::Identifier,
                expected: Expected::ValidIdentifier,
            }
        }
        VoiceNoteFetchError::Request(_) => Refusal::UpstreamFailed {
            service: orbit_core::refusal::Service::Hub,
            status: None,
        },
    }
}
