import { useCopy } from "../../i18n/CopyProvider";
import type { AppView as AppSnapshot } from "../../state/app-view";
import { useCallback, useEffect, useRef, useState } from "react";

import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { DaemonPort } from "../../bridge/port";
import type { AssistantCursor, MessagesPage } from "../../bridge/reads";

import {
  conversationView,
  turnInFlight,
  withEndedTurn,
  withNewest,
  withOlder,
  withPendingVoice,
} from "./conversation";
import { useRememberedOpening } from "./first-lines";
import { rememberHandover } from "./handover";

type Reader = NonNullable<DaemonPort["readSessionMessages"]>;

export type FirstPage = "reading" | "failed" | "read";

function firstPage(
  reads: boolean,
  sessionId: string | null,
  answered: { sessionId: string; read: boolean } | null,
): FirstPage {
  if (!reads) return "read";
  if (answered?.sessionId !== sessionId) return "reading";
  return answered.read ? "read" : "failed";
}

/**
 * When the newest page is read again: after each turn that ended, and when
 * asked to (`again`, after a failed read).
 */
function useNewestReads(inFlight: boolean) {
  const [token, setToken] = useState(0);
  const wasInFlight = useRef(inFlight);
  useEffect(() => {
    if (wasInFlight.current && !inFlight) setToken((value) => value + 1);
    wasInFlight.current = inFlight;
  }, [inFlight]);
  const again = useCallback(() => setToken((value) => value + 1), []);
  return [token, again] as const;
}

/**
 * The turn the one in view replaced in the same conversation, as it was last
 * shown: a message from the queue starts its turn as the last one ends.
 */
function useEndedTurn(sessionId: string | null, turn: ChatMessage[]): ChatMessage[] {
  const last = useRef({ sessionId, turn });
  const [ended, setEnded] = useState<{ sessionId: string | null; turn: ChatMessage[] }>({
    sessionId,
    turn: [],
  });
  useEffect(() => {
    const before = last.current;
    last.current = { sessionId, turn };
    const was = before.turn.find((message) => message.role === "user")?.id;
    const now = turn.find((message) => message.role === "user")?.id;
    if (before.sessionId === sessionId && was !== undefined && now !== undefined && was !== now)
      setEnded({ sessionId, turn: before.turn });
  }, [sessionId, turn]);
  return ended.sessionId === sessionId ? ended.turn : [];
}

/** What the thread shows: the hub's pages, the turn that just ended, the turn. */
function useShownMessages(stored: ChatMessage[], chat: AppSnapshot["chat"]): ChatMessage[] {
  const ended = useEndedTurn(chat.session_id, chat.turn);
  return conversationView(withEndedTurn(stored, ended), chat.turn, turnInFlight(chat));
}

/**
 * The open conversation, read from the hub a page at a time, with
 * the turn in progress after it and the voice notes still waiting for the
 * hub. The newest page is read when the conversation opens and again when a
 * turn ends; older ones on demand.
 */
export function useConversation(chat: AppSnapshot["chat"], read?: Reader) {
  const es = useCopy();
  const { session_id: sessionId } = chat;
  const [stored, setStored] = useState<ChatMessage[]>([]);
  const [older, setOlder] = useState<AssistantCursor | null>(null);
  const { loading, failed, setLoading, setFailed } = useReadFlags();
  const [newestToken, readNewestAgain] = useNewestReads(turnInFlight(chat));
  // The conversation whose newest page answered, and whether it was read:
  // until then nothing is known about it, which is not «no messages».
  const [answered, setAnswered] = useState<{ sessionId: string; read: boolean } | null>(null);

  useEffect(() => {
    if (!read || sessionId === null) return;
    let current = true;
    void read(sessionId, null)
      .then((answer: MessagesPage) => {
        if (!current) return;
        setAnswered({ sessionId, read: answer.state === "present" });
        // A failure says so, without its cause; so does an answer that says
        // nothing, which leaves the conversation unread, not empty.
        if (answer.state !== "present") {
          setFailed(true);
          return;
        }
        setFailed(false);
        rememberHandover(sessionId, answer.value.handed_over_from?.agent_id);
        setStored((known) => withNewest(known, answer.value.items));
        setOlder((cursor) => (newestToken === 0 ? answer.value.next : cursor));
      })
      .catch(() => {
        if (!current) return;
        setAnswered({ sessionId, read: false });
        setFailed(true);
      });
    return () => {
      current = false;
    };
  }, [newestToken, read, sessionId, chat.history_revision]);

  const loadOlder = useCallback(() => {
    if (!read || sessionId === null || older === null || loading) return;
    setLoading(true);
    setFailed(false);
    void read(sessionId, older)
      .then((answer) => {
        if (answer.state === "absent") setFailed(true);
        if (answer.state !== "present") return;
        setStored((known) => withOlder(known, answer.value.items));
        setOlder(answer.value.next);
      })
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [loading, older, read, sessionId]);

  const messages = useShownMessages(stored, chat);
  const first = firstPage(read !== undefined && sessionId !== null, sessionId, answered);
  // With no older page, the thread holds the conversation's start.
  useRememberedOpening(sessionId, first === "read" && older === null ? messages : null);

  return {
    // The voice notes this Mac keeps for the hub follow the conversation;
    // they are not part of its opening.
    messages: withPendingVoice(messages, chat.pending_voice ?? []),
    hasOlder: older !== null,
    loadOlder,
    loading,
    /**
     * Whether this conversation's first page is known: still being read, its
     * read failed (the error says so), or read. A new conversation, with
     * nothing to read, is read.
     */
    firstPage: first,
    error: failed ? es.assistant.historyFailed : null,
    /** Reads the newest page again, after a failed read. */
    retry: readNewestAgain,
  };
}

function useReadFlags() {
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  return { loading, failed, setLoading, setFailed };
}
