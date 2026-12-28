import { useId, useState, type FormEvent } from "react";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import { Button } from "orbit-ui/design/Button";
import { Field } from "orbit-ui/design/Field";
import { Select } from "orbit-ui/design/Select";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import { MAX_ORBIT_VOICE_NAME_CHARS } from "orbit-ui/shared/ai-settings/ai-limits";
import {
  can,
  functionName,
  privacyOf,
  saveVoice,
  SKILLS,
  type AIView,
  type Job,
  type Skill,
} from "./hub-ai";
import { CardActions, focusOnMount } from "./OnboardingAICard";
import styles from "./OnboardingView.module.css";
import { useChoice, type Choice } from "./use-choice";

interface Props {
  /** It was connected just now, from this step. */
  connected: boolean;
  onClose: () => void;
  onUsed: (text: string) => void;
  provider: AiProvider;
  settings: AiSettings;
  view: AIView;
}

/** «Usarlo para»: what a provider of the hub is given to do, one order each and in the list's order. */
export function UseCard({ connected, onClose, onUsed, provider, settings, view }: Props) {
  const copy = useCopy().onboardingInline;
  const choice = useChoice(settings, provider);
  const [voiceId] = useState(() => window.crypto.randomUUID());
  const give = (job: Job, model: string) =>
    job.voice
      ? saveVoice(view, voiceId, { provider_id: provider.id, model, voice: choice.voice.trim() })
      : view.call(
          {
            call: "ai_function_save",
            function: job.id,
            choice: { provider_id: provider.id, model },
          },
          true,
        );
  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!choice.ready || view.busy) return;
    for (const job of choice.picked)
      if (!(await give(job, choice.modelFor(job.skill) ?? ""))) return;
    onUsed(
      copy.used(
        provider.name,
        choice.picked.map((job) => functionName(job.id)),
      ),
    );
  };
  const skills = SKILLS.filter((skill) => choice.jobs.some((job) => job.skill === skill));
  if (skills.length === 0) return <NoModels name={provider.name} onClose={onClose} />;
  return (
    <form className={styles.cardBody} onSubmit={(event) => void save(event)}>
      {connected && (
        <p className={styles.granted} role="status">
          {copy.connected}
        </p>
      )}
      {skills.map((skill, index) => (
        <SkillFields
          busy={view.busy}
          choice={choice}
          first={index === 0}
          key={skill}
          provider={provider}
          skill={skill}
        />
      ))}
      <CardActions
        onClose={onClose}
        ready={choice.ready}
        submit={copy.use(provider.name)}
        view={view}
      />
    </form>
  );
}

/** A provider with nothing for this step: a model that only uses tools, say. */
function NoModels({ name, onClose }: { name: string; onClose: () => void }) {
  const copy = useCopy().onboardingInline;
  return (
    <div className={styles.cardBody}>
      <p className={styles.cardText}>{copy.noModels(name)}</p>
      <div className={styles.cardActions}>
        <Button onClick={onClose} ref={focusOnMount} size={32} variant="ghost">
          {copy.notNow}
        </Button>
      </div>
    </div>
  );
}

interface SkillProps {
  busy: boolean;
  choice: Choice;
  /** The card's first field: the focus goes to it. */
  first: boolean;
  provider: AiProvider;
  skill: Skill;
}

/** Writing, listening or speaking: its model, and what to use it for. */
function SkillFields({ busy, choice, first, provider, skill }: SkillProps) {
  const { extras, onboardingInline: copy } = useCopy();
  const titleId = useId();
  const models = choice.modelsFor(skill);
  return (
    <div className={styles.skill}>
      <Select
        className={styles.wide}
        disabled={busy}
        label={copy.modelFor[skill]}
        onChange={(model) => choice.choose(skill, model)}
        options={[
          ...(models.length === 1 ? [] : [{ value: "", label: copy.chooseModel }]),
          ...models.map(({ id }) => ({ value: id, label: id })),
        ]}
        ref={first ? focusOnMount : undefined}
        value={choice.modelFor(skill) ?? ""}
      />
      <div aria-labelledby={titleId} className={styles.jobs} role="group">
        <span className={styles.jobsTitle} id={titleId}>
          {copy.useFor}
        </span>
        {choice.jobs
          .filter((job) => job.skill === skill)
          .map((job) => (
            <JobCheck
              checked={choice.picked.includes(job)}
              disabled={busy}
              job={job}
              key={job.id}
              onToggle={() => choice.toggle(job.id)}
              possible={models.some((model) => can(model, job.capability))}
              provider={provider}
            />
          ))}
      </div>
      {choice.picked.some((job) => job.voice && job.skill === skill) && (
        <Field
          disabled={busy}
          label={extras.aiCopy.voiceName}
          maxLength={MAX_ORBIT_VOICE_NAME_CHARS}
          onChange={(event) => choice.setVoice(event.currentTarget.value)}
          size={40}
          value={choice.voice}
        />
      )}
    </div>
  );
}

interface JobProps {
  checked: boolean;
  disabled: boolean;
  job: Job;
  onToggle: () => void;
  /** Some model does it as well as what is already ticked. */
  possible: boolean;
  provider: AiProvider;
}

function JobCheck({ checked, disabled, job, onToggle, possible, provider }: JobProps) {
  const copy = useCopy().onboardingInline;
  const id = useId();
  return (
    <label className={styles.job}>
      <input
        aria-describedby={`${id}-where`}
        aria-labelledby={`${id}-name`}
        checked={checked}
        disabled={disabled || !possible}
        onChange={onToggle}
        type="checkbox"
      />
      <span className={styles.rowText}>
        <strong id={`${id}-name`}>{functionName(job.id)}</strong>
        <span id={`${id}-where`}>
          {possible ? privacyOf(provider, job.skill) : copy.needsOtherModel}
        </span>
      </span>
    </label>
  );
}
