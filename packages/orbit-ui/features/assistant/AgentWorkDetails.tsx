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

function ToolStep({ item, wait }: { item: WorkItem; wait: StepWait }) {
  const es = useCopy();
  const copy = es.assistant.work;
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
      name={es.agentActivity.label(item.label_copy, item.label)}
      runningLabel={copy.stepStatus.in_progress}
      status={status}
    >
      {failure !== null && <span slot="error">{failure}</span>}
    </KiToolCall>
  );
}

function Steps({ items, wait }: { items: WorkItem[]; wait: StepWait }) {
  const copy = useCopy().assistant.work;
  const steps = items.filter(isStep);
  if (steps.length === 0) return null;
  return (
    <ol aria-label={copy.label} className={styles.steps} role="list">
      {steps.map((item) => (
        <li key={item.id}>
          <ToolStep item={item} wait={wait} />
        </li>
      ))}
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

export function AgentWorkDetails({ items, wait }: { items: WorkItem[]; wait: StepWait }) {
  const plan = [...items].reverse().find((item) => item.kind === "plan");
  return (
    <>
      <Steps items={items} wait={wait} />
      {plan && <Plan plan={plan} />}
      <Reasoning items={items} />
    </>
  );
}
