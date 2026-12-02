import { useCopy } from "../../i18n/CopyProvider";
import { Suspense, lazy, useEffect, useRef, useState, type RefObject } from "react";
import type { AppCommand } from "../../bridge/generated";
import type { UiActionStatus } from "../../bridge/generated/UiActionStatus";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { DaemonPort } from "../../bridge/port";
import { Button } from "../../design/Button";
import { IconButton } from "../../design/IconButton";

import { ChatMarkdown } from "./ChatMarkdown";
import { insertIntoComposer } from "../../shared/conversation/composer-insert";
import { quoteFragment } from "../../shared/markdown/quote-fragment";
import { CopyButton } from "./CopyButton";
import { GeneratedSurface } from "./GeneratedSurface";
import { spokenText } from "./spoken-text";
import styles from "./MessageActions.module.css";

// The editor (CodeMirror and its Markdown) loads only when an answer is opened in it.
const AnswerEditor = lazy(() => import("./AnswerEditor"));

interface AnswerProps {
  message: ChatMessage;
  report?: DaemonPort["report"];
  sessionId?: string | null;
  uiActionStatus?: UiActionStatus;
  send: (command: AppCommand) => unknown;
  /** The user's message «Reintentar» sends again; null when there is none. */
  retry: string | null;
  /** A turn is in flight: retrying waits for it to end. */
  busy: boolean;
  /** The answer being read aloud, by its message id. */
  speaking: string | null;
  /** Some voice can read it: the conversation's agent's or the default one's. */
  listenable: boolean;
}

/** The selected text inside `root`, if the selection lies wholly in it. */
function fragmentIn(root: HTMLElement | null): string | null {
  const selection = window.getSelection();
  if (root === null || selection === null) return null;
  // WebKit can report a collapsed, retargeted range for a selection inside
  // a code block's shadow root even while it exposes the selected text.
  const text = selection.toString().trim();
  if (text === "" || selection.rangeCount === 0) return null;
  const range = selection.getRangeAt(0);
  return root.contains(range.commonAncestorContainer) ? text : null;
}

/** «Responder a esto» shows while part of the answer is selected. */
function useFragment(content: RefObject<HTMLDivElement | null>) {
  const [fragment, setFragment] = useState<string | null>(null);
  useEffect(() => {
    if (fragment === null) return;
    const follow = () => setFragment(fragmentIn(content.current));
    document.addEventListener("selectionchange", follow);
    return () => document.removeEventListener("selectionchange", follow);
  }, [content, fragment]);
  return { fragment, observe: () => setFragment(fragmentIn(content.current)), setFragment };
}

/** «Escuchar», which turns to «Parar», in the accent, while the answer sounds. */
function ListenButton({
  id,
  speaking,
  text,
  send,
}: {
  id: string;
  speaking: string | null;
  text: () => string;
  send: AnswerProps["send"];
}) {
  const es = useCopy();
  const playing = speaking === id;
  return (
    <IconButton
      active={playing ? { icon: "stop", label: es.chatActions.stopListening } : undefined}
      aria-pressed={playing}
      icon="listen"
      label={es.chatActions.listen}
      onClick={() =>
        send(
          playing ? { command: "speak_stop" } : { command: "speak", message_id: id, text: text() },
        )
      }
      size={28}
    />
  );
}

/** «Responder a esto»: quotes the selected part of the answer in the composer. */
function ReplyToThis({ fragment, onDone }: { fragment: string; onDone: () => void }) {
  const es = useCopy();
  return (
    <Button
      onClick={() => {
        insertIntoComposer(quoteFragment(fragment));
        onDone();
      }}
      // Keeps the selection: a press on a button would otherwise clear it.
      onMouseDown={(event) => event.preventDefault()}
      size={28}
      variant="ghost"
    >
      {es.chatActions.replyToThis}
    </Button>
  );
}

/**
 * An answer of the assistant with what can be done with it, as icons with
 * their tooltip: copy its Markdown, hear it, ask again and open it in the
 * editor; and, while part of it is selected, quote that in the composer.
 * None of these sends anything by itself.
 */
export function AssistantAnswer(props: AnswerProps) {
  const { busy, listenable, message, retry, send, speaking } = props;
  const es = useCopy();
  const content = useRef<HTMLDivElement>(null);
  const { fragment, observe, setFragment } = useFragment(content);
  const [editing, setEditing] = useState(false);
  return (
    <>
      <div onKeyUp={observe} onMouseUp={observe} ref={content}>
        <ChatMarkdown source={answerText(message)} streaming={message.streaming} />
      </div>
      <AnswerSurface {...props} />
      {!message.streaming && (
        <div className={styles.actions}>
          <CopyButton label={es.chatActions.copyAnswer} text={() => message.text} />
          {listenable && (
            <ListenButton
              id={message.id}
              send={send}
              speaking={speaking}
              text={() => answerSpeech(content.current, message)}
            />
          )}
          <IconButton
            disabled={busy || retry === null}
            icon="refresh"
            label={es.assistant.askAgain}
            onClick={() => retry !== null && send({ command: "chat", text: retry })}
            size={28}
          />
          <IconButton
            icon="edit"
            label={es.chatActions.openEditor}
            onClick={() => setEditing(true)}
            size={28}
          />
          {fragment !== null && (
            <ReplyToThis fragment={fragment} onDone={() => setFragment(null)} />
          )}
        </div>
      )}
      {editing && (
        <Suspense fallback={<p role="status">{es.chatActions.openingEditor}</p>}>
          <AnswerEditor
            markdown={message.text}
            messageId={message.id}
            onClose={() => setEditing(false)}
            send={send}
          />
        </Suspense>
      )}
    </>
  );
}

function AnswerSurface({ message, report, send, sessionId, uiActionStatus }: AnswerProps) {
  const { ui } = message;
  if (ui === undefined) return null;
  return (
    <GeneratedSurface
      key={`${ui.id}:${ui.revision}`}
      messageId={message.id}
      report={report}
      send={send}
      sessionId={sessionId}
      status={uiActionStatus}
      ui={ui}
    />
  );
}

function answerSpeech(content: HTMLElement | null, message: ChatMessage): string {
  if (content === null) return message.text;
  const spoken = spokenText(content);
  return message.ui === undefined
    ? spoken
    : [spoken, message.ui.fallback].filter(Boolean).join("\n\n");
}

/** The hub appends fallback text to the stored answer for text-only clients. */
function answerText({ streaming, text, ui }: ChatMessage): string {
  if (ui === undefined || streaming) return text;
  if (text === ui.fallback) return "";
  const suffix = `\n\n${ui.fallback}`;
  return text.endsWith(suffix) ? text.slice(0, -suffix.length) : text;
}
