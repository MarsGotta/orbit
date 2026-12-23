//! Voice notes kept on this Mac: their audio for playback and «Reintentar»,
//! the ones waiting for the hub, «Descartar», and the ones in which nothing
//! was heard, which leave without a trace. A note this Mac does not keep
//! plays from the hub's copy (`voice_uploads` sends it there).
use super::audio::VoiceSource;
use super::{Runtime, now};
use anyhow::Result;
use base64::{Engine, engine::general_purpose::STANDARD};
use orbit_core::refusal::{Refusal, Resource};
use orbit_core::{Event, MAX_VOICE_NOTE_BYTES, decide, protocol::VoiceNoteAudio};

impl Runtime {
    /// «Reproducir» a voice note of any conversation, by its message's id,
    /// which is its recording's: this Mac's copy if it keeps one, or else
    /// the hub's, which is not kept here. Read off the loop and off the
    /// writer, since the hub's copy can take seconds to come; a privacy
    /// stop meanwhile refuses it.
    pub(super) fn voice_note_audio(
        &self,
        message_id: &str,
    ) -> impl std::future::Future<Output = Result<VoiceNoteAudio, Refusal>> + Send + 'static {
        let reader = self.voice_audio_reader.clone();
        let hub = super::reads::HubReadContext::capture(self, 0);
        let mut privacy_epoch = self.reads.privacy_epoch_rx.clone();
        let started_at_epoch = *privacy_epoch.borrow_and_update();
        let message_id = message_id.to_owned();
        async move {
            let wav = match local_voice_note(reader, message_id.clone()).await? {
                Some(wav) => wav,
                None => tokio::select! {
                    _ = privacy_epoch.changed() => {
                        return Err(Refusal::PrivacyStopped { since_ms: None });
                    }
                    wav = hub.voice_note(&message_id) => wav?,
                },
            };
            if *privacy_epoch.borrow() != started_at_epoch {
                return Err(Refusal::PrivacyStopped { since_ms: None });
            }
            Ok(VoiceNoteAudio {
                message_id,
                format: "wav".into(),
                bytes_base64: STANDARD.encode(wav),
            })
        }
    }

    /// The chunk id and WAV of the voice note `message_id`, while this Mac
    /// still holds them; what «Reintentar transcripción» reads.
    pub(super) fn stored_voice_note(&self, message_id: &str) -> Result<Option<(String, Vec<u8>)>> {
        let Ok(chunks) = self.reader.list_chunks(message_id, None, 2) else {
            return Ok(None);
        };
        let Some(chunk) = voice_note_chunk(chunks) else {
            return Ok(None);
        };
        let wav = voice_note_wav(&chunk, |id| self.reader.read_chunk(id))?;
        Ok(Some((chunk.metadata.id, wav)))
    }

    /// «Reintentar transcripción»: the open turn's voice note whose
    /// transcription failed goes again to the hub, from the WAV this Mac
    /// kept. Without that WAV there is nothing to send, and the refusal
    /// says it is the audio that is missing.
    pub(super) async fn retry_voice_transcription(&mut self, message_id: String) -> Result<()> {
        if self.assistant.voice_task.active().is_some() || self.capture.buffer.voice.is_some() {
            return Err(orbit_core::refusal::Refusal::Busy {
                operation: orbit_core::refusal::Operation::Interaction,
                retry_after_ms: None,
            }
            .into());
        }
        let retry = Event::VoiceRetry {
            id: message_id.clone(),
        };
        // The pure decision first, so a note that cannot be retried is
        // refused for that before its audio is looked for.
        decide(&self.state, retry.clone(), now())?;
        let Some(token) = self.link.token.clone() else {
            return Err(orbit_core::refusal::Refusal::NotPaired.into());
        };
        let Some((chunk_id, wav)) = self.stored_voice_note(&message_id)? else {
            return Err(orbit_core::refusal::Refusal::NotFound {
                resource: orbit_core::refusal::Resource::Audio,
            }
            .into());
        };
        let duration_ms = self
            .state
            .durable
            .assistant
            .turn
            .iter()
            .map(|turn| &turn.user)
            .chain(self.state.durable.open_conversation_pending_voice())
            .find(|message| message.id == message_id)
            .and_then(|message| message.voice.as_ref())
            .map_or(0, |voice| voice.duration_ms);
        self.apply(retry).await?;
        let source = VoiceSource {
            recording_id: message_id.clone(),
            chunk_id,
            session_id: self.state.session_id().clone(),
            message_id,
            duration_ms,
        };
        self.spawn_voice_transcription(source, wav, token, true)
            .await
    }

    /// «Descartar», confirmed: the failed voice note `message_id` leaves the
    /// conversation, and its audio this Mac. The decision comes first, so a
    /// note still being transcribed is refused before anything is deleted;
    /// the audio goes before the note, so a failed deletion leaves the note
    /// there to discard again rather than audio nothing names.
    pub(super) async fn discard_voice_note(&mut self, message_id: String) -> Result<()> {
        let discard = Event::VoiceDiscard {
            id: message_id.clone(),
        };
        decide(&self.state, discard.clone(), now())?;
        self.forget_voice_audio(&message_id).await?;
        self.apply(discard).await?;
        // Messages are outside the snapshot's fingerprint.
        self.store_actor.snapshot(&self.state).await?;
        Ok(())
    }

    /// A voice turn left without a trace, counted in the log with why:
    /// `no_words` (the hub heard none) or `joined_next_turn`. Never its words.
    pub(super) fn note_dropped_voice(&mut self, reason: &str) {
        self.assistant.dropped_voice_turns = self.assistant.dropped_voice_turns.saturating_add(1);
        let count = self.assistant.dropped_voice_turns.to_string();
        self.log(
            "voice_turn_dropped",
            &[("reason", reason), ("count", &count)],
        );
    }

    /// The local audio of the voice note `message_id` leaves this Mac.
    pub(super) async fn forget_voice_audio(&mut self, message_id: &str) -> Result<()> {
        let recording = message_id.to_owned();
        self.store_actor
            .run(move |store| Ok(store.discard_voice_note(&recording)?))
            .await?;
        Ok(())
    }

    /// Nothing was heard in the voice note `message_id`: noise, silence, or
    /// what the user said next carries it. It leaves the conversation and
    /// its audio this Mac without a word to the user; the log keeps how
    /// many and why (`reason`), never what.
    pub(super) async fn drop_unheard_voice_note(
        &mut self,
        message_id: &str,
        reason: &str,
    ) -> Result<()> {
        self.note_dropped_voice(reason);
        self.apply(Event::VoiceUnheard {
            id: message_id.to_owned(),
        })
        .await?;
        self.store_actor.snapshot(&self.state).await?;
        if let Err(error) = self.forget_voice_audio(message_id).await {
            self.log(
                "voice_note_audio_discard_failed",
                &[("error", &error.to_string())],
            );
        }
        Ok(())
    }

    /// The hub is back and nothing else is in flight: the oldest voice note
    /// that never reached it (spoken offline, unpaired, or behind another
    /// turn) is sent, one per tick. A note the hub did try waits for
    /// «Reintentar transcripción»: sending it again by itself could loop.
    pub(super) async fn send_waiting_voice_note(&mut self) -> Result<()> {
        let durable = &self.state.durable;
        if self.state.privacy_stopped()
            || self.state.connection() != orbit_core::Connection::Online
            || self.link.token.is_none()
            || durable.assistant.active_request.is_some()
            || durable.voice.voice_active
            || durable.voice.call.is_some()
            || durable.assistant.pending_approval.is_some()
            || self.assistant.voice_task.active().is_some()
            || self.capture.buffer.voice.is_some()
            || self.assistant.background_voice_request.is_some()
        {
            return Ok(());
        }
        let waits = |message: &&orbit_core::Message| {
            message.voice.as_ref().is_some_and(|voice| {
                voice.transcript.is_none()
                    && voice
                        .failure
                        .as_ref()
                        .is_some_and(|failure| orbit_core::voice_note_waits_for_hub(&failure.code))
            })
        };
        let Some(message_id) = durable
            .assistant
            .turn
            .iter()
            .map(|turn| &turn.user)
            .filter(waits)
            // Only the open conversation's: a note waiting in another is
            // sent when that one is open, never into this one.
            .chain(durable.open_conversation_pending_voice().filter(waits))
            .chain(
                durable
                    .assistant
                    .pending_voice
                    .iter()
                    .filter(|note| self.detached_voice_can_resume(note))
                    .map(|note| &note.message)
                    .filter(waits),
            )
            .map(|message| message.id.clone())
            .next()
        else {
            return Ok(());
        };
        self.log("waiting_voice_note_sent", &[]);
        let result = if self.detached_voice_note(&message_id).is_some() {
            self.resume_detached_voice_note(&message_id).await
        } else {
            self.retry_voice_transcription(message_id.clone()).await
        };
        if let Err(error) = result {
            // Not sent again by itself: its WAV is gone or the hub refused
            // the retry. It stays listed, with «Reintentar».
            self.log(
                "waiting_voice_note_failed",
                &[("error", &error.to_string())],
            );
            self.apply(Event::VoiceFailed {
                id: message_id,
                failure: orbit_core::VoiceTranscriptionFailure::local("voice_resend_failed"),
            })
            .await?;
            self.store_actor.snapshot(&self.state).await?;
        }
        Ok(())
    }
}

