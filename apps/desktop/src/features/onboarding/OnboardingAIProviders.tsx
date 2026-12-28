import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import { ProviderFields } from "orbit-ui/shared/ai-settings/ProviderFields";
import { useProviderForm } from "orbit-ui/shared/ai-settings/use-provider-form";
import type { AIView } from "./hub-ai";
import { CardActions } from "./OnboardingAICard";
import { UseCard } from "./OnboardingAIUse";
import styles from "./OnboardingView.module.css";
import type { Cards } from "./use-cards";

interface Props {
  cards: Cards;
  settings: AiSettings;
  view: AIView;
}

type Pill = { key: string; name: string } & (
  { provider: AiProvider; kind: null } | { provider: null; kind: string }
);

/**
 * The providers the hub has, by their name, and then the ones it can be given.
 * The clouds have one entry each, whose id is their kind: connecting one keeps
 * its pill, and its card open.
 */
function usePills(settings: AiSettings): Pill[] {
  const { onboardingInline: copy, settingsInline } = useCopy();
  const known = settings.providers.filter((provider) => provider.kind !== "hub");
  const clouds = [
    { key: "anthropic", kind: "anthropic", name: settingsInline.anthropic },
    { key: "openrouter", kind: "openrouter", name: settingsInline.openRouter },
  ].filter((cloud) => known.every((provider) => provider.id !== cloud.key));
  return [
    ...known.map((provider) => ({ key: provider.id, name: provider.name, provider, kind: null })),
    ...[
      ...clouds,
      { key: "new:local", kind: "local", name: copy.ownServer },
      { key: "new:api", kind: "api", name: copy.otherApi },
    ].map((pill) => ({ ...pill, provider: null })),
  ];
}

/** What the last card did, or what is needed before the voice; read aloud as it changes. */
function Announcement({ said }: Pick<Cards, "said">) {
  return (
    <div role="status">
      {said !== null && (
        <p className={`${styles.result} ${said.tone === "ok" ? styles.paired : styles.needed}`}>
          {said.text}
        </p>
      )}
    </div>
  );
}

/** «¿Prefieres otro proveedor?»: one pill each, and below them the card of the one open. */
export function AIProviders({ cards, settings, view }: Props) {
  const copy = useCopy().onboardingInline;
  const { said } = cards;
  const titleId = useId();
  const cardId = useId();
  const pills = usePills(settings);
  const first = useRef<HTMLButtonElement>(null);
  const open = pills.find((pill) => pill.key === cards.open);
  // «Elegir voz» without a provider that speaks sends the person here.
  useEffect(() => {
    if (said?.tone === "warn") first.current?.focus();
  }, [said]);
  return (
    <>
      <h2 className={styles.subtitle} id={titleId}>
        {copy.otherProvider}
      </h2>
      <p className={styles.subtitleHelp}>{copy.otherProviderHelp}</p>
      <div aria-labelledby={titleId} className={styles.primaries} role="group">
        {pills.map(({ key, name }, index) => (
          <button
            aria-controls={key === cards.open ? cardId : undefined}
            aria-expanded={key === cards.open}
            className={`${styles.primary} ${styles.provider}`}
            disabled={view.busy}
            id={cards.idOf(key)}
            key={key}
            onClick={() => cards.show(key === cards.open ? null : key)}
            ref={index === 0 ? first : undefined}
            type="button"
          >
            {name}
          </button>
        ))}
      </div>
      {open !== undefined && (
        <OpenCard cards={cards} id={cardId} pill={open} settings={settings} view={view} />
      )}
      <Announcement said={said} />
      <p className={styles.note}>{copy.shared}</p>
    </>
  );
}

/** What a pill opened: giving work to a provider of the hub, or first connecting a new one. */
function OpenCard({ cards, id, pill, settings, view }: Props & { id: string; pill: Pill }) {
  const [connected, setConnected] = useState<string | null>(null);
  const close = () => cards.show(null);
  return (
    <div aria-label={pill.name} className={styles.card} id={id} role="group">
      {pill.provider !== null ? (
        <UseCard
          connected={connected === pill.key}
          key={pill.key}
          onClose={close}
          onUsed={(text) => cards.show(null, { text, tone: "ok" })}
          provider={pill.provider}
          settings={settings}
          view={view}
        />
      ) : (
        <ConnectCard
          key={pill.key}
          kind={pill.kind}
          onClose={close}
          onConnected={(providerId) => {
            setConnected(providerId);
            cards.show(providerId);
          }}
          view={view}
        />
      )}
    </div>
  );
}

interface ConnectProps {
  kind: string;
  onClose: () => void;
  /** The hub has it now, and nothing uses it yet. */
  onConnected: (providerId: string) => void;
  view: AIView;
}

/** The fields of a new provider. The hub checks it before keeping it, up to 20 s for a server. */
function ConnectCard({ kind, onClose, onConnected, view }: ConnectProps) {
  const { extras, onboardingInline: copy } = useCopy();
  const form = useProviderForm({ view, kind });
  const box = useRef<HTMLFormElement>(null);
  // When it opens, and when the hub refuses it: the fields were disabled meanwhile.
  useEffect(() => {
    if (!view.busy) box.current?.querySelector("input")?.focus();
  }, [view.busy]);
  // The hub refuses OpenRouter without its key, as it does Anthropic.
  const keyRequired = form.keyRequired || kind === "openrouter";
  const ready = form.ready && (!keyRequired || form.key.trim() !== "");
  const connect = async (event: FormEvent) => {
    event.preventDefault();
    if (!ready || view.busy) return;
    const id = await form.save();
    if (id !== null) onConnected(id);
  };
  return (
    <form className={styles.cardBody} onSubmit={(event) => void connect(event)} ref={box}>
      <ProviderFields
        busy={view.busy}
        form={form}
        keyHelp={copy.keyHelp}
        keyRequired={keyRequired}
        size={40}
      />
      <CardActions
        onClose={onClose}
        pendingLabel={extras.aiCopy.saving}
        ready={ready}
        submit={copy.connect}
        view={view}
      />
    </form>
  );
}
