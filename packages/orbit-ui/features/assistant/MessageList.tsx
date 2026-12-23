import { Fragment, type ReactNode } from "react";
import type { AgentWork } from "../../bridge/generated/AgentWork";
import type { ChatSnapshot } from "../../bridge/generated/ChatSnapshot";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { VoiceNoteAudioSnapshot } from "../../bridge/generated/VoiceNoteAudioSnapshot";
import type { DaemonPort } from "../../bridge/port";
import { Icon } from "../../design/Icon";
import { useCopy } from "../../i18n/CopyProvider";
import { AgentWorkView, AnswerHead, offlineMarks, type StepWait, workSummary } from "./AgentWork";
import { AssistantAnswer } from "./AssistantAnswer";
import { AttachmentGallery } from "./AttachmentGallery";
import { CopyButton } from "./CopyButton";
import { MessageAttachments } from "./MessageAttachments";
import { retryText } from "./conversation-markdown";
import { VoiceNote, type VoiceNoteProps } from "./VoiceNote";
import type { Macs } from "./WorkMacs";
import styles from "./AssistantView.module.css";

interface Answering {
  report?: DaemonPort["report"];
  sessionId?: string | null;
  uiActions?: ChatSnapshot["ui_actions"];
  /** A turn is in flight: «Volver a preguntar» waits for it. */
  busy?: boolean;
  /** The answer being read aloud, by its message id. */
  speaking?: string | null;
  /** «Escuchar» is offered: some voice can read this conversation's answers. */
  listenable?: boolean;
}

/** A message of the user: its files above, its words in a bubble, «Copiar» on hover. */
function UserMessage({
  message,
  send,
  voiceAudio,
}: {
  message: ChatMessage;
  send: VoiceNoteProps["send"];
  voiceAudio?: VoiceNoteAudioSnapshot;
}) {
  const es = useCopy();
  if (message.ui_action) {
    const { action, values } = message.ui_action;
    return (
      <article aria-label={es.assistant.uiActionLabel} className={styles.user}>
        <p className={styles.bubble}>
          {es.assistant.uiActionSummary(action)}
          {Object.keys(values).length > 0 && (
            <>
              <br />
              {JSON.stringify(values)}
            </>
          )}
        </p>
      </article>
    );
  }
  return (
    <article aria-label={es.assistant.yourMessage} className={styles.user}>
      {message.attachments !== undefined && message.attachments.length > 0 && (
        <MessageAttachments attachments={message.attachments} />
      )}
      {message.voice ? (
        <VoiceNote
          audio={voiceAudio?.message_id === message.id ? voiceAudio : undefined}
          messageId={message.id}
          send={send}
          voice={message.voice}
        />
      ) : (
        message.text !== "" && (
          <>
            <p className={styles.bubble}>{message.text}</p>
            <div className={styles.userActions}>
              <CopyButton label={es.chatActions.copyMessage} text={() => message.text} />
            </div>
          </>
        )
      )}
    </article>
  );
}

/** An answer, without a bubble: the agent and its work above, then its Markdown. */
function Answer({
  answering,
  head,
  message,
  retry,
  send,
}: {
  answering: Answering;
  head: ReactNode;
  message: ChatMessage;
  retry: string | null;
  send: VoiceNoteProps["send"];
}) {
  const es = useCopy();
  return (
    <article aria-label={es.assistant.answerLabel} className={styles.answer}>
      {head}
      {message.attachments !== undefined && message.attachments.length > 0 && (
        <MessageAttachments attachments={message.attachments} />
      )}
      <AssistantAnswer
        busy={answering.busy ?? false}
        listenable={answering.listenable ?? true}
        message={message}
        report={answering.report}
        retry={retry}
        send={send}
        sessionId={answering.sessionId}
        uiActionStatus={message.ui ? answering.uiActions?.[message.ui.id] : undefined}
        speaking={answering.speaking ?? null}
      />
      {message.streaming && <span aria-hidden="true" className={styles.cursor} />}
      {message.receipts.length > 0 && (
        <ul className={styles.receipts}>
          {message.receipts.map((receipt) => (
            <li key={`${receipt.kind}-${receipt.path}`}>
              <span className={styles.receiptCheck}>
                <Icon name="check" size={14} />
              </span>
              <span>{receipt.label}</span>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

/** An earlier answer's line: what its turn did, as the hub kept it; nothing when it kept none. */
function StoredWork({ macs, message }: { macs?: Macs; message: ChatMessage }) {
  const summary = message.work == null ? "" : workSummary(message.work, macs);
  return (
    <AnswerHead>
      {summary === "" ? null : (
        <span className={styles.storedWork}>
          {summary}
          {offlineMarks(message.work?.devices, macs)}
        </span>
      )}
    </AnswerHead>
  );
}

/**
 * The conversation: the user's messages on the right, the agent's answers
 * at reading width with what it did on their first line. A turn still
 * without an answer shows its work alone, and `children` (what the agent
 * waits for, a failure) after it.
 */
export function MessageList({
  children,
  messages,
  send,
  voiceAudio,
  work,
  workInFlight = false,
  wait = null,
  macs,
  ...answering
}: {
  children?: ReactNode;
  messages: ChatMessage[];
  send: VoiceNoteProps["send"];
  voiceAudio?: VoiceNoteAudioSnapshot;
  /** What the agent did in the last turn; it heads that turn's answer. */
  work?: AgentWork | null;
  workInFlight?: boolean;
  /** What the running step of the turn in flight waits for. */
  wait?: StepWait;
  /** The hub's Macs as the chat knows them: which steps name theirs. */
  macs?: Macs;
} & Answering) {
  const es = useCopy();
  const asked = work == null ? -1 : messages.findIndex((message) => message.id === work.turn_id);
  const answered = asked >= 0 && messages[asked + 1]?.role === "assistant";
  // An ended turn's work is folded even while the next one runs.
  const working = workInFlight && work?.ended_at_ms == null;
  const workView =
    work == null ? null : <AgentWorkView inFlight={working} macs={macs} wait={wait} work={work} />;
  return (
    <AttachmentGallery messages={messages}>
      {messages.map((message, index) => (
        <Fragment key={message.id}>
          {message.role === "assistant" ? (
            <Answer
              answering={answering}
              head={
                answered && index === asked + 1 ? (
                  workView
                ) : (
                  <StoredWork macs={macs} message={message} />
                )
              }
              message={message}
              retry={retryText(messages, index)}
              send={send}
            />
          ) : (
            <UserMessage message={message} send={send} voiceAudio={voiceAudio} />
          )}
          {index === asked && !answered && (
            <article aria-label={es.assistant.workingLabel} className={styles.answer}>
              {workView}
            </article>
          )}
        </Fragment>
      ))}
      {children}
    </AttachmentGallery>
  );
}
