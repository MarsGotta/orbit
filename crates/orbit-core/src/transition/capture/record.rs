//! What a recording counts of its own audio: the fragments sealed, the holes,
//! and where the person muted the microphone. By track and in total.
use super::CaptureState;
use crate::microphone_mute::{mute, unmute};
use crate::model::{Recording, TrackProgress};
use crate::transition::Step;

/// One fragment the writer has sealed, and when its audio began.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SealedChunk {
    pub recording_id: String,
    pub track: String,
    pub started_at_ms: i64,
}

/// A recording's sealed fragments by track. Their gaps are not in the store,
/// and are not read.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SealedRecord {
    pub recording_id: String,
    pub tracks: Vec<TrackProgress>,
}

/// Whose hole it is.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CaptureGap {
    /// Audio of `track` was lost: the recording counts it, and so does its
    /// track when it has one.
    Track { recording_id: String, track: String },
    /// The track's part of a hole the recording has already counted, when
    /// its producer declared it (`Event::Degraded`).
    Declared { recording_id: String, track: String },
    /// Lost audio nobody can say the track of: only the recording counts it.
    Unattributed,
}

pub(in crate::transition) fn chunks_sealed(capture: &mut CaptureState, chunks: &[SealedChunk]) {
    for chunk in chunks {
        let Some(recording) = of(capture, &chunk.recording_id) else {
            continue;
        };
        recording.sealed_chunks = recording.sealed_chunks.saturating_add(1);
        if let Some(track) = track_of(recording, &chunk.track) {
            track.sealed_chunks = track.sealed_chunks.saturating_add(1);
            track.last_chunk_at_ms = track.last_chunk_at_ms.max(chunk.started_at_ms);
        }
    }
}

pub(in crate::transition) fn gap(capture: &mut CaptureState, gap: &CaptureGap) {
    let (recording, track) = match gap {
        CaptureGap::Track {
            recording_id,
            track,
        } => {
            let recording = of(capture, recording_id);
            (recording.map(one_more_gap), Some(track))
        }
        CaptureGap::Declared {
            recording_id,
            track,
        } => (of(capture, recording_id), Some(track)),
        CaptureGap::Unattributed => (capture.recording.as_mut().map(one_more_gap), None),
    };
    if let Some((recording, track)) = recording.zip(track)
        && let Some(track) = track_of(recording, track)
    {
        track.gaps = track.gaps.saturating_add(1);
    }
}

/// No count is lowered, and a track the state did not list is added.
pub(in crate::transition) fn sealed_record(capture: &mut CaptureState, sealed: SealedRecord) {
    let Some(recording) = of(capture, &sealed.recording_id) else {
        return;
    };
    let total = sealed.tracks.iter().map(|track| track.sealed_chunks).sum();
    recording.sealed_chunks = recording.sealed_chunks.max(total);
    for record in sealed.tracks {
        match track_of(recording, &record.name) {
            Some(track) => {
                track.sealed_chunks = track.sealed_chunks.max(record.sealed_chunks);
                track.last_chunk_at_ms = track.last_chunk_at_ms.max(record.last_chunk_at_ms);
            }
            None => recording.tracks.push(TrackProgress { gaps: 0, ..record }),
        }
    }
}

/// From the recording's start. Past the ceiling nothing is added: the order
/// to mute asks for room (`may_mute`) before it leaves.
pub(in crate::transition) fn microphone_muted(capture: &mut CaptureState, muted: bool, cx: &Step) {
    let Some(recording) = capture.recording.as_mut() else {
        return;
    };
    let at_ms = cx.now_ms.saturating_sub(recording.started_at_ms);
    if muted {
        let _ = mute(&mut recording.muted_spans, at_ms);
    } else {
        unmute(&mut recording.muted_spans, at_ms);
    }
}

fn of<'a>(capture: &'a mut CaptureState, recording_id: &str) -> Option<&'a mut Recording> {
    let recording = capture.recording.as_mut()?;
    (recording.id == recording_id).then_some(recording)
}

fn track_of<'a>(recording: &'a mut Recording, name: &str) -> Option<&'a mut TrackProgress> {
    recording.tracks.iter_mut().find(|track| track.name == name)
}

fn one_more_gap(recording: &mut Recording) -> &mut Recording {
    recording.gaps = recording.gaps.saturating_add(1);
    recording
}