/// The app's «Reproducir», answered off the loop with the audio or the
/// refusal that names why there is none: `read` is the order's own read,
/// or why it was not admitted (a closing daemon refuses it).
pub(super) async fn answer_voice_note_audio(
    read: Result<impl std::future::Future<Output = Result<VoiceNoteAudio, Refusal>>>,
    request_id: String,
    reply: orbit_ipc::ReplySender,
    log_root: std::path::PathBuf,
) {
    let audio = match read {
        Ok(read) => read.await,
        Err(error) => Err(super::refusal_from_error(&error)),
    };
    let response = orbit_core::protocol::VoiceNoteAudioResponse {
        v: 1,
        id: request_id,
        ok: audio.is_ok(),
        error: audio.as_ref().err().map(ToString::to_string),
        refusal: audio.as_ref().err().cloned(),
        audio: audio.ok(),
    };
    if reply.send(response).is_err() {
        crate::diagnostics::DiagnosticLog::in_root(&log_root).record(
            "ipc_reply_receiver_gone",
            &[("command", "voice_note_audio")],
        );
    }
}

/// This Mac's copy of the voice note `message_id`, read with the readers'
/// own connection on a blocking thread; `None` when it keeps none.
async fn local_voice_note(
    reader: super::reads::VoiceAudioReader,
    message_id: String,
) -> Result<Option<Vec<u8>>, Refusal> {
    tokio::task::spawn_blocking(move || {
        let store = reader
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let Ok(chunks) = store.list_chunks(&message_id, None, 2) else {
            return Ok(None);
        };
        let Some(chunk) = voice_note_chunk(chunks) else {
            return Ok(None);
        };
        voice_note_wav(&chunk, |id| store.read_chunk(id)).map(Some)
    })
    .await
    .map_err(|error| Refusal::StorageFailed {
        operation: orbit_core::refusal::Operation::Storage,
        cause: Some(format!("The local read ended without a response: {error}").into()),
    })?
    .map_err(|error| super::refusal_from_error(&error))
}

