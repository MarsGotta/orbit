import { KiToolCall } from "@kimen/react/ki-tool-call";
import "@kimen/tokens/css/ki-tool-call";
import { useLayoutEffect, useRef, useState, type ComponentRef, type ReactNode } from "react";
import type { AgentWork } from "../../bridge/generated/AgentWork";
import { getCopy } from "../../i18n";
import { useCopy } from "../../i18n/CopyProvider";
import "../../design/kimen-theme.css";

import { useNow } from "../../use-now";
import { AgentWorkDetails, type StepWait } from "./AgentWorkDetails";
import { MacOffline, offlineMacs, otherMac, type Macs } from "./WorkMacs";
import styles from "./AssistantView.module.css";

export type { StepWait } from "./AgentWorkDetails";

/** «40 s», «1 min 12 s», «2 min»: as the macOS notification writes it. */
export function durationText(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1_000));
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  const copy = getCopy().shellInline;
  if (minutes === 0) return copy.seconds(rest);
  return rest === 0 ? copy.minutes(minutes) : copy.minutesSeconds(minutes, rest);
}

/** «a», «a y b», «a, b y c». */
function listText(subjects: string[]): string {
  return getCopy().shellInline.list(subjects);
}

/** What the folded line needs: the turn in the topic, or an answer's summary from the hub. */
type Worked = Pick<
  AgentWork,
  "started_at_ms" | "ended_at_ms" | "tools" | "subjects" | "subject_codes" | "devices"
>;

/** «en Mac de prueba A», «en este Mac y Mac de prueba A»: nothing when every Mac was this one. */
function macsText(work: Worked, macs: Macs | undefined): string | null {
  const devices = work.devices ?? [];
  if (devices.every((device) => otherMac(macs, device) === null)) return null;
  const copy = getCopy().assistant.work;
  return copy.onMac(
    listText(
      devices.map((device) => (otherMac(macs, device) === null ? copy.thisMac : device.name)),
    ),
  );
}

/**
 * The folded line of an ended turn: what its tools used, how many, on which
 * Macs when not only this one, and how long («Usó Mail · 3 pasos · en
 * Mac de prueba A · 46 s»); without tools, only how long it worked.
 */
export function workSummary(work: Worked, macs?: Macs): string {
  const took =
    work.ended_at_ms == null ? null : durationText(work.ended_at_ms - work.started_at_ms);
  if (work.tools === 0) return took === null ? "" : getCopy().assistant.work.worked(took);
  const parts: string[] = [];
  if (work.subjects.length > 0)
    parts.push(
      getCopy().assistant.work.used(
        listText(
          work.subjects.map((subject) =>
            getCopy().agentActivity.subject(work.subject_codes?.[subject], subject),
          ),
        ),
      ),
    );
  parts.push(getCopy().assistant.work.steps(work.tools));
  const onMacs = macsText(work, macs);
  if (onMacs !== null) parts.push(onMacs);
  if (took !== null) parts.push(took);
  return parts.join(" · ");
}

/** The line above an answer: the agent's name and, after it, its work. */
export function AnswerHead({ children }: { children?: ReactNode }) {
  const es = useCopy();
  return (
    <div className={styles.answerHead}>
      <strong>{es.chat.roles.assistant}</strong>
      {children !== undefined && children !== null && (
        <>
          <span aria-hidden="true">·</span>
          {children}
        </>
      )}
    </div>
  );
}

/** The marks of a turn's Macs known to be disconnected; `null` when there are none. */
export function offlineMarks(devices: AgentWork["devices"], macs: Macs | undefined): ReactNode {
  const offline = offlineMacs(macs, devices ?? []);
  if (offline.length === 0) return null;
  return offline.map((device) => <MacOffline device={device} key={device.id} macs={macs} />);
}

function WorkDisclosure({ summary, children }: { summary: string; children: ReactNode }) {
  const host = useRef<ComponentRef<typeof KiToolCall>>(null);
  const [open, setOpen] = useState(false);
  useLayoutEffect(() => {
    const shadow = host.current?.shadowRoot;
    if (!shadow) return;
    // Kimen exposes the native details as a part. Its toggle stays in the
    // shadow root. Mount the turn details only while that disclosure is open.
    const toggle = (event: Event) => {
      if (
        event.target instanceof HTMLDetailsElement &&
        event.target.matches('[part="disclosure"]')
      ) {
        setOpen(event.target.open);
      }
    };
    shadow.addEventListener("toggle", toggle, true);
    return () => shadow.removeEventListener("toggle", toggle, true);
  }, []);
  return (
    <KiToolCall
      className={styles.workSummary}
      doneLabel=""
      name={summary}
      outputLabel=""
      ref={host}
      status="done"
    >
      <div slot="output">{open && children}</div>
    </KiToolCall>
  );
}

/**
 * What the agent did in a turn, on the line above its answer. While it works:
 * «Trabajando · 42 s», then each step with ✓ or the one running, its plan
 * and its reasoning, folded. Once it ends: one line, «Usó Mail · 3 pasos ·
 * 46 s», that unfolds every step.
 */
export function AgentWorkView({
  work,
  inFlight,
  wait = null,
  macs,
}: {
  work: AgentWork;
  inFlight: boolean;
  wait?: StepWait;
  /** The hub's Macs as the chat knows them: which steps name theirs. */
  macs?: Macs;
}) {
  const copy = useCopy().assistant.work;
  const now = useNow(inFlight ? 1_000 : null);
  const detail = <AgentWorkDetails items={work.items} macs={macs} wait={wait} />;
  if (inFlight) {
    return (
      <>
        <AnswerHead>
          <span role="status">{copy.working(durationText(now - work.started_at_ms))}</span>
        </AnswerHead>
        {detail}
      </>
    );
  }
  const summary = workSummary(work, macs);
  if (work.items.length === 0)
    return <AnswerHead>{summary === "" ? null : <span>{summary}</span>}</AnswerHead>;
  return (
    <>
      <AnswerHead>{offlineMarks(work.devices, macs)}</AnswerHead>
      <WorkDisclosure key={work.turn_id} summary={summary === "" ? copy.label : summary}>
        {detail}
      </WorkDisclosure>
    </>
  );
}
