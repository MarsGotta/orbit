import { getCopy } from "../../i18n";
import { useCopy } from "../../i18n/CopyProvider";
import { useEffect, useRef, useState } from "react";
import type { AppCommand } from "../../bridge/generated/AppCommand";
import type { VoiceNote as VoiceNoteSnapshot } from "../../bridge/generated/VoiceNote";
import type { VoiceNoteAudioSnapshot } from "../../bridge/generated/VoiceNoteAudioSnapshot";
import { Button } from "../../design/Button";
import { ConfirmCard } from "../../design/ConfirmCard";
import { Icon } from "../../design/Icon";
import { mmss } from "../../time-format";

import styles from "./AssistantView.module.css";

export interface VoiceNoteProps {
  messageId: string;
  send: (command: AppCommand) => unknown;
  voice: VoiceNoteSnapshot;
  /** The audio the user last asked to hear, when it is this note's. */
  audio?: VoiceNoteAudioSnapshot;
}

// The drawn wave of a note, as the design draws it: not its audio's levels.
const WAVE = [6, 12, 16, 9, 14, 7, 12, 5, 10, 6];

function play(media: HTMLMediaElement | null): void {
  if (media) void media.play().catch(() => undefined);
}

function voiceTranscript(voice: VoiceNoteSnapshot): string {
  return (
    voice.transcript ??
    (voice.failure
      ? getCopy().assistant.voiceFailure(voice.failure)
      : getCopy().assistant.transcribing)
  );
}

/**
 * The note's transcript, or why there is none, in a calm line whose codes are
 * its detail (`title`). A failed transcription can be asked for again from the
 * audio this Mac keeps, unless the provider refused that audio: the same
 * audio would be refused again. A failed note can always be discarded, after
 * a question in place.
 */
function VoiceTranscript({ messageId, send, voice }: Omit<VoiceNoteProps, "audio">) {
  const providerRefusedAudio = useCopy().extras.providerRefusedAudio;
  const es = useCopy();
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const [asking, setAsking] = useState(false);
  const failure = voice.transcript == null ? voice.failure : null;
  const retry = failure != null && voice.audio_available === true && !providerRefusedAudio(failure);
  return (
    <>
      <p
        className={styles.voiceTranscript}
        data-failed={failure != null || undefined}
        title={failure != null ? es.assistant.voiceFailureDetail(failure) : undefined}
      >
        {voiceTranscript(voice)}
      </p>
      {failure != null && (
        <span className={styles.voiceActions}>
          {retry && (
            <Button
              onClick={() => send({ command: "voice_retry", message_id: messageId })}
              size={28}
              variant="ghost"
            >
              {es.assistant.retryTranscription}
            </Button>
          )}
          <Button
            aria-expanded={asking}
            onClick={() => setAsking(!asking)}
            ref={setAnchor}
            size={28}
            variant="ghost"
          >
            {es.assistant.discardVoiceNote}
          </Button>
        </span>
      )}
      {asking && (
        <ConfirmCard
          anchor={anchor}
          confirmLabel={es.assistant.discardVoiceNote}
          onClose={() => setAsking(false)}
          onConfirm={() => {
            setAsking(false);
            send({ command: "voice_discard", message_id: messageId });
          }}
          title={es.assistant.discardVoiceNoteTitle}
        >
          {es.assistant.discardVoiceNoteText}
        </ConfirmCard>
      )}
    </>
  );
}

/**
 * Asks the app for a note's audio, once at a time; once answered (refused or
 * not) it can be asked again: the audio, when it came, is already on its way.
 * While it is asked the note waits: a note of another Mac comes from the hub.
 */
function useAudioRequest(messageId: string, send: VoiceNoteProps["send"]) {
  const [requested, setRequested] = useState(false);
  const request = () => {
    if (requested) return;
    setRequested(true);
    void Promise.resolve(send({ command: "voice_note_audio", message_id: messageId })).finally(() =>
      setRequested(false),
    );
  };
  return { request, requested };
}

/**
 * A note sounds only when its button is pressed, and the same button stops it.
 * The app keeps the audio last asked for, so a note drawn again (a
 * conversation opened again) may come with it: that one stays silent.
 */
function usePlayback(
  messageId: string,
  send: VoiceNoteProps["send"],
  audio: VoiceNoteAudioSnapshot | undefined,
) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const { request, requested } = useAudioRequest(messageId, send);
  const [source, setSource] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  // Pressed before its audio was here: it plays when the audio arrives.
  const wanted = useRef(false);

  useEffect(() => {
    if (audio == null || source != null) return;
    setSource(`data:audio/${audio.format};base64,${audio.bytes_base64}`);
  }, [audio, source]);

  useEffect(() => {
    if (source == null || !wanted.current) return;
    wanted.current = false;
    play(audioRef.current);
  }, [source]);

  // Leaving the conversation stops the note it was playing.
  useEffect(() => {
    const media = audioRef.current;
    return () => {
      if (media && !media.paused) media.pause();
    };
  }, []);

  const toggle = () => {
    const media = audioRef.current;
    if (playing && media) {
      media.pause();
      media.currentTime = 0;
    } else if (source != null) play(media);
    else {
      wanted.current = true;
      request();
    }
  };
  return { audioRef, playing, requested, setPlaying, source, toggle };
}

export function VoiceNote({ audio, messageId, send, voice }: VoiceNoteProps) {
  const es = useCopy();
  const { audioRef, playing, requested, setPlaying, source, toggle } = usePlayback(
    messageId,
    send,
    audio,
  );
  const [progress, setProgress] = useState(0);
  const available = voice.audio_available ?? false;
  const label = playing ? es.assistant.stopVoiceNote : es.assistant.playVoiceNote;
  const seconds = Math.max(0, voice.duration_ms / 1_000);
  return (
    <div className={styles.voice}>
      <div className={styles.voiceNote}>
        <button
          aria-busy={requested || undefined}
          aria-label={available ? label : es.assistant.audioUnavailable}
          disabled={!available}
          onClick={toggle}
          type="button"
        >
          <Icon name={playing ? "stop" : "play"} size={14} />
        </button>
        <span aria-hidden="true" className={styles.waveform}>
          {WAVE.map((height, index) => (
            <i key={index} style={{ height }} />
          ))}
        </span>
        <time>{mmss(voice.duration_ms, false)}</time>
        <progress
          aria-label={es.assistant.voiceProgress}
          className={styles.voiceProgress}
          max={seconds}
          value={progress}
        />
      </div>
      <audio
        data-testid={`voice-audio-${messageId}`}
        hidden
        onEnded={() => {
          setPlaying(false);
          setProgress(0);
        }}
        onPause={() => setPlaying(false)}
        onPlay={() => setPlaying(true)}
        onTimeUpdate={(event) => setProgress(event.currentTarget.currentTime)}
        ref={audioRef}
        src={source ?? undefined}
      />
      <VoiceTranscript messageId={messageId} send={send} voice={voice} />
    </div>
  );
}