/// A voice note's WAV, read with `read`, and refused with its size when it
/// is larger than a voice note can be (`MAX_VOICE_NOTE_BYTES`).
fn voice_note_wav(
    chunk: &orbit_store::ChunkReceipt,
    read: impl FnOnce(&str) -> orbit_store::Result<Vec<u8>>,
) -> Result<Vec<u8>> {
    let too_large = |bytes: u64| Refusal::TooLarge {
        resource: Resource::Audio,
        bytes,
        max_bytes: MAX_VOICE_NOTE_BYTES as u64,
    };
    if chunk.bytes > MAX_VOICE_NOTE_BYTES as u64 {
        return Err(too_large(chunk.bytes).into());
    }
    let wav = read(&chunk.metadata.id)?;
    if wav.len() > MAX_VOICE_NOTE_BYTES {
        return Err(too_large(wav.len() as u64).into());
    }
    Ok(wav)
}

/// The one mono chunk a voice note's recording holds, while this Mac still
/// has it: what `voice_note_audio` plays and what a conversation's page says
/// with `audio_available`.
pub(super) fn voice_note_chunk(
    chunks: Vec<orbit_store::ChunkReceipt>,
) -> Option<orbit_store::ChunkReceipt> {
    match <[orbit_store::ChunkReceipt; 1]>::try_from(chunks) {
        Ok([chunk]) if chunk.metadata.channels == 1 => Some(chunk),
        _ => None,
    }
}
