//! The hub's document of one meeting, in the screen's words. The
//! times, speakers' names, turns and language are the hub's; nothing here
//! recomputes them.
use super::*;
use orbit_core::{
    notes::{LocalPhase, MeetingDocument, NoteDocument, NoteState, TranscriptState, Turn},
    refusal::Refusal,
};

/// How the note names the user when no speaker is their microphone.
const DEFAULT_OWNER_NAME: &str = orbit_core::notes::DEFAULT_OWNER_NAME;

fn step(state: NoteStepState, cause: Option<NoteStepCause>) -> NoteStepSnapshot {
    NoteStepSnapshot { state, cause }
}

/// Upload → Transcript → Summary, from what the hub and this Mac know.
pub(crate) fn project_progress(document: &MeetingDocument) -> NoteProgressSnapshot {
    let local = document.local.as_ref().map(|local| local.phase);
    let recording = local == Some(LocalPhase::Recording);
    let upload = match document.local {
        Some(local) if local.phase == LocalPhase::Recording => {
            step(NoteStepState::Active, Some(NoteStepCause::Recording {}))
        }
        Some(local) => step(
            NoteStepState::Active,
            Some(NoteStepCause::Uploading {
                chunks: local.pending_chunks,
            }),
        ),
        None => step(NoteStepState::Done, None),
    };
    let transcript = &document.transcript;
    let failed = transcript.failed_groups.len() as u64;
    let transcript_step = if failed > 0 || transcript.state == TranscriptState::Failed {
        step(
            NoteStepState::Failed,
            Some(NoteStepCause::TranscriptFailed { groups: failed }),
        )
    } else {
        match transcript.state {
            TranscriptState::Ready => step(NoteStepState::Done, None),
            TranscriptState::Pending => step(
                NoteStepState::Active,
                Some(NoteStepCause::Transcribing {
                    chunks: transcript.pending_chunks,
                }),
            ),
            TranscriptState::None | TranscriptState::Failed => step(
                NoteStepState::Waiting,
                document
                    .hub_refusal
                    .as_ref()
                    .filter(|refusal| !matches!(refusal, Refusal::NotFound { .. }))
                    .map(|_| NoteStepCause::HubUnavailable {}),
            ),
        }
    };
    let summary = match &document.note {
        None if recording => step(
            NoteStepState::Waiting,
            Some(NoteStepCause::AfterRecording {}),
        ),
        None if transcript.state != TranscriptState::Ready => step(
            NoteStepState::Waiting,
            Some(NoteStepCause::WaitingTranscript {}),
        ),
        None => step(NoteStepState::Waiting, Some(NoteStepCause::NotRequested {})),
        Some(note) => summary_step(note),
    };
    NoteProgressSnapshot {
        upload,
        transcript: transcript_step,
        summary,
    }
}

fn summary_step(note: &NoteDocument) -> NoteStepSnapshot {
    match note.state {
        NoteState::NotConfigured => {
            step(NoteStepState::Failed, Some(NoteStepCause::NotConfigured {}))
        }
        NoteState::WaitingTranscript => step(
            NoteStepState::Waiting,
            Some(NoteStepCause::WaitingTranscript {}),
        ),
        // A failed attempt the hub will repeat on its own.
        NoteState::Queued | NoteState::Generating if note.error.is_some() => {
            step(NoteStepState::Active, Some(NoteStepCause::Retrying {}))
        }
        NoteState::Queued | NoteState::Generating => {
            step(NoteStepState::Active, Some(NoteStepCause::Writing {}))
        }
        NoteState::Ready => step(NoteStepState::Done, None),
        NoteState::Failed
            if note
                .error
                .as_ref()
                .is_some_and(|error| error.code == "no_speech") =>
        {
            step(NoteStepState::Done, Some(NoteStepCause::NoSpeech {}))
        }
        NoteState::Failed => step(NoteStepState::Failed, Some(NoteStepCause::Failed {})),
        NoteState::Unknown => step(NoteStepState::Waiting, None),
    }
}

/// A colour that stays with a speaker's key across notes: one of the four
/// calendar colours of `tokens.css`. Red is left out: on the note screen it
/// means recording and failure.
pub(crate) fn stable_speaker_color(key: &str) -> String {
    const COLORS: [&str; 4] = ["var(--o-c1)", "var(--o-c2)", "var(--o-c3)", "var(--o-c4)"];
    let index = key.bytes().fold(0_usize, |hash, byte| {
        hash.wrapping_mul(31).wrapping_add(byte as usize)
    }) % COLORS.len();
    COLORS[index].into()
}

