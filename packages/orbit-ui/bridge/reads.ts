import type { ChatMessage } from "./generated/ChatMessage";
import type { ChatSessionSummary } from "./generated/ChatSessionSummary";
import type { ReadKnowledge } from "./generated/ReadKnowledge";
import type { ReadPageValue } from "./generated/ReadPageValue";

export type { AssistantCursor } from "./generated/AssistantCursor";

export type ReadPage<T> = ReadKnowledge<ReadPageValue<T>>;
export type SessionPage = ReadPage<ChatSessionSummary>;
/** One page of a conversation, read from the hub. */
export type MessagesPage = ReadPage<ChatMessage>;
