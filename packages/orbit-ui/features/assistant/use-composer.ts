import { useCallback, useRef, useState, type KeyboardEvent } from "react";
import { asText, useLocalDraft } from "../../state/local-drafts";
import type { AttachmentLimits } from "../../bridge/generated/AttachmentLimits";
import type { ChatSnapshot } from "../../bridge/generated/ChatSnapshot";
import type { HubLinkConnection } from "../../bridge/generated/HubLinkConnection";
import type { useCopy } from "../../i18n/CopyProvider";
import { useVoiceNote, type VoiceSend } from "./useVoiceNote";
import { useComposerInsert } from "../../shared/conversation/composer-insert";
import { turnInFlight } from "./conversation";
import { MAX_QUEUED_MESSAGES } from "./queue";
import { useAttachmentDrafts } from "./useAttachmentDrafts";

export interface ComposerProps {
  /** The hub's attachment ceilings; absent, the hub has no attachments. */
  attachmentLimits?: AttachmentLimits;
  chat: ChatSnapshot;
  daemonReady: boolean;
  hub: HubLinkConnection;
  paired: boolean;
  send: VoiceSend;
  /**
   * Why the conversation's assistant cannot answer now (its session, its
   * plan's limit): nothing is sent, what is written stays.
   */
  agentBlocked?: string | null;
}

type Copy = ReturnType<typeof useCopy>;

/**
 * Why nothing can be sent now, or that what is sent is queued, or null.
 * Writing is never stopped: what is written stays until it can be sent.
 * Without pairing the view itself says what to do, so the composer adds
 * nothing.
 */
function blockedReason(props: ComposerProps, uploading: boolean, es: Copy): string | null {
  const { chat } = props;
  const blocked = es.assistant.blocked;
  if (!props.paired) return null;
  if (props.hub !== "online") return blocked.offline;
  if (!props.daemonReady) return blocked.starting;
  if (chat.pending?.kind === "approval") return blocked.permission;
  if (chat.pending?.kind === "clarify") return blocked.question;
  if (chat.activity === "transcribing") return blocked.transcribing;
  if (turnInFlight(chat)) return blocked.answering;
  if (uploading) return blocked.uploading;
  return props.agentBlocked ?? null;
}

type Attachments = ReturnType<typeof useAttachmentDrafts>;

/**
 * Why «Enviar» cannot queue another message: the queue at its ceiling,
 * every conversation's counted, while what is sent would wait.
 */
function queueFull(chat: ChatSnapshot, es: Copy): string | undefined {
  const shown = chat.queued?.length ?? 0;
  const elsewhere = chat.queued_elsewhere?.length ?? 0;
  const waits = chat.activity !== undefined || shown > 0;
  const total = chat.queued_total ?? shown + elsewhere;
  if (!waits || total < MAX_QUEUED_MESSAGES) return undefined;
  return es.assistant.queue.full(total, MAX_QUEUED_MESSAGES, elsewhere);
}

/**
 * Sends what is written, with the files ready. Nothing written is lost: the
 * box empties (`emptied`) only once the daemon accepted the message;
 * refused (`false`, or a failure) it stays, and the view says why.
 */
function sendKeeping(
  send: VoiceSend,
  written: string,
  attachments: Attachments,
  setSending: (sending: boolean) => void,
  emptied: () => void,
) {
  const files = attachments.ready;
  const text = written.trim();
  setSending(true);
  void Promise.resolve(
    send(
      files.length > 0 ? { command: "chat", text, attachments: files } : { command: "chat", text },
    ),
  )
    .then((accepted) => {
      if (accepted === false) return;
      emptied();
      attachments.clear();
    })
    .catch(() => undefined)
    .finally(() => setSending(false));
}

/**
 * What the composer says above the box, and why «Enviar» cannot queue
 * another message. A full queue is said by «Enviar» itself; the line would
 * promise a queue.
 */
function sendingState(props: ComposerProps, uploading: boolean, sending: boolean, es: Copy) {
  const blocked = blockedReason(props, uploading, es);
  const full = queueFull(props.chat, es);
  const queuing =
    blocked === es.assistant.blocked.answering || blocked === es.assistant.blocked.transcribing;
  if (sending) return { full, reason: es.assistant.blocked.sending };
  return { full, reason: full !== undefined && queuing ? null : blocked };
}

export function useComposer(props: ComposerProps, es: Copy) {
  const { attachmentLimits, chat, daemonReady, hub, paired, send } = props;
  // Kept on this Mac until the daemon takes it: leaving the view, a quit or a
  // fall does not take it (attached files are not kept, only the text).
  const kept = useLocalDraft("chat", "", asText);
  const { value: draft, set: setDraft } = kept;
  const box = useRef<HTMLTextAreaElement>(null);
  // «Responder a esto» quotes a fragment after what is already written.
  const insert = useCallback(
    (text: string) => {
      setDraft((written) => (written.trim() === "" ? text : `${written.trimEnd()}\n\n${text}`));
      box.current?.focus();
    },
    [setDraft],
  );
  useComposerInsert(insert);
  const unavailable =
    !daemonReady || !paired || hub !== "online" || (props.agentBlocked ?? null) !== null;
  const attachments = useAttachmentDrafts(attachmentLimits);
  // A message on its way: the box keeps it until the daemon has taken it.
  const [sending, setSending] = useState(false);
  const { full, reason } = sendingState(props, attachments.uploading, sending, es);
  // The agent busy with this conversation: a new voice note waits.
  const busy = chat.pending !== null || chat.activity !== undefined;
  const voice = useVoiceNote({
    canStart: !unavailable && !busy,
    daemonListening: chat.voice.state === "listening",
    send,
  });
  // While the agent works or a note is transcribed, what is sent is queued
  // (the daemon keeps it); only its question to the person, and a queue at
  // its ceiling, hold sending back. Text, or files without text; never
  // while a file is still uploading.
  const canSend =
    !unavailable &&
    chat.pending === null &&
    full === undefined &&
    !attachments.uploading &&
    !sending &&
    (draft.trim() !== "" || attachments.ready.length > 0);
  const submit = () => {
    if (!canSend) return;
    const written = draft;
    sendKeeping(send, written, attachments, setSending, () =>
      setDraft((now) => (now === written ? "" : now)),
    );
  };
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };
  return {
    attachments,
    box,
    busy,
    canSend,
    draft,
    full,
    keyDown,
    reason,
    recovered: kept.recovered,
    setDraft,
    submit,
    unavailable,
    voice,
  };
}

export type Controls = ReturnType<typeof useComposer>;
