import { useEffect, useRef, useState } from "react";
import type { DaemonPort } from "./port";
import type { AgentCall } from "./generated/AgentCall";
import type { AgentOutcome } from "./generated/AgentOutcome";
import { useCopy } from "../i18n/CopyProvider";

type Port = NonNullable<DaemonPort["agent"]>;
type Read<Value> = (outcome: AgentOutcome) => Value | undefined;

export function useAgentSetting<Value>(port: Port, load: AgentCall, read: Read<Value>) {
  const copy = useCopy();
  const [value, setValue] = useState<Value>();
  const [failure, setFailure] = useState<AgentOutcome | "transport">();
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const generation = useRef(0);

  useEffect(() => {
    const current = ++generation.current;
    void port(load)
      .then(({ outcome }) => {
        if (current !== generation.current) return;
        setSaving(false);
        const result = read(outcome);
        if (result === undefined) setFailure(outcome);
        else setValue(result);
      })
      .catch(() => {
        if (current !== generation.current) return;
        setSaving(false);
        setFailure("transport");
      });
    return () => {
      generation.current++;
    };
  }, [port, load, read, attempt]);

  const save = async (call: AgentCall) => {
    const current = generation.current;
    setSaving(true);
    setFailure(undefined);
    try {
      const { outcome } = await port(call);
      if (current !== generation.current) return false;
      const result = read(outcome);
      if (result === undefined) {
        setFailure(outcome);
        return false;
      }
      setValue(result);
      return true;
    } catch {
      if (current === generation.current) setFailure("transport");
      return false;
    } finally {
      if (current === generation.current) setSaving(false);
    }
  };

  return {
    value,
    error: settingError(copy, failure),
    saving,
    save,
    retry: () => {
      setFailure(undefined);
      setAttempt((previous) => previous + 1);
    },
  };
}

function settingError(
  copy: ReturnType<typeof useCopy>,
  failure: AgentOutcome | "transport" | undefined,
) {
  if (failure === undefined) return "";
  if (failure !== "transport") {
    if (failure.outcome === "failed") return copy.extras.agentFailureText(failure.refusal);
    if (failure.outcome === "refused") return copy.extras.agentRefusalText(failure.refusal);
  }
  return copy.settingsInline.contextUnavailable;
}

export function textBytes(text: string) {
  return new TextEncoder().encode(text).length;
}
