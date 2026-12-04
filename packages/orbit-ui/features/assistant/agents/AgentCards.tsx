import { useCopy } from "../../../i18n/CopyProvider";
import type { AppCommand } from "../../../bridge/generated";
import type { Agent } from "../../../bridge/generated/Agent";
import { Button } from "../../../design/Button";
import { useFeedback } from "../../../design/feedback";
import { Skeleton } from "../../../design/Skeleton";
import { SkeletonRows } from "../../../shared/SettingsLayout";
import { ModelCard } from "./ModelCard";
import { VoiceCard } from "./VoiceCard";
import { AccessCard } from "./AccessCard";
import styles from "./Agents.module.css";

import { PersonalityCard } from "./PersonalityCard";
import { WorkingFolderCard } from "./WorkingFolderCard";
import { SkillsCard } from "./SkillsCard";
import { useAgentConfig } from "./use-agent-config";
import type { AgentPort } from "../../../shared/agent/agent-port";

/** The configuration still coming from the hub: its shape, and what is being read. */
function Loading({ name }: { name: string }) {
  const copy = useCopy().agents;
  return (
    <div aria-busy="true" className={styles.panel}>
      <p className={styles.kind} role="status">
        {copy.loading(name)}
      </p>
      <div className={styles.personality}>
        <Skeleton widths={["92%", "78%", "40%"]} />
      </div>
      <SkeletonRows rows={5} />
    </div>
  );
}

/**
 * One agent's personality, what it may use and its skills, read from the hub
 * and changed there. Each assistant's own settings (its gear) show it. A
 * switch is configuration, not a confirmation: it is sent as it is flipped,
 * and what the agent's kind does not allow is shown with its cause.
 */
export function AgentCards({
  agent,
  target,
  send,
}: {
  agent: AgentPort;
  target: Agent;
  send?: (command: AppCommand) => unknown;
}) {
  const copy = useCopy().agents;
  const { view, feedback, busy, reload, order, skill, say } = useAgentConfig(agent, target.id);
  const personalitySave = useFeedback();
  if (view.state === "loading") return <Loading name={target.name} />;
  if (view.state === "failed")
    return (
      <div className={styles.panel}>
        <p className={styles.alert} role="alert">
          {view.text}
        </p>
        <div>
          <Button onClick={reload} size={32}>
            {copy.readAgain}
          </Button>
        </div>
      </div>
    );
  const { config } = view;
  // Hermes's line already says where each part is changed.
  const explained = config.kind === "hermes";
  const props = { agentId: target.id, busy, feedback, order, explained };
  return (
    <div className={styles.panel}>
      <PersonalityCard
        // A new text from the hub replaces the editor; one unchanged keeps
        // what the user is writing.
        key={config.personality.text}
        name={target.name}
        personality={config.personality}
        saving={personalitySave}
        {...props}
      />
      {config.working_folder !== undefined && (
        <WorkingFolderCard key={config.working_folder} path={config.working_folder} {...props} />
      )}
      {config.model_selection === true && (
        <ModelCard agent={agent} agentId={target.id} kind={config.kind} />
      )}
      <VoiceCard config={config} send={send} {...props} />
      <AccessCard access={config.access} {...props} />
      <SkillsCard read={skill} say={say} skills={config.skills} {...props} />
    </div>
  );
}
