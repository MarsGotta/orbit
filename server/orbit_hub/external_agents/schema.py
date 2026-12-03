"""Additive schema for the local administrator and the agents-v1 API."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS external_installations (
    agent_id TEXT PRIMARY KEY, installation_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, permissions TEXT NOT NULL, generation INTEGER NOT NULL,
    active INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS external_credentials (
    digest TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES external_installations(agent_id),
    generation INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS external_turns (
    conversation_id TEXT NOT NULL REFERENCES sessions(id),
    turn_id TEXT NOT NULL, agent_id TEXT NOT NULL REFERENCES external_installations(agent_id),
    claim_key TEXT, claim_generation INTEGER, cancelled_ms INTEGER,
    message_id INTEGER REFERENCES messages(id), progress_seq INTEGER NOT NULL DEFAULT 0,
    progress_count INTEGER NOT NULL DEFAULT 0, closed_ms INTEGER, outcome TEXT, cause BLOB,
    PRIMARY KEY (conversation_id, turn_id));
CREATE INDEX IF NOT EXISTS external_turns_mailbox ON external_turns(agent_id, closed_ms);
CREATE INDEX IF NOT EXISTS external_turns_retention ON external_turns(closed_ms);
CREATE TABLE IF NOT EXISTS external_events (
    agent_id TEXT NOT NULL REFERENCES external_installations(agent_id),
    seq INTEGER NOT NULL, event_id TEXT NOT NULL UNIQUE, type TEXT NOT NULL,
    conversation_id TEXT NOT NULL, turn_id TEXT NOT NULL, body BLOB NOT NULL,
    PRIMARY KEY (agent_id, seq),
    FOREIGN KEY (conversation_id, turn_id)
        REFERENCES external_turns(conversation_id, turn_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS external_receipts (
    conversation_id TEXT NOT NULL, turn_id TEXT NOT NULL, key TEXT NOT NULL,
    digest TEXT NOT NULL, body TEXT NOT NULL, remaining_questions BLOB,
    PRIMARY KEY (conversation_id, turn_id, key),
    FOREIGN KEY (conversation_id, turn_id)
        REFERENCES external_turns(conversation_id, turn_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS external_turn_origins (
    conversation_id TEXT NOT NULL, turn_id TEXT NOT NULL,
    user_message_id INTEGER NOT NULL REFERENCES messages(id),
    admitted_ms INTEGER NOT NULL,
    PRIMARY KEY (conversation_id, turn_id),
    FOREIGN KEY (conversation_id, turn_id)
        REFERENCES external_turns(conversation_id, turn_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS external_interactions (
    conversation_id TEXT NOT NULL, turn_id TEXT NOT NULL,
    request_id TEXT NOT NULL, body BLOB, decision_seq INTEGER,
    PRIMARY KEY (conversation_id, turn_id, request_id),
    FOREIGN KEY (conversation_id, turn_id)
        REFERENCES external_turns(conversation_id, turn_id) ON DELETE CASCADE);
"""