/// The open note: the hub's document with its turns, and the template
/// assigned to the event's series when the library knows it.
pub(crate) fn project_open_note(
    document: MeetingDocument,
    turns: Result<Vec<Turn>, String>,
    library: Option<&NoteLibrarySnapshot>,
) -> OpenNoteSnapshot {
    let progress = project_progress(&document);
    let (turns, error) = match turns {
        Ok(turns) => (turns, None),
        Err(cause) => (Vec::new(), Some(cause)),
    };
    let speakers = project_speakers(&document, &turns);
    let owner_name = owner_name(&document);
    let series = project_series(&document, library);
    let note_revision = document.note.as_ref().map(|note| note.revision);
    let pending_sections = document
        .pending_changes
        .iter()
        .any(|change| change == "sections");
    let seen = project_seen(document.note, pending_sections);
    let transcript = project_transcript(document.transcript, document.language, turns, error);
    OpenNoteSnapshot {
        recorded_on: document.recorded_on,
        dictionary: document.dictionary,
        capture: Some(document.capture),
        recording_id: document.recording_id,
        title: document.title,
        owner_name,
        started_at_ms: document.started_at_ms,
        ended_at_ms: document
            .started_at_ms
            .saturating_add(document.duration_ms.max(0)),
        event: document.event.map(|event| NoteEventSnapshot {
            attendees: event.attendees,
            title: event.title,
            start_ms: event.starts_at_ms,
            end_ms: event.ends_at_ms,
        }),
        summary: seen.summary,
        note_revision,
        actions: seen.actions,
        decisions: seen.decisions,
        open_topics: seen.open_topics,
        private_notes: document.private_notes.text,
        private_notes_revision: document.private_notes.revision,
        progress,
        transcript,
        speakers,
        series,
        pending_changes: document.pending_changes,
    }
}

fn project_speakers(document: &MeetingDocument, turns: &[Turn]) -> Vec<NoteSpeakerSnapshot> {
    let total = turns.len();
    document
        .speakers
        .iter()
        .map(|speaker| {
            let spoken = turns
                .iter()
                .filter(|turn| turn.speaker_key == speaker.key)
                .count();
            NoteSpeakerSnapshot {
                key: speaker.key.clone(),
                track: speaker.track.clone(),
                name: speaker.name.clone(),
                color: stable_speaker_color(&speaker.key),
                share_pct: u8::try_from((spoken * 100).checked_div(total).unwrap_or(0))
                    .unwrap_or(100),
            }
        })
        .collect()
}

/// The name of the user's microphone, or «Yo».
fn owner_name(document: &MeetingDocument) -> String {
    document
        .speakers
        .iter()
        .find(|speaker| speaker.track.as_deref() == Some("mic_local"))
        .map_or_else(
            || DEFAULT_OWNER_NAME.to_owned(),
            |speaker| speaker.name.clone(),
        )
}

fn project_series(
    document: &MeetingDocument,
    library: Option<&NoteLibrarySnapshot>,
) -> Option<NoteSeriesLinkSnapshot> {
    document.event.as_ref().map(|event| NoteSeriesLinkSnapshot {
        calendar_item_id: event.calendar_item_id.clone(),
        assigned: match library {
            Some(library) if library.links.state == NoteTemplatesState::Available => {
                NoteSeriesAssignedSnapshot::Known {
                    template_id: library
                        .assignments
                        .iter()
                        .find(|link| link.calendar_item_id == event.calendar_item_id)
                        .map(|link| link.template_id.clone()),
                }
            }
            Some(library) if library.links.state == NoteTemplatesState::Failed => {
                NoteSeriesAssignedSnapshot::Failed {
                    cause: library.links.detail.clone().unwrap_or_default(),
                }
            }
            Some(_) | None => NoteSeriesAssignedSnapshot::Unknown {},
        },
    })
}

/// What the note says: its summary, tasks, decisions and open topics.
struct Seen {
    summary: Option<NoteSummarySnapshot>,
    actions: Vec<NoteActionSnapshot>,
    decisions: Vec<String>,
    open_topics: Vec<String>,
}

