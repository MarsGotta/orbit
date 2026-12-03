import type { AgentConfig } from "../../../bridge/generated/AgentConfig";
import type { AppCommand } from "../../../bridge/generated";
import { Button } from "../../../design/Button";
import { Select } from "../../../design/Select";
import { useCopy } from "../../../i18n/CopyProvider";
import { Group, List, Row } from "../../../shared/SettingsLayout";
import { FeedbackLine, type OrderProps } from "./parts";

type Props = OrderProps & {
  config: AgentConfig;
  send?: (command: AppCommand) => unknown;
};

export function VoiceCard({ config, agentId, busy, feedback, order, send }: Props) {
  const copy = useCopy().extras.aiCopy;
  if (config.voices === undefined) return null;
  const selected = config.voice_id ?? config.default_voice_id;
  return (
    <Group label={copy.voice}>
      <List busy={busy}>
        <Row title={copy.agentVoice}>
          <Select
            label={copy.agentVoice}
            labelHidden
            value={config.voice_id ?? ""}
            disabled={busy || config.voices.length === 0}
            options={[
              { value: "", label: copy.useDefaultVoice },
              ...config.voices.map((voice) => ({
                value: voice.id,
                label: `${voice.voice} · ${voice.provider_id}`,
              })),
            ]}
            onChange={(id) =>
              void order({ call: "voice", agent_id: agentId, voice_id: id || null }, "voice")
            }
          />
          {send && (
            <Button
              disabled={busy || selected === undefined}
              onClick={() =>
                send({
                  command: "speak",
                  message_id: `voice-preview-${agentId}`,
                  agent_id: agentId,
                  text: copy.voiceSample,
                })
              }
            >
              {copy.previewVoice}
            </Button>
          )}
        </Row>
      </List>
      <FeedbackLine feedback={feedback} place="voice" />
    </Group>
  );
}
