import type { AppView as AppSnapshot } from "orbit-ui/state/app-view";
import { useId, useState } from "react";
import type { AppCommand } from "orbit-ui/bridge/generated";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import type { AgentPort } from "orbit-ui/shared/agent/agent-port";
import { useAISettings } from "orbit-ui/shared/ai-settings/use-ai-settings";
import { PermissionsStep } from "./OnboardingAccessSteps";
import { castOf } from "./cast";
import { AIStep } from "./OnboardingAIStep";
import { AssistantsStep } from "./OnboardingAssistantsStep";
import { OnboardingFrame, StepAction } from "./OnboardingFrame";
import { PairStep, ReadyStep, WelcomeStep } from "./OnboardingSteps";

const completionKey = "orbit.onboarding.done.local";
const STEPS = 6;
const AI_STEP = 5;
/**
 * The pairing code's length in characters, as the hub's `PairRequest`
 * accepts it (`server/orbit_hub/protocol.py`; contracts/constants.json).
 * The hub refuses any other, so a code outside them is not sent and the
 * field says why. `orbit-hub pair-code` gives 32; the bounds do not limit
 * which characters a code has.
 */
const PAIR_CODE_MIN_CHARS = 16;
const PAIR_CODE_MAX_CHARS = 160;

/** Characters as the hub counts them (Unicode code points, not UTF-16 units). */
const codeLength = (code: string) => [...code].length;

export function onboardingWasCompleted(): boolean {
  try {
    return window.localStorage.getItem(completionKey) === "true";
  } catch {
    return false;
  }
}

function rememberCompletion(): void {
  try {
    window.localStorage.setItem(completionKey, "true");
  } catch {
    // The current view keeps completion in memory when webview storage is unavailable.
  }
}

/** Leaves the first run, from its last step or from «Configurarlo más tarde». */
function completer(send: Props["send"], onComplete: () => void) {
  return () => {
    rememberCompletion();
    void send({ command: "onboarding_done" });
    onComplete();
  };
}

interface Props {
  /** The assistants' call to the hub: signing in and the primary. */
  agent?: AgentPort;
  error: string | null;
  forcePair?: boolean;
  onComplete: () => void;
  send: (command: AppCommand) => Promise<unknown>;
  snapshot: AppSnapshot;
  startAtPair?: boolean;
}

/** The hub's name as the person reads it: «hub.example», without scheme or path. */
function hostOf(url: string): string {
  try {
    return new URL(url).host || url;
  } catch {
    return url.replace(/^[a-z]+:\/\//i, "").replace(/\/.*$/, "");
  }
}

type Pairing = "idle" | "pending" | "accepted" | "refused" | "outOfBounds";

/**
 * Pairing is the one step that can fail on the daemon's side. It waits for
 * the answer: the store's send says whether the order was accepted, and a
 * refusal's words come back as this first run's failure. Only an accepted
 * order with no failure says this Mac is paired. A code the hub would
 * refuse for its length is not sent: the field says how many characters it
 * has. Changing a field starts again.
 */
export type PairingState = ReturnType<typeof usePairing>;

function usePairing(props: Props, hubUrl: string, code: string) {
  const [pairing, setPairing] = useState<Pairing>("idle");
  const { hub } = props.snapshot.settings;
  const refused = pairing === "refused" || (pairing === "accepted" && props.error !== null);
  const alreadyPaired = hub.paired && props.forcePair !== true && pairing === "idle";
  const paired = (pairing === "accepted" && props.error === null) || alreadyPaired;
  return {
    pending: pairing === "pending",
    /** Pairing did not happen: the daemon's words when it refused, none for a code never sent. */
    failed: refused || pairing === "outOfBounds",
    refusal: refused ? props.error : null,
    /** A code not sent for its length: how many characters it has, and the hub's bounds. */
    codeOutOfBounds:
      pairing === "outOfBounds"
        ? { count: codeLength(code), min: PAIR_CODE_MIN_CHARS, max: PAIR_CODE_MAX_CHARS }
        : null,
    pairedWith: paired ? hostOf(alreadyPaired ? (hub.url ?? hubUrl) : hubUrl) : null,
    reset: () => setPairing("idle"),
    pair: (command: AppCommand) => {
      if (pairing === "pending") return;
      const length = codeLength(code);
      if (length < PAIR_CODE_MIN_CHARS || length > PAIR_CODE_MAX_CHARS) {
        return setPairing("outOfBounds");
      }
      setPairing("pending");
      void props.send(command).then(
        (accepted) => setPairing(accepted === false ? "refused" : "accepted"),
        () => setPairing("refused"),
      );
    },
  };
}

/** The pairing fields; changing one starts the pairing again. */
function usePairForm(props: Props, appName: string) {
  const { hub } = props.snapshot.settings;
  const [hubUrl, setHubUrl] = useState(hub.url ?? import.meta.env.VITE_ORBIT_HUB_URL ?? "");
  const [code, setCode] = useState("");
  const [deviceName, setDeviceName] = useState(hub.device_name ?? appName);
  const pairing = usePairing(props, hubUrl, code);
  const edited =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      set(value);
      pairing.reset();
    };
  return {
    pairing,
    fields: {
      code,
      deviceName,
      hubUrl,
      onCode: edited(setCode),
      onDeviceName: edited(setDeviceName),
      onHubUrl: edited(setHubUrl),
      onPair: () =>
        pairing.pair({ command: "pair", hub_url: hubUrl, code, device_name: deviceName }),
    },
  };
}

export function OnboardingView(props: Props) {
  const { onComplete, send, snapshot } = props;
  const es = useCopy();
  const [step, setStep] = useState(() => (props.startAtPair === true ? 2 : 1));
  const { pairing, fields } = usePairForm(props, es.appName);
  const formId = useId();
  const cast = castOf(snapshot);
  const { hub } = snapshot.settings;
  const paired = hub.paired || pairing.pairedWith !== null;
  // Read on reaching «Tu IA» with a hub, and again only on coming back to it from before.
  const ai = useAISettings(props.agent, paired && step >= AI_STEP);
  // There is no calendar step. Calendarios is one of the macOS
  // permissions, and granting it is the whole decision.
  const complete = completer(send, onComplete);
  const body = [
    <WelcomeStep cast={cast} key="welcome" />,
    <PairStep {...fields} formId={formId} hubName={cast.hubName} key="pair" pairing={pairing} />,
    <PermissionsStep
      error={props.error}
      key="permissions"
      permissions={snapshot.settings.permissions}
      send={send}
    />,
    <AssistantsStep
      cast={cast}
      key="assistants"
      onPair={() => setStep(2)}
      paired={paired}
      port={props.agent}
      send={send}
    />,
    <AIStep agents={cast.agents} key="ai" onPair={() => setStep(2)} paired={paired} view={ai} />,
    <ReadyStep
      ai={ai}
      cast={cast}
      deviceName={hub.device_name ?? fields.deviceName}
      host={pairing.pairedWith ?? hostOf(hub.url ?? fields.hubUrl)}
      key="ready"
      paired={paired}
      permissions={snapshot.settings.permissions}
    />,
  ][step - 1];
  return (
    <OnboardingFrame
      action={
        <StepAction
          formId={formId}
          next={() => setStep(Math.min(step + 1, STEPS))}
          onComplete={complete}
          pairing={pairing}
          step={step}
          steps={STEPS}
        />
      }
      goTo={setStep}
      onSkipAll={complete}
      step={step}
      steps={STEPS}
    >
      {body}
    </OnboardingFrame>
  );
}
