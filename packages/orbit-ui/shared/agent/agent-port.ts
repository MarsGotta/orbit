import type { AgentAnswer } from "../../bridge/generated/AgentAnswer";
import type { AgentCall } from "../../bridge/generated/AgentCall";

export type AgentPort = (call: AgentCall) => Promise<AgentAnswer>;
