import { useState, type FormEvent } from "react";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import { Button } from "orbit-ui/design/Button";
import { Field } from "orbit-ui/design/Field";
import { Select } from "orbit-ui/design/Select";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import { MAX_ORBIT_VOICE_NAME_CHARS } from "orbit-ui/shared/ai-settings/ai-limits";
import { can, functionName, privacyOf, saveVoice, type AIView, type Voice } from "./hub-ai";
import { CardActions, focusOnMount, Missing } from "./OnboardingAICard";
import styles from "./OnboardingView.module.css";
import type { Cards } from "./use-cards";

const CARD = "voice";

/** Every model that speaks, of any provider the hub has. */
function speakersOf(settings: AiSettings) {
  return settings.providers.flatMap((provider) =>
    provider.models
      .filter((model) => can(model, "speech"))
      .map((model) => ({
        key: JSON.stringify([provider.id, model.id]),
        label: `${provider.name} · ${model.id}`,
        provider,
        model: model.id,
      })),
  );
}

interface Props {
  cards: Cards;
  settings: AiSettings;
  view: AIView;
  voice: Voice;
}

/** «Voz de los asistentes»: the one chosen, or «Elegir voz» with its model and name below. */
export function VoiceRow({ cards, settings, view, voice }: Props) {
  const copy = useCopy().onboardingInline;
  const open = cards.open === CARD;
  const unchosen = voice.state === "unchosen";
  const detail =
    voice.state === "chosen" ? voice.voice : unchosen ? copy.voiceWhy : copy.voicePerAssistant;
  return (
    <li className={styles.aiRow} id={cards.idOf(`${CARD}-row`)} tabIndex={-1}>
      <div className={styles.permissionRow}>
        <span className={styles.rowText}>
          <strong>{functionName("speech")}</strong>
          <span>{detail}</span>
        </span>
        {unchosen ? (
          <span className={styles.rowActions}>
            <Missing>{copy.voiceUnchosen}</Missing>
            <Button
              aria-expanded={open}
              disabled={view.busy}
              id={cards.idOf(CARD)}
              onClick={() =>
                speakersOf(settings).length === 0
                  ? cards.show(null, { text: copy.voiceNeedsProvider, tone: "warn" })
                  : cards.show(open ? null : CARD)
              }
              size={28}
              variant="outline"
            >
              {copy.chooseVoice}
            </Button>
          </span>
        ) : (
          <span className={styles.granted}>{copy.voiceChosen}</span>
        )}
      </div>
      {open && unchosen && (
        <VoiceForm onClose={() => cards.show(null)} settings={settings} view={view} />
      )}
    </li>
  );
}

function VoiceForm({
  onClose,
  settings,
  view,
}: Pick<Props, "settings" | "view"> & { onClose: () => void }) {
  const { extras, onboardingInline: copy } = useCopy();
  const [chosen, setChosen] = useState("");
  const [name, setName] = useState("");
  const [id] = useState(() => window.crypto.randomUUID());
  const speakers = speakersOf(settings);
  const speaker =
    speakers.length === 1 ? speakers[0] : speakers.find((each) => each.key === chosen);
  const ready = speaker !== undefined && name.trim() !== "";
  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!ready || view.busy) return;
    const voice = { provider_id: speaker.provider.id, model: speaker.model, voice: name.trim() };
    if (await saveVoice(view, id, voice)) onClose();
  };
  return (
    <form className={styles.voiceForm} onSubmit={(event) => void save(event)}>
      <Select
        className={styles.wide}
        disabled={view.busy}
        label={extras.aiCopy.speechProvider}
        onChange={setChosen}
        options={[
          ...(speakers.length === 1 ? [] : [{ value: "", label: copy.chooseModel }]),
          ...speakers.map(({ key, label }) => ({ value: key, label })),
        ]}
        ref={focusOnMount}
        value={speaker?.key ?? ""}
      />
      <Field
        disabled={view.busy}
        help={speaker && privacyOf(speaker.provider, "speak")}
        label={extras.aiCopy.voiceName}
        maxLength={MAX_ORBIT_VOICE_NAME_CHARS}
        onChange={(event) => setName(event.currentTarget.value)}
        size={40}
        value={name}
      />
      <CardActions onClose={onClose} ready={ready} submit={copy.useVoice} view={view} />
    </form>
  );
}
