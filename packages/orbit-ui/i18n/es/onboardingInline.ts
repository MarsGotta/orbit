import { listOf } from "./notes";

type Material = "text" | "audio";
const materials: Record<Material, string> = { text: "texto", audio: "audio" };

/** Step 5, «Tu IA», and its row on step 6, «Listo». */
export const onboardingInline = {
  title: "La IA de tu hub",
  // Without the hub's answer nothing is said of what it has.
  unread: "Qué hace la IA de tu hub y dónde se procesa cada cosa.",
  configured: "Tu hub ya la trae configurada. Puedes seguir sin tocar nada.",
  incomplete: "Falta algo por elegir. Hazlo ahora o más tarde en Ajustes › IA.",
  livesInHub: "La IA vive en tu hub",
  reading: "Leyendo la IA de tu hub…",
  retry: "Reintentar",
  inHub: "✓ En tu hub",
  outside: "Fuera de tu hub",
  unconfigured: "Sin configurar",
  voiceChosen: "✓ Elegida",
  voiceUnchosen: "Sin elegir",
  voiceWhy: "Para que te contesten hablando.",
  voicePerAssistant: "La eliges en cada asistente.",
  chooseVoice: "Elegir voz",
  useVoice: "Usar esta voz",
  voiceNeedsProvider: "Conecta antes un proveedor con un modelo de voz.",
  otherProvider: "¿Prefieres otro proveedor?",
  otherProviderHelp: "Conéctalo y elige para qué usarlo.",
  ownServer: "Un servidor tuyo",
  otherApi: "Otra API",
  keyHelp: "Se guarda cifrada en tu hub. No vuelve a este Mac.",
  connect: "Conectar",
  connected: "✓ Conectado",
  chooseModel: "Elige un modelo",
  modelFor: {
    write: "Modelo para escribir",
    listen: "Modelo para escuchar",
    speak: "Modelo para hablar",
  },
  useFor: "Usarlo para",
  leaves: (name: string, material: Material) =>
    `El ${materials[material]} saldrá de tu hub hacia ${name}.`,
  // The Mac does not know which address is the hub's own machine: the hub decides it.
  mayLeave: (name: string, material: Material) =>
    `Si ${name} no está en la máquina de tu hub, el ${materials[material]} saldrá de él.`,
  needsOtherModel: "Necesita otro modelo. Guarda antes lo que has marcado.",
  noModels: (name: string) => `Ningún modelo de ${name} sirve para esto.`,
  use: (name: string) => `Usar ${name}`,
  notNow: "Ahora no",
  used: (name: string, functions: string[]) => `✓ ${name}: ${functions.join(", ")}.`,
  shared:
    "Se guarda en tu hub y vale para todos tus Mac. Lo cambias cuando quieras en Ajustes › IA.",
  summary: {
    title: "IA",
    ready: "Lista",
    inHub: "Todo en tu hub",
    partlyOutside: "Lista. Parte sale de tu hub.",
    missing: (functions: string[]) => `Falta: ${listOf(functions)}. Elígelo en Ajustes › IA.`,
    unread: "No se pudo leer. Mírala en Ajustes › IA.",
  },
} as const;
