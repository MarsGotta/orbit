import { useCopy } from "../../i18n/CopyProvider";
import { useCallback, useEffect, useState } from "react";
import type { AiSettings } from "../../bridge/generated/AiSettings";
import type { AgentCall } from "../../bridge/generated/AgentCall";

import type { AgentPort } from "../agent/agent-port";

/** Asks the hub: the settings it answers with, or the words of why not. */
function useAsk() {
  const { extras } = useCopy();
  return async (agent: AgentPort, request: AgentCall): Promise<AiSettings | string> => {
    try {
      const { outcome } = await agent(request);
      if (outcome.outcome === "ai_settings") return outcome.settings;
      return outcome.outcome === "refused"
        ? (extras.aiRefusalText(outcome.refusal) ?? extras.agentRefusalText(outcome.refusal))
        : outcome.outcome === "failed"
          ? extras.agentFailureText(outcome.refusal)
          : extras.aiCopy.unavailable;
    } catch {
      return extras.aiCopy.unavailable;
    }
  };
}

const settingsIn = (answer: AiSettings | string) => (typeof answer === "string" ? null : answer);

export function useAISettings(agent?: AgentPort, load = true) {
  const copy = useCopy().extras.aiCopy;
  const ask = useAsk();
  const [settings, setSettings] = useState<AiSettings | null>(null);
  const [errorPlace, setErrorPlace] = useState("load");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  /**
   * One request, and whether the hub confirmed it. With `reread`, one it did
   * not is followed by a read: `settings` is what the hub kept and `error`
   * still says why. A read without an answer leaves no settings: what the hub
   * had before may not be what it has now.
   */
  const call = useCallback(
    async (request: AgentCall, reread = false) => {
      if (!agent) {
        setError(copy.unavailable);
        return false;
      }
      setErrorPlace(
        request.call === "ai_function_save"
          ? request.function
          : request.call === "ai_provider_save"
            ? "provider"
            : "load",
      );
      setBusy(true);
      setError("");
      setFeedback("");
      const answer = await ask(agent, request);
      const confirmed = typeof answer !== "string";
      if (confirmed) {
        setSettings(answer);
        if (request.call !== "ai_settings") setFeedback(copy.saved);
      } else {
        setError(answer);
        if (request.call === "ai_settings") setSettings(null);
        else if (reread) setSettings(settingsIn(await ask(agent, { call: "ai_settings" })));
      }
      setBusy(false);
      return confirmed;
    },
    [agent],
  );
  useEffect(() => {
    if (load) void call({ call: "ai_settings" });
  }, [call, load]);
  return { settings, error, errorPlace, busy, feedback, call };
}
