import { listOf } from "./notes";

type Material = "text" | "audio";

/** Step 5, “Your AI”, and its row on step 6, “Done”. */
export const onboardingInline = {
  title: "Your hub’s AI",
  // Without the hub's answer nothing is said of what it has.
  unread: "What your hub’s AI does, and where each part runs.",
  configured: "It’s already set up on your hub. You can continue without changing anything.",
  incomplete: "There’s still something to choose. Do it now, or later in Settings › AI.",
  livesInHub: "The AI lives on your hub",
  reading: "Reading your hub’s AI settings…",
  retry: "Try again",
  inHub: "✓ On your hub",
  outside: "Outside your hub",
  unconfigured: "Not set up",
  voiceChosen: "✓ Chosen",
  voiceUnchosen: "Not chosen",
  voiceWhy: "So they can answer you out loud.",
  voicePerAssistant: "You choose it for each assistant.",
  chooseVoice: "Choose a voice",
  useVoice: "Use this voice",
  voiceNeedsProvider: "Connect a provider with a voice model first.",
  otherProvider: "Prefer another provider?",
  otherProviderHelp: "Connect it and choose what to use it for.",
  ownServer: "Your own server",
  otherApi: "Another API",
  keyHelp: "Stored encrypted on your hub. It never comes back to this Mac.",
  connect: "Connect",
  connected: "✓ Connected",
  chooseModel: "Choose a model",
  modelFor: {
    write: "Model for writing",
    listen: "Model for listening",
    speak: "Model for speaking",
  },
  useFor: "What to use it for",
  leaves: (name: string, material: Material) =>
    `The ${material} will be sent from your hub to ${name}.`,
  // The Mac does not know which address is the hub's own machine: the hub decides it.
  mayLeave: (name: string, material: Material) =>
    `If ${name} isn’t on the same machine as your hub, the ${material} will leave your hub.`,
  needsOtherModel: "Needs a different model. Save what you’ve ticked first.",
  noModels: (name: string) => `None of ${name}’s models can do this.`,
  use: (name: string) => `Use ${name}`,
  notNow: "Not now",
  used: (name: string, functions: string[]) => `✓ ${name}: ${functions.join(", ")}.`,
  shared: "Saved on your hub and shared by all your Macs. Change it any time in Settings › AI.",
  summary: {
    title: "AI",
    ready: "Ready",
    inHub: "Everything on your hub",
    partlyOutside: "Ready. Some of it leaves your hub.",
    missing: (functions: string[]) => `Missing: ${listOf(functions)}. Choose in Settings › AI.`,
    unread: "Couldn’t read it. Check it in Settings › AI.",
  },
} as const;
