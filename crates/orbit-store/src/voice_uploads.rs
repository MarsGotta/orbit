//! The upload of a voice note's audio to the hub: one `voice_upload` job per
//! note (`voice-upload-{message_id}`). The daemon reads the hub's answer;
//! this keeps what it said. A refusal blocks the job with the hub's cause,
//! and only one cause ends by itself: the hub did not have the note's
//! message yet ([`VOICE_NOTE_UNKNOWN`]), which it has once the note is sent.
use crate::{
    Error, Job, JobState, MAX_PAYLOAD_BYTES, Result, Store,
    validation::{bounded_json, context},
};
use rusqlite::params;

/// The hub's code for a voice note whose message it does not have.
pub const VOICE_NOTE_UNKNOWN: &str = "voice_note_unknown";

/// The one upload job of the voice note `message_id`: its id cannot repeat,
/// so a note is never queued twice.
pub fn voice_upload_id(message_id: &str) -> String {
    format!("voice-upload-{message_id}")
}

impl Store {
    /// Blocks the voice upload `id` with the hub's `cause`, kept in its
    /// payload (`blocked`): which block may end is read from there.
    pub fn block_voice_upload(&mut self, id: &str, cause: &str) -> Result<()> {
        let mut job = self.voice_upload(id)?;
        job.payload["blocked"] = cause.into();
        job.state = JobState::Blocked;
        self.rewrite_job(&job)
    }

    /// The voice upload `id`, blocked because the hub did not have its
    /// note's message, goes back to the queue: the message is there now.
    /// Any other state or cause stays as it is. Says whether it went back.
    pub fn requeue_voice_upload(&mut self, id: &str) -> Result<bool> {
        let mut job = self.voice_upload(id)?;
        if job.state != JobState::Blocked || job.payload["blocked"] != VOICE_NOTE_UNKNOWN {
            return Ok(false);
        }
        if let Some(payload) = job.payload.as_object_mut() {
            payload.remove("blocked");
        }
        job.state = JobState::Queued;
        self.rewrite_job(&job)?;
        Ok(true)
    }

    fn voice_upload(&self, id: &str) -> Result<Job> {
        let job = self.get_job(id)?.ok_or(Error::NotFound)?;
        if job.kind != "voice_upload" {
            return Err(Error::Invalid("not a voice upload"));
        }
        Ok(job)
    }

    /// The job's state and payload, written together.
    fn rewrite_job(&mut self, job: &Job) -> Result<()> {
        let payload = self.cipher.encrypt(
            &context("job", &job.id),
            &bounded_json(job, MAX_PAYLOAD_BYTES)?,
        )?;
        let changed = self.connection.execute(
            "UPDATE jobs SET state = ?2, payload = ?3 WHERE id = ?1",
            params![job.id, job.state.as_str(), payload],
        )?;
        if changed != 1 {
            return Err(Error::NotFound);
        }
        Ok(())
    }
}
