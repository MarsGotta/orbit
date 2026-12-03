import { useMemo, useState } from "react";
import type { AppCommand } from "../../bridge/generated";
import type { AgentCall } from "../../bridge/generated/AgentCall";
import type { AgentOutcome } from "../../bridge/generated/AgentOutcome";
import type { ConversationInstructions as Instructions } from "../../bridge/generated/ConversationInstructions";
import { textBytes, useAgentSetting } from "../../bridge/use-agent-setting";
import { Button } from "../../design/Button";
import { Dialog } from "../../design/Dialog";
import { Icon } from "../../design/Icon";
import { Skeleton } from "../../design/Skeleton";
import { useCopy } from "../../i18n/CopyProvider";
import type { AgentPort } from "../../shared/agent/agent-port";
import type { With } from "./thread-extras";
import styles from "./AssistantView.module.css";

const read = (outcome: AgentOutcome) =>
  outcome.outcome === "conversation_instructions" ? outcome.instructions : undefined;

type Draft = { agentId: string; open: (id: string) => unknown };
type Target =
  | { sessionId: string; codex?: boolean; draft?: never }
  | { sessionId?: never; codex?: never; draft: Draft };

export function ConversationInstructionControl({
  sessionId,
  thread,
  send,
}: {
  sessionId: string | null;
  thread: Pick<With, "agent" | "port">;
  send: (command: AppCommand) => unknown;
}) {
  const { agent, port } = thread;
  if (!port) return null;
  if (sessionId !== null) {
    return (
      <ConversationInstructions
        key={sessionId}
        agent={port}
        sessionId={sessionId}
        codex={agent?.service === "codex"}
      />
    );
  }
  if (agent?.service !== "codex") return null;
  const open = (id: string) => send({ command: "session_open", id, agent_id: agent.id });
  return (
    <ConversationInstructions key={agent.id} agent={port} draft={{ agentId: agent.id, open }} />
  );
}

export function ConversationInstructions({
  agent,
  codex,
  sessionId,
  draft,
}: { agent: AgentPort } & Target) {
  const copy = useCopy().chatActions;
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        aria-label={copy.conversationInstructions}
        title={copy.conversationInstructions}
        onClick={() => setOpen(true)}
        size={32}
        variant="ghost"
      >
        <Icon name="edit" size={16} />
      </Button>
      {open && (
        <InstructionsDialog
          agent={agent}
          sessionId={sessionId ?? "new"}
          draft={draft}
          subtitle={
            codex === true || draft !== undefined
              ? copy.codexInstructionsHelp
              : copy.instructionsHelp
          }
          close={() => setOpen(false)}
        />
      )}
    </>
  );
}

function InstructionsDialog({
  agent,
  sessionId,
  draft,
  subtitle,
  close,
}: {
  agent: AgentPort;
  sessionId: string;
  draft?: Draft;
  subtitle: string;
  close: () => void;
}) {
  const c = useCopy();
  const [draftId] = useState(() => (draft ? crypto.randomUUID() : null));
  const load = useMemo<AgentCall>(
    () => ({ call: "conversation_instructions", session_id: sessionId }),
    [sessionId],
  );
  const view = useAgentSetting(agent, load, read);
  if (view.value !== undefined) {
    const save = async (text: string) => {
      const call: AgentCall = {
        call: "save_conversation_instructions",
        session_id: sessionId,
        text,
      };
      if (draft !== undefined && draftId !== null) {
        call.session_id = draftId;
        call.draft_agent_id = draft.agentId;
      }
      if (await view.save(call)) {
        close();
        if (draftId !== null) draft?.open(draftId);
      }
    };
    return (
      <InstructionsForm
        view={view}
        initial={view.value}
        close={close}
        save={save}
        subtitle={subtitle}
      />
    );
  }
  return (
    <Dialog title={c.chatActions.conversationInstructions} onClose={close}>
      {view.error ? (
        <>
          <p role="alert">{view.error}</p>
          <Button onClick={view.retry}>{c.failure.retry}</Button>
        </>
      ) : (
        <Skeleton widths={["45%", "75%"]} />
      )}
    </Dialog>
  );
}

function InstructionsForm({
  view,
  initial,
  subtitle,
  close,
  save,
}: {
  view: ReturnType<typeof useAgentSetting<Instructions>>;
  initial: Instructions;
  subtitle: string;
  close: () => void;
  save: (text: string) => Promise<void>;
}) {
  const c = useCopy();
  const [draft, setDraft] = useState(initial.text);
  const bytes = textBytes(draft);
  const invalid = bytes > initial.max_bytes;
  const dismiss = view.saving ? () => undefined : close;
  return (
    <Dialog
      title={c.chatActions.conversationInstructions}
      subtitle={subtitle}
      onClose={dismiss}
      footer={
        <>
          {initial.text !== "" && (
            <Button disabled={view.saving} onClick={() => void save("")}>
              {c.chatActions.removeInstructions}
            </Button>
          )}
          <Button disabled={view.saving} onClick={dismiss}>
            {c.settingsInline.cancel}
          </Button>
          <Button
            disabled={draft === initial.text || invalid || view.saving}
            variant="accent"
            onClick={() => void save(draft)}
          >
            {c.controls.save}
          </Button>
        </>
      }
    >
      <textarea
        aria-label={c.chatActions.conversationInstructions}
        aria-invalid={invalid}
        className={styles.instructionText}
        disabled={view.saving}
        rows={5}
        value={draft}
        onChange={(event) => setDraft(event.currentTarget.value)}
      />
      <p className={styles.instructionBytes}>
        {c.settingsInline.contextBytes(bytes, initial.max_bytes)}
      </p>
      {view.error && <p role="alert">{view.error}</p>}
    </Dialog>
  );
}