/// The note as the user sees it. Its sections are edited when the hub kept
/// an edit of them or this Mac holds one the hub has not taken yet.
fn project_seen(note: Option<NoteDocument>, pending_sections: bool) -> Seen {
    let edited_sections =
        pending_sections || note.as_ref().is_some_and(|note| note.edited.sections);
    let superseded = note.as_ref().is_some_and(|note| note.superseded_available);
    let Some(seen) = note.and_then(|note| note.note) else {
        return Seen {
            summary: None,
            actions: Vec::new(),
            decisions: Vec::new(),
            open_topics: Vec::new(),
        };
    };
    Seen {
        summary: Some(NoteSummarySnapshot {
            short_summary: seen.short_summary,
            sections: seen
                .sections
                .into_iter()
                .map(|section| NoteSectionSnapshot {
                    name: section.name,
                    markdown: section.markdown,
                    edited: edited_sections,
                })
                .collect(),
            template_id: seen.template_id,
            template_name: seen.template_name,
            generated_at_ms: seen.generated_at_ms,
            model: seen.model,
            superseded_available: superseded,
            template_source: seen.template_source,
        }),
        actions: seen
            .action_items
            .into_iter()
            .map(|action| NoteActionSnapshot {
                id: action.id,
                owner: action.owner,
                text: action.text,
                due: action.due,
                done: action.done,
            })
            .collect(),
        decisions: seen.decisions,
        open_topics: seen.open_topics,
    }
}

fn project_transcript(
    transcript: orbit_core::notes::TranscriptProgress,
    language: Option<String>,
    turns: Vec<Turn>,
    error: Option<String>,
) -> NoteTranscriptSnapshot {
    NoteTranscriptSnapshot {
        final_pass: transcript.final_pass.map(project_final_pass),
        unmatched_speaker_names: (transcript.unmatched_speaker_names > 0)
            .then_some(transcript.unmatched_speaker_names),
        language,
        turns: turns
            .into_iter()
            .enumerate()
            .map(|(index, turn)| NoteTurnSnapshot {
                index,
                at_ms: turn.at_ms,
                speaker_key: turn.speaker_key,
                text: turn.text,
            })
            .collect(),
        pending_chunks: transcript.pending_chunks,
        failed_groups: transcript.failed_groups.len() as u64,
        error,
        missing_audio: (!transcript.missing_audio.is_empty()).then(|| {
            transcript
                .missing_audio
                .iter()
                .map(|hole| crate::NoteMissingAudioSnapshot {
                    track: hole.track.clone(),
                    at_ms: hole.at_ms,
                    duration_ms: hole.duration_ms,
                })
                .collect()
        }),
        muted_microphone: (!transcript.muted_microphone.is_empty()).then(|| {
            transcript
                .muted_microphone
                .iter()
                .map(|span| crate::NoteMutedMicrophoneSnapshot {
                    start_ms: span.start_ms,
                    end_ms: span.end_ms,
                })
                .collect()
        }),
        retranscribing: transcript
            .retranscribing
            .map(|repeating| NoteRetranscribingSnapshot {
                language: repeating.language,
                done: repeating.done,
                total: repeating.total,
            }),
    }
}

#[cfg(test)]
#[allow(clippy::expect_used, clippy::unwrap_used)]
mod tests;

fn project_final_pass(final_pass: orbit_core::notes::FinalPass) -> NoteFinalPassSnapshot {
    NoteFinalPassSnapshot {
        model: final_pass.model,
        state: final_pass.state,
        provider_status: final_pass
            .error
            .as_ref()
            .and_then(|cause| cause.details.get("provider_status"))
            .and_then(serde_json::Value::as_u64),
        timeout_ms: final_pass
            .error
            .as_ref()
            .and_then(|cause| cause.details.get("timeout_ms"))
            .and_then(serde_json::Value::as_u64),
        error: final_pass.error.map(|cause| cause.code),
        progress: final_pass
            .progress
            .map(|progress| NoteFinalPassProgressSnapshot {
                done_ms: progress.done_ms,
                total_ms: progress.total_ms,
                remaining_ms: progress.remaining_ms,
            }),
        kept_draft: final_pass.kept_draft.map(|kept| NoteKeptDraftSnapshot {
            spans: kept.spans,
            duration_ms: kept.duration_ms,
        }),
    }
}
