import { useState } from "react";
import { useCopy } from "../../i18n/CopyProvider";
import { Button } from "../../design/Button";
import { Select } from "../../design/Select";
import { TextInput } from "../../design/TextInput";
import { Group, List, Row } from "../../shared/SettingsLayout";
import type { useAISettings } from "../../shared/ai-settings/use-ai-settings";

// The provider identifier field, bounded with the hub in contracts/constants.json.
const MAX_ORBIT_VOICE_NAME_CHARS = 64;

type View = ReturnType<typeof useAISettings>;

export function OrbitVoices({ view }: { view: View }) {
  const copy = useCopy().extras.aiCopy;
  const settings = view.settings;
  if (settings?.voices === undefined) return null;
  const providers = settings.providers;
  return (
    <Group label={copy.voices}>
      <List busy={view.busy}>
        <Row title={copy.defaultVoice}>
          <Select
            label={copy.defaultVoice}
            labelHidden
            disabled={view.busy || settings.voices.length === 0}
            value={settings.default_voice_id ?? ""}
            onChange={(voiceId) =>
              void view.call({ call: "ai_default_voice", voice_id: voiceId || null })
            }
            options={[
              { value: "", label: copy.noVoice },
              ...settings.voices.map((voice) => ({
                value: voice.id,
                label: `${voice.voice} · ${providers.find((provider) => provider.id === voice.provider_id)?.name ?? voice.provider_id}`,
              })),
            ]}
          />
        </Row>
        <AddVoice view={view} />
      </List>
    </Group>
  );
}

function AddVoice({ view }: { view: View }) {
  const copy = useCopy().extras.aiCopy;
  const [name, setName] = useState("");
  const [modelKey, setModelKey] = useState("");
  const models = (view.settings?.providers ?? []).flatMap((provider) =>
    provider.models
      .filter((model) => model.capabilities.includes("speech"))
      .map((model) => ({
        key: JSON.stringify([provider.id, model.id]),
        label: `${provider.name} · ${model.id}`,
        provider_id: provider.id,
        model: model.id,
      })),
  );
  const model = models.find((entry) => entry.key === modelKey) ?? models[0];
  return (
    <Row title={copy.addVoice} help={model ? undefined : copy.noSpeechProvider}>
      {model && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            const voice = {
              provider_id: model.provider_id,
              model: model.model,
              voice: name.trim(),
            };
            void view
              .call({ call: "ai_voice_save", voice_id: crypto.randomUUID(), voice })
              .then((saved) => {
                if (saved) setName("");
              });
          }}
        >
          <Select
            label={copy.speechProvider}
            value={model.key}
            options={models.map((entry) => ({ value: entry.key, label: entry.label }))}
            onChange={setModelKey}
            disabled={view.busy}
          />
          <label>
            {copy.voiceName}
            <TextInput
              value={name}
              disabled={view.busy}
              maxLength={MAX_ORBIT_VOICE_NAME_CHARS}
              onChange={(event) => setName(event.currentTarget.value)}
            />
          </label>
          <Button type="submit" disabled={view.busy || !name.trim()}>
            {copy.addVoice}
          </Button>
        </form>
      )}
    </Row>
  );
}
