import { getCopy } from "../../i18n";
import { useCopy } from "../../i18n/CopyProvider";
import type { AppCommand } from "../../bridge/generated";
import type { Agent } from "../../bridge/generated/Agent";
import { ViewNotice } from "../../design/ViewNotice";

import type { AgentPort } from "../../shared/agent/agent-port";
import { healthOf } from "../../shared/agent/assistant-profile";
import { useSignIn, type SignInView } from "../../shared/agent/use-sign-in";
import styles from "./AssistantPages.module.css";
import { SignInWaiting } from "../../shared/agent/SignInWaiting";

/** Another assistant of the same service already signed in with this account. */
export function sharedAccount(agent: Agent, agents: readonly Agent[]): Agent | undefined {
  if (agent.account_email === undefined) return undefined;
  return agents.find(
    (other) =>
      other.id !== agent.id &&
      other.service === agent.service &&
      other.account_email === agent.account_email,
  );
}

function noticeTitle(
  place: "conversation" | "settings",
  reason: "expired" | "signed_out",
  vendor: string,
): string {
  if (place === "settings")
    return reason === "expired"
      ? getCopy().extras.assistantsCopy.expiredBanner(vendor)
      : getCopy().extras.assistantsCopy.signedOut(vendor);
  return reason === "expired"
    ? getCopy().extras.assistantsCopy.signInAgainTitle(vendor)
    : getCopy().extras.assistantsCopy.signInFirstTitle(vendor);
}

/** Signed in from here: as whom, and whether another assistant already uses that account. */
function SignedIn({ agent, agents }: { agent: Agent; agents: readonly Agent[] }) {
  const copy = useCopy().extras.assistantsCopy;
  const other = sharedAccount(agent, agents);
  return (
    <p className={styles.connected} role="status">
      <span className={styles.ok}>{copy.connected}</span>{" "}
      {copy.connectedAs(agent.account_email, agent.plan)}
      {other !== undefined && <span className={styles.block}>{copy.sameAccount(other.name)}</span>}
    </p>
  );
}

/** What the notice says before a sign-in, or how the last one ended. */
function noticeText(
  place: "conversation" | "settings",
  reason: "expired" | "signed_out",
  agent: Agent,
  view: SignInView,
): string {
  if (view.state === "idle" && view.ended !== undefined) return view.ended;
  if (place === "settings") return getCopy().extras.assistantsCopy.expiredBannerText(agent.name);
  return reason === "expired"
    ? getCopy().extras.assistantsCopy.signInAgainText(agent.name)
    : getCopy().extras.assistantsCopy.signInFirstText(agent.name);
}

/**
 * An assistant that needs its session (annex 36, 36a, 36b): the amber
 * notice with «Iniciar sesión en …», then «Esperando…» while the browser is
 * open, and how it ended when it did not sign in. Once signed in it says
 * so, and whether another assistant already uses that account.
 */
export function SignInNotice({
  agent,
  agents,
  port,
  send,
  nowMs,
  place = "conversation",
}: {
  /** In its settings' «Conexión» it says what happened; in the conversation, what to do. */
  place?: "conversation" | "settings";
  agent: Agent;
  agents: readonly Agent[];
  port?: AgentPort;
  send: (command: AppCommand) => unknown;
  nowMs: number;
}) {
  const copy = useCopy().extras.assistantsCopy;
  const health = healthOf(agent, nowMs);
  const vendor = health.kind === "sign_in" ? health.vendor : "";
  const signedIn = agent.account === "signed_in";
  const signIn = useSignIn({ port, send, vendor, name: agent.name, signedIn });
  const { view } = signIn;
  if (view.state === "done") return <SignedIn agent={agent} agents={agents} />;
  if (health.kind !== "sign_in") return null;
  const waiting = view.state === "starting" || view.state === "waiting";
  const retry = view.state === "idle" && view.failed === true;
  return (
    <ViewNotice
      actionLabel={retry ? copy.tryAgain : copy.signIn(vendor)}
      onAction={() => void signIn.start(agent.id)}
      title={waiting ? copy.waitingTitle : noticeTitle(place, health.reason, vendor)}
      waiting={waiting}
    >
      {waiting ? (
        <SignInWaiting
          onCancel={() => void signIn.cancel()}
          onCode={(code) => void signIn.submitCode(code)}
          vendor={vendor}
          view={view}
        />
      ) : (
        noticeText(place, health.reason, agent, view)
      )}
    </ViewNotice>
  );
}
