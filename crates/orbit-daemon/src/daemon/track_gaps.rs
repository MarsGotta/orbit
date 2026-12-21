//! What a gap the helper declares does to its one track, beyond being
//! counted. The helper stops or restarts one track without cutting the
//! other, and says so with a `gap`; the recording goes on.
use super::Runtime;
use anyhow::Result;
use orbit_core::notice::{Notice, NoticeCode, NoticeKey};
use orbit_core::{CapturePhase, Event};

/// One track stopped and is not coming back; the other goes on.
pub(super) const TRACK_STOPPED: &str = "track_stopped";

/// macOS stopped the microphone's engine on the same devices and the helper
/// started the same stream again, in the same mode and pipeline
/// (`AudioRouteResume.Cause.engineRestarted` in the helper).
pub(super) const AUDIO_ENGINE_RESTARTED: &str = "audio_engine_restarted";

impl Runtime {
    /// `duration_ns`: the hole the producer measured, when it could.
    pub(super) async fn track_gap(
        &mut self,
        source: &str,
        reason: Option<&str>,
        duration_ns: Option<u64>,
    ) -> Result<()> {
        match (source, reason) {
            // `system_audio_restarted` (the system's audio stream stopped and
            // the helper started it again under the same stream id): the
            // producer's sequence starts over.
            // Every declared gap already sealed the tail and restarted the
            // source's sequence (`on_native_gap`); nothing more is owed.
            // The helper moved a meeting's microphone to the new device under
            // a voice note: the note, which would join two devices, is
            // cancelled and kept unsent; the meeting goes on.
            ("mic_local", Some("audio_device_changed")) => {
                let mut notice = Notice::new(NoticeCode::AudioRouteRecovered);
                if let Some(duration_ns) = duration_ns {
                    self.log(
                        "audio_route_gap",
                        &[("duration_ns", &duration_ns.to_string())],
                    );
                    notice = notice.with(NoticeKey::ElapsedMs, duration_ns / 1_000_000);
                } else {
                    self.log("audio_route_gap", &[("duration_unknown", "true")]);
                }
                if !self.state.privacy_stopped()
                    && !self.audio.audio_is_draining()
                    && self
                        .state
                        .durable
                        .capture
                        .recording
                        .as_ref()
                        .is_some_and(|recording| recording.phase == CapturePhase::Recording)
                {
                    self.say(notice);
                }
                if self.state.durable.voice.voice_active {
                    self.apply(Event::VoiceCancel).await?;
                    self.say(NoticeCode::VoiceNoteCancelledByAudioRoute);
                }
            }
            // The same device, so the note never joins two: it goes on, and
            // its next frame follows the hole (`VoiceBuffer::skip_hole`).
            ("mic_local", Some(AUDIO_ENGINE_RESTARTED)) => {}
            (_, Some(TRACK_STOPPED)) => {
                // A call's application that quits ends the call's recording,
                // as the whole-capture cut it used to be did; that end is
                // what is said then.
                if source == "remote_app" {
                    self.call_capture_cut("system_audio_stream_stopped").await;
                }
                if self.recording_active() {
                    self.say(
                        Notice::new(NoticeCode::TrackStopped).with_token(NoticeKey::Origin, source),
                    );
                }
            }
            _ => {}
        }
        Ok(())
    }
}
