//! The call's health: a call with no audio, or past its authorization, stops,
//! and the log says why with the numbers that tell the causes apart. A stop
//! or a restart of its engine that the helper said is not a silent microphone.
use super::*;

/// Which stream `audio_engine_stopped` and `audio_engine_restarting` are of.
#[derive(Deserialize)]
struct EngineStream<'a> {
    source: &'a str,
    stream_id: &'a str,
}

/// What `audio_engine_restarting` adds: the stop's number in its chain.
#[derive(Deserialize)]
struct EngineRestarting {
    stop_in_chain: u32,
}

/// The cause token a stop is said with: one word per cause.
pub(super) fn stop_cause(reason: StopReason) -> &'static str {
    match reason {
        StopReason::Unauthorized => "unauthorized",
        StopReason::GenerationChanged => "generation_changed",
        StopReason::ProcessingLost => "processing_lost",
        StopReason::Discontinuity => "discontinuity",
        StopReason::Expired => "expired",
        StopReason::Idle => "idle",
        StopReason::NoAudio => "no_audio",
        StopReason::EngineRestartUnfinished => "audio_engine_restart_unfinished",
    }
}

/// The limit a call's missing frames are judged by, and the cause it stops
/// with past it: an engine said stopped or restarting has its own.
fn audio_limit(hold: Option<EngineHold>) -> (StopReason, Duration) {
    match hold {
        Some(_) => (
            StopReason::EngineRestartUnfinished,
            CALL_ENGINE_RESTART_LIMIT,
        ),
        None => (StopReason::NoAudio, CALL_AUDIO_SILENCE_LIMIT),
    }
}

impl crate::daemon::audio::AudioHandle {
    /// `audio_engine_stopped` (`restarting` false): a stream's engine
    /// stopped, said off the helper's main thread before it decides; or
    /// `audio_engine_restarting`: the helper is starting it again. A live
    /// call on this daemon's microphone stream holds its `no_audio` rule
    /// until the audio comes back; both notices of one stop are one hold
    /// (`EngineHold::over`). The hold and whether a call was held; nothing
    /// for a stream that is not this daemon's microphone.
    pub(in crate::daemon) fn note_engine_hold(
        &mut self,
        event: &Value,
        restarting: bool,
    ) -> Result<Option<(EngineHold, bool)>> {
        let stream = EngineStream::deserialize(event)?;
        let notice = if restarting {
            EngineHold::Restarting(EngineRestarting::deserialize(event)?.stop_in_chain)
        } else {
            EngineHold::Stopped
        };
        if stream.source != MICROPHONE_SOURCE
            || self.mic_stream.as_deref() != Some(stream.stream_id)
        {
            return Ok(None);
        }
        let call = self
            .call
            .as_mut()
            .filter(|call| call.closing_at_ms.is_none());
        Ok(Some(match call {
            Some(call) => (
                *call.engine_hold.insert(notice.over(call.engine_hold)),
                true,
            ),
            None => (notice, false),
        }))
    }
}

impl Runtime {
    pub(in crate::daemon) async fn check_call_health(&mut self) -> Result<()> {
        let Some(call) = self
            .audio
            .call
            .as_ref()
            .filter(|call| call.closing_at_ms.is_none())
        else {
            return Ok(());
        };
        // A frame still in the loop's queue was sent; absence is judged only
        // once nothing is waiting.
        let (reason, limit) = audio_limit(call.engine_hold);
        if call.last_audio.elapsed() <= limit || call.queued_native_events != 0 {
            return Ok(());
        }
        self.log_call_idle_stop(reason, now());
        self.stop_call_for_reason(reason).await
    }

    /// Why a call stopped for lack of audio or of conversation, with the
    /// numbers that tell one from the other and a held loop from both.
    pub(super) fn log_call_idle_stop(&self, reason: StopReason, now_ms: i64) {
        let Some(call) = self.audio.call.as_ref() else {
            return;
        };
        let deimos_speaking = call.playback_active || self.assistant.speech_task.active().is_some();
        let limit_ms = match reason {
            StopReason::NoAudio => CALL_AUDIO_SILENCE_LIMIT.as_millis().to_string(),
            StopReason::EngineRestartUnfinished => {
                CALL_ENGINE_RESTART_LIMIT.as_millis().to_string()
            }
            StopReason::Unauthorized
            | StopReason::GenerationChanged
            | StopReason::ProcessingLost
            | StopReason::Discontinuity
            | StopReason::Expired
            | StopReason::Idle => orbit_core::silence::CALL_SILENCE_MS.to_string(),
        };
        let stop_in_chain = call
            .engine_hold
            .map_or_else(|| "none".to_owned(), EngineHold::stop_in_chain);
        self.log(
            "call_stopped_idle",
            &[
                ("cause", stop_cause(reason)),
                (
                    "last_frame_age_ms",
                    &call.last_audio.elapsed().as_millis().to_string(),
                ),
                (
                    "user_silent_ms",
                    &now_ms
                        .saturating_sub(call.detector.last_activity_ms())
                        .to_string(),
                ),
                ("limit_ms", &limit_ms),
                (
                    "queued_native_events",
                    &call.queued_native_events.to_string(),
                ),
                (
                    "deimos_speaking",
                    if deimos_speaking { "true" } else { "false" },
                ),
                ("last_tick_ms", &call.last_tick.as_millis().to_string()),
                ("frames", &call.frames_heard.to_string()),
                ("stop_in_chain", &stop_in_chain),
            ],
        );
    }
}
