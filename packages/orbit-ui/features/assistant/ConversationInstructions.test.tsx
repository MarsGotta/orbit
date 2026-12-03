import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import "../../design/test-overlay-dom";
import { CopyProvider } from "../../i18n/CopyProvider";
import type { AgentPort } from "../../shared/agent/agent-port";
import { ConversationInstructions } from "./ConversationInstructions";

afterEach(cleanup);

it("saves instructions before the first Codex message and opens the saved draft", async () => {
  const agent = vi.fn<AgentPort>(async (call) => ({
    call,
    outcome: {
      outcome: "conversation_instructions",
      instructions: { text: "", max_bytes: 4096 },
    },
  }));
  const open = vi.fn<(id: string) => void>();
  render(
    <CopyProvider choice="en">
      <ConversationInstructions agent={agent} draft={{ agentId: "codex", open }} />
    </CopyProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Conversation instructions" }));
  const editor = await screen.findByRole("textbox", { name: "Conversation instructions" });
  expect(agent).toHaveBeenCalledWith({ call: "conversation_instructions", session_id: "new" });
  fireEvent.change(editor, { target: { value: "Use metres." } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(open).toHaveBeenCalledOnce());
  const id = open.mock.calls[0]?.[0];
  expect(id).toMatch(/^[a-f0-9-]{36}$/);
  expect(agent).toHaveBeenLastCalledWith({
    call: "save_conversation_instructions",
    session_id: id,
    draft_agent_id: "codex",
    text: "Use metres.",
  });
});

it("explains that an open Codex conversation keeps its original instructions", async () => {
  const agent = vi.fn<AgentPort>(async (call) => ({
    call,
    outcome: {
      outcome: "conversation_instructions",
      instructions: { text: "Use metric units.", max_bytes: 4096 },
    },
  }));
  render(
    <CopyProvider choice="en">
      <ConversationInstructions agent={agent} sessionId="birch" codex />
    </CopyProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Conversation instructions" }));
  await screen.findByRole("textbox", { name: "Conversation instructions" });
  expect(
    screen.getByText("Codex uses the instructions saved before the first message."),
  ).toBeTruthy();
});

it("reads, edits and removes the instructions of the open conversation", async () => {
  let text = "Use metric units.";
  const agent = vi.fn<AgentPort>(async (call) => {
    if (call.call === "save_conversation_instructions") text = call.text;
    return {
      call,
      outcome: {
        outcome: "conversation_instructions",
        instructions: { text, max_bytes: 4096 },
      },
    };
  });
  const title = "Conversation instructions";
  render(
    <CopyProvider choice="en">
      <ConversationInstructions agent={agent} sessionId="birch" />
    </CopyProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: title }));
  const editor = await screen.findByRole<HTMLTextAreaElement>("textbox", { name: title });
  expect(editor.value).toBe("Use metric units.");
  fireEvent.change(editor, { target: { value: "Use metres." } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: title })).toBeNull());
  expect(agent).toHaveBeenLastCalledWith({
    call: "save_conversation_instructions",
    session_id: "birch",
    text: "Use metres.",
  });
  fireEvent.click(screen.getByRole("button", { name: title }));
  fireEvent.click(await screen.findByRole("button", { name: "Remove instructions" }));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: title })).toBeNull());
  expect(agent).toHaveBeenLastCalledWith({
    call: "save_conversation_instructions",
    session_id: "birch",
    text: "",
  });
});
