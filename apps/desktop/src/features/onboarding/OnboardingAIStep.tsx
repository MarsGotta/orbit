import { useState } from "react";
import type { Agent } from "orbit-ui/bridge/generated/Agent";
import type { AiFunction } from "orbit-ui/bridge/generated/AiFunction";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import { Button } from "orbit-ui/design/Button";
import { Loading } from "orbit-ui/design/Spinner";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import { functionName, functionsOf, missingOf, placeOf, voiceOf, type AIView } from "./hub-ai";
import { Missing } from "./OnboardingAICard";
import { AIProviders } from "./OnboardingAIProviders";
import { VoiceRow } from "./OnboardingAIVoice";
import { Step } from "./OnboardingSteps";
import styles from "./OnboardingView.module.css";
import { useCards } from "./use-cards";

interface Props {
  agents: readonly Agent[];
  onPair: () => void;
  paired: boolean;
  /** The hub's AI, read once for this step and «Listo». */
  view: AIView;
}

/**
 * Step 5, «Tu IA»: what the hub's AI does and where, and another provider
 * connected and given work in the same place. Nothing here blocks, and
 * nothing leaves the hub until the person says so.
 */
export function AIStep({ agents, onPair, paired, view }: Props) {
  const copy = useCopy().onboardingInline;
  if (paired && view.settings !== null)
    return <HubAI agents={agents} settings={view.settings} view={view} />;
  return (
    <Step lead={copy.unread} title={copy.title}>
      {!paired ? <NeedsHub onPair={onPair} /> : <Unread view={view} />}
    </Step>
  );
}

/** The wait of the first read, or why there is none. «Reintentar» stays while it reads again, with the focus it has. */
function Unread({ view }: Pick<Props, "view">) {
  const copy = useCopy().onboardingInline;
  const [retried, setRetried] = useState(false);
  if (view.error === "" && !retried)
    return (
      <div className={styles.waiting}>
        <Loading size={12}>{copy.reading}</Loading>
      </div>
    );
  const retry = () => {
    setRetried(true);
    void view.call({ call: "ai_settings" });
  };
  return (
    <>
      {view.error !== "" && (
        <p className={`${styles.result} ${styles.failed}`} role="alert">
          {view.error}
        </p>
      )}
      <div className={styles.waiting}>
        <Button
          feedback={view.busy ? "pending" : undefined}
          onClick={retry}
          pendingLabel={copy.reading}
          size={32}
        >
          {copy.retry}
        </Button>
      </div>
    </>
  );
}

function NeedsHub({ onPair }: { onPair: () => void }) {
  const copy = useCopy();
  return (
    <ul aria-label={copy.onboardingInline.title} className={styles.rows}>
      <li className={styles.permissionRow}>
        <span className={styles.rowText}>
          <strong>{copy.onboardingInline.livesInHub}</strong>
        </span>
        <span className={styles.rowActions}>
          <Missing>{copy.onboarding.needsHub}</Missing>
          <Button onClick={onPair} size={28} variant="outline">
            {copy.onboarding.pairHub}
          </Button>
        </span>
      </li>
    </ul>
  );
}

/** What the hub says of one function, and at its right where it is done, when the hub places it. */
function FunctionRow({ fn }: { fn: AiFunction }) {
  const { aiPrivacy, onboardingInline: copy } = useCopy();
  const place = placeOf(fn);
  return (
    <li className={styles.aiRow}>
      <div className={styles.permissionRow}>
        <span className={styles.rowText}>
          <strong>{functionName(fn.id)}</strong>
          <span>{aiPrivacy.text(fn.privacy_copies, fn.privacy)}</span>
        </span>
        {place === "hub" && <span className={styles.granted}>{copy.inHub}</span>}
        {place === "outside" && <span className={styles.outside}>{copy.outside}</span>}
        {place === "unconfigured" && <Missing>{copy.unconfigured}</Missing>}
      </div>
    </li>
  );
}

function HubAI({
  agents,
  settings,
  view,
}: Pick<Props, "agents" | "view"> & { settings: AiSettings }) {
  const copy = useCopy().onboardingInline;
  const cards = useCards();
  const voice = voiceOf(settings, agents);
  return (
    <Step
      lead={missingOf(settings, agents).length === 0 ? copy.configured : copy.incomplete}
      title={copy.title}
    >
      <ul aria-label={copy.title} className={styles.rows}>
        {functionsOf(settings).map((fn) => (
          <FunctionRow fn={fn} key={fn.id} />
        ))}
        {voice !== undefined && (
          <VoiceRow cards={cards} settings={settings} view={view} voice={voice} />
        )}
      </ul>
      <AIProviders cards={cards} settings={settings} view={view} />
    </Step>
  );
}
