import { useMemo } from "react";
import type { AgentCall } from "../../../bridge/generated/AgentCall";
import type { AgentOutcome } from "../../../bridge/generated/AgentOutcome";
import type { AgentModels } from "../../../bridge/generated/AgentModels";
import { useAgentSetting } from "../../../bridge/use-agent-setting";
import { Button } from "../../../design/Button";
import { Select } from "../../../design/Select";
import { useCopy } from "../../../i18n/CopyProvider";
import type { AgentPort } from "../../../shared/agent/agent-port";
import { Group, List, Row } from "../../../shared/SettingsLayout";

function read(outcome: AgentOutcome) {
  return outcome.outcome === "agent_models" ? outcome.settings : undefined;
}

function modelValue(choice: AgentModels["choice"]) {
  return JSON.stringify(
    choice === null ? null : { provider_id: choice.provider_id, model: choice.model },
  );
}

function modelOptions(settings: AgentModels, defaultLabel: string) {
  const options = settings.options.flatMap((group) =>
    group.models.map((model) => ({
      value: JSON.stringify({ provider_id: group.provider_id, model: model.id }),
      label:
        group.label !== undefined
          ? `${group.label} · ${model.label ?? model.id}`
          : (model.label ?? model.id),
    })),
  );
  const current = modelValue(settings.choice);
  if (settings.choice !== null && !options.some((option) => option.value === current)) {
    options.push({ value: current, label: settings.choice.model });
  }
  return [{ value: "null", label: defaultLabel }, ...options];
}

export function ModelCard({
  agent,
  agentId,
  kind,
}: {
  agent: AgentPort;
  agentId: string;
  kind: string;
}) {
  const copy = useCopy();
  const labels = copy.extras.aiCopy;
  const load = useMemo<AgentCall>(() => ({ call: "models", agent_id: agentId }), [agentId]);
  const { value, error, saving, save, retry } = useAgentSetting(agent, load, read);
  const refusal = value?.catalogue_refusal;
  const catalogueError = refusal === undefined ? "" : copy.extras.agentRefusalText(refusal);
  const defaultModel = value?.default_model ?? null;
  const defaultLabel =
    defaultModel === null ? labels.runtimeModel : `${labels.operator} · ${defaultModel}`;
  return (
    <Group label={labels.agentModel} help={kind === "codex" ? labels.codexModelHelp : undefined}>
      <List busy={saving || (value === undefined && !error)}>
        {value !== undefined ? (
          <Row
            title={labels.agentModel}
            help={
              kind === "openai" && value.options.length === 0 ? labels.noToolsModels : undefined
            }
          >
            <Select
              label={labels.agentModel}
              labelHidden
              value={modelValue(value.choice)}
              disabled={saving || (value.options.length === 0 && value.choice === null)}
              options={modelOptions(value, defaultLabel)}
              onChange={(option) => {
                const choice = JSON.parse(option) as AgentModels["choice"];
                void save({ call: "model_save", agent_id: agentId, choice });
              }}
            />
          </Row>
        ) : !error ? (
          <p role="status">{labels.readingModels}</p>
        ) : null}
        {(error || catalogueError) && (
          <div>
            <p role="alert">{error || catalogueError}</p>
            <Button disabled={saving} onClick={retry} size={32}>
              {copy.agents.readAgain}
            </Button>
          </div>
        )}
      </List>
    </Group>
  );
}
