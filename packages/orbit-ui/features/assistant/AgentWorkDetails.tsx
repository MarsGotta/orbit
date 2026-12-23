import { KiPlan } from "@kimen/react/ki-plan";
import { KiPlanStep } from "@kimen/react/ki-plan-step";
import { KiReasoning } from "@kimen/react/ki-reasoning";
import "@kimen/tokens/css/ki-badge";
import "@kimen/tokens/css/ki-icon";
import "@kimen/tokens/css/ki-plan";
import "@kimen/tokens/css/ki-plan-step";
import "@kimen/tokens/css/ki-progress";
import "@kimen/tokens/css/ki-reasoning";
import { KiToolCall } from "@kimen/react/ki-tool-call";
import type { WorkItem } from "../../bridge/generated/WorkItem";
import { useCopy } from "../../i18n/CopyProvider";
import { MacOffline, otherMac, type Macs } from "./WorkMacs";
import styles from "./AssistantView.module.css";

const isStep = (item: WorkItem) => item.kind === "tool" || item.kind === "subagent";
/** How the turn's wait for the user shows on its running step. */
export type StepWait = "approval" | "denied" | null;

const toolStatus = {
  started: "running",
  progress: "running",
  completed: "done",
  failed: "failed",
} as const satisfies Record<WorkItem["phase"], string>;

/** A step: its label and, when it used another Mac, that Mac's name. */
function ToolStep({ item, macs, wait }: { item: WorkItem; macs?: Macs; wait: StepWait }) {
  const es = useCopy();
  const copy = es.assistant.work;
  const label = es.agentActivity.label(item.label_copy, item.label);
  const mac = otherMac(macs, item.device);
  const phase = toolStatus[item.phase];
  const waiting = phase === "running" ? wait : null;
  const status = waiting === "approval" ? "approval" : waiting === "denied" ? "failed" : phase;
  const failure =
    item.phase === "failed" && item.cause != null ? es.extras.toolFailureText(item.cause) : null;
  return (
    <KiToolCall
      approvalLabel={es.assistant.stepWaits}
      doneLabel={copy.stepStatus.completed}
      errorLabel={copy.toolFailed}
      failedLabel={waiting === "denied" ? es.assistant.stepDenied : copy.toolFailed}
      name={mac === null ? label : `${label} · ${copy.onMac(mac.name)}`}
      runningLabel={copy.stepStatus.in_progress}
      status={status}
    >
      {failure !== null && <span slot="error">{failure}</span>}
    </KiToolCall>
  );
}

function Steps({ items, macs, wait }: { items: WorkItem[]; macs?: Macs; wait: StepWait }) {
  const copy = useCopy().assistant.work;
  const steps = items.filter(isStep);
  if (steps.length === 0) return null;
  return (
    <ol aria-label={copy.label} className={styles.steps} role="list">
      {steps.map((item) => {
        const mac = otherMac(macs, item.device);
        return (
          <li className={styles.step} key={item.id}>
            <ToolStep item={item} macs={macs} wait={wait} />
            {mac !== null && <MacOffline device={mac} macs={macs} />}
          </li>
        );
      })}
    </ol>
  );
}

const planStatus = {
  pending: "pending",
  in_progress: "running",
  completed: "done",
  cancelled: "skipped",
} as const satisfies Record<WorkItem["steps"][number]["status"], string>;

function Plan({ plan }: { plan: WorkItem }) {
  const catalogue = useCopy();
  const copy = catalogue.assistant.work;
  const heading = catalogue.agentActivity.label(plan.label_copy, plan.label);
  return (
    <KiPlan
      className={styles.plan}
      countLabel={copy.planCount}
      heading={heading}
      progressLabel={copy.planProgress}
      runningLabel={copy.planRunning}
      updatesLabel={copy.planUpdates}
    >
      {plan.steps.map((step, index) => (
        <KiPlanStep
          doneLabel={copy.stepStatus.completed}
          key={index}
          pendingLabel={copy.stepStatus.pending}
          runningLabel={copy.stepStatus.in_progress}
          skippedLabel={copy.stepStatus.cancelled}
          state={planStatus[step.status]}
          text={step.text}
        />
      ))}
    </KiPlan>
  );
}

function Reasoning({ items }: { items: WorkItem[] }) {
  const copy = useCopy().assistant.work;
  const said = items.filter((item) => item.kind === "reasoning" && item.label !== "");
  if (said.length === 0) return null;
  return (
    <KiReasoning className={styles.reasoning} doneLabel={copy.reasoning} status="done">
      {said.map((item) => (
        <p key={item.id}>{item.label}</p>
      ))}
    </KiReasoning>
  );
}

export function AgentWorkDetails({
  items,
  macs,
  wait,
}: {
  items: WorkItem[];
  macs?: Macs;
  wait: StepWait;
}) {
  const plan = [...items].reverse().find((item) => item.kind === "plan");
  return (
    <>
      <Steps items={items} macs={macs} wait={wait} />
      {plan && <Plan plan={plan} />}
      <Reasoning items={items} />
    </>
  );
}
