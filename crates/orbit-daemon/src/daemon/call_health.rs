//! The call's health: a call with no audio, or past its authorization, stops,
//! and the log says why with the numbers that tell the causes apart. A
//! restart of its engine that the helper announced is not a silent microphone.
use super::*;

/// What `audio_engine_restarting` says.
#[derive(Deserialize)]
struct EngineRestarting<'a> {
    source: &'a str,
    stream_id: &'a str,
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
/// with past it: a restart under way has its own.
fn audio_limit(restarting: Option<u32>) -> (StopReason, Duration) {
    match restarting {
        Some(_) => (
            StopReason::EngineRestartUnfinished,
            CALL_ENGINE_RESTART_LIMIT,
        ),
        None => (StopReason::NoAudio, CALL_AUDIO_SILENCE_LIMIT),
    }
}

impl crate::daemon::audio::AudioHandle {
    /// `audio_engine_restarting`: the helper is starting a stream's stopped
    /// engine again. A live call on this daemon's microphone stream holds its
    /// `no_audio` rule until the restart's audio comes back. The stop's
    /// number in its chain and whether a call was held; nothing for a
    /// stream that is not this daemon's microphone.
    pub(in crate::daemon) fn note_engine_restarting(
        &mut self,
        event: &Value,
    ) -> Result<Option<(u32, bool)>> {
        let restart = EngineRestarting::deserialize(event)?;
        if restart.source != MICROPHONE_SOURCE
            || self.mic_stream.as_deref() != Some(restart.stream_id)
        {
            return Ok(None);
        }
        let call = self
            .call
            .as_mut()
            .filter(|call| call.closing_at_ms.is_none());
        let held = call.is_some();
        if let Some(call) = call {
            call.restarting = Some(restart.stop_in_chain);
        }
        Ok(Some((restart.stop_in_chain, held)))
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
        let (reason, limit) = audio_limit(call.restarting);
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
            .restarting
            .map_or_else(|| "none".to_owned(), |stop| stop.to_string());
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
