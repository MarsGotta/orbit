import { useState } from "react";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import { can, jobsFor, type Skill } from "./hub-ai";

/**
 * What the person ticks and with which model. Nothing starts ticked, and a
 * model is only chosen for them when it is the only one that does what is
 * ticked.
 */
export function useChoice(settings: AiSettings, provider: AiProvider) {
  const jobs = jobsFor(settings, provider);
  const [ticked, setTicked] = useState<string[]>([]);
  const [chosen, setChosen] = useState<Partial<Record<Skill, string>>>({});
  const [voice, setVoice] = useState("");
  const picked = jobs.filter((job) => ticked.includes(job.id));
  /** The models that do everything ticked of a skill, or any of it while nothing is. */
  const modelsFor = (skill: Skill) => {
    const wanted = picked.filter((job) => job.skill === skill);
    const offered = jobs.filter((job) => job.skill === skill);
    return provider.models.filter((model) =>
      wanted.length > 0
        ? wanted.every((job) => can(model, job.capability))
        : offered.some((job) => can(model, job.capability)),
    );
  };
  const modelFor = (skill: Skill) => {
    const models = modelsFor(skill);
    return models.length === 1 ? models[0]?.id : models.find((m) => m.id === chosen[skill])?.id;
  };
  const ready =
    picked.length > 0 &&
    picked.every((job) => modelFor(job.skill) !== undefined && (!job.voice || voice.trim() !== ""));
  return {
    jobs,
    picked,
    modelsFor,
    modelFor,
    ready,
    voice,
    setVoice,
    choose: (skill: Skill, model: string) => setChosen({ ...chosen, [skill]: model }),
    toggle: (id: string) =>
      setTicked(ticked.includes(id) ? ticked.filter((each) => each !== id) : [...ticked, id]),
  };
}
export type Choice = ReturnType<typeof useChoice>;
