import { hubAI, hubAnswers, unfinishedAI } from "../data/hub-ai";
import type { Scenario, Step } from "../scenario";
import { firstRun, pairedToAssistants, toAssistants } from "./first-run";
import { pairedMac, voicelessMac } from "./first-run-macs";

const next: Step = { click: "role=button[name='Continuar']" };
const toAI: Step[] = [...pairedToAssistants, next, { wait: "text=Escribir el resumen y la nota" }];
/** Anthropic open, with a key written and sent. */
const connect: Step[] = [
  { click: "role=button[name='Anthropic']" },
  { fill: "role=textbox[name='Clave de API']", text: "invented-key-0000000000" },
  { click: "role=button[name='Conectar']" },
];

export const firstRunAIScenarios: Scenario[] = [
  firstRun({
    id: "primera-vez-ia",
    state: "5 · Tu IA, todo en el hub",
    description:
      "Qué hace la IA del hub, cada cosa con su frase y «✓ En tu hub», la voz elegida y los proveedores que se pueden usar en su lugar.",
    views: pairedMac,
    agent: hubAnswers(hubAI()),
    steps: toAI,
  }),
  firstRun({
    id: "primera-vez-ia-falta",
    state: "5 · Tu IA, falta algo",
    description:
      "Notas «● Sin configurar» y la voz «● Sin elegir» con «Elegir voz»; la entradilla dice que falta algo.",
    views: voicelessMac,
    agent: hubAnswers(unfinishedAI),
    steps: toAI,
  }),
  firstRun({
    id: "primera-vez-ia-voz",
    state: "5 · Tu IA, elegir la voz",
    description: "«Elegir voz» abre en su fila el modelo que habla y el nombre de la voz.",
    views: voicelessMac,
    agent: hubAnswers(hubAI({ voices: [], default_voice_id: undefined })),
    steps: [...toAI, { click: "role=button[name='Elegir voz']" }],
  }),
  firstRun({
    id: "primera-vez-ia-otra-api",
    state: "5 · Tu IA, otra API",
    description: "Los campos de una API: su nombre, su URL, su clave y los modelos que se usan.",
    views: pairedMac,
    agent: hubAnswers(hubAI()),
    steps: [
      ...toAI,
      { click: "role=button[name='Otra API']" },
      { scroll: "role=group[name='Otra API']", align: "end" },
    ],
  }),
  firstRun({
    id: "primera-vez-ia-conectando",
    state: "5 · Tu IA, conectando",
    description: "«Conectar» dice «Comprobando en el hub…» mientras el hub prueba la clave.",
    views: pairedMac,
    agent: (call) => (call.call === "ai_provider_save" ? "hang" : hubAnswers(hubAI())(call)),
    steps: [
      ...toAI,
      ...connect,
      { wait: "role=button[name='Comprobando en el hub…']" },
      { scroll: "role=group[name='Anthropic']", align: "end" },
    ],
  }),
  firstRun({
    id: "primera-vez-ia-rechazo",
    state: "5 · Tu IA, clave rechazada",
    description: "El proveedor no acepta la clave: lo dice en la tarjeta y la clave se borra.",
    views: pairedMac,
    agent: (call) =>
      call.call === "ai_provider_save"
        ? {
            outcome: {
              outcome: "refused",
              refusal: { code: "ai_key_invalid", status: 502, numbers: { provider_status: 401 } },
            },
          }
        : hubAnswers(hubAI())(call),
    steps: [
      ...toAI,
      ...connect,
      { wait: "role=alert" },
      { scroll: "role=group[name='Anthropic']", align: "end" },
    ],
  }),
  firstRun({
    id: "primera-vez-ia-usar",
    state: "5 · Tu IA, usarlo para",
    description:
      "Anthropic conectado: su único modelo ya elegido, dos funciones marcadas y lo que saldrá del hub bajo cada una.",
    views: pairedMac,
    agent: hubAnswers(hubAI()),
    steps: [
      ...toAI,
      ...connect,
      { click: "role=checkbox[name='Escribir el resumen y la nota']" },
      { click: "role=checkbox[name='Pasar lo importante a Notas']" },
      { scroll: "role=group[name='Anthropic']", align: "end" },
    ],
  }),
  firstRun({
    id: "primera-vez-ia-servidor",
    state: "5 · Tu IA, un servidor que hace de todo",
    description:
      "Un servidor que escribe, escucha y habla: un modelo por grupo, «Elige un modelo» donde hay varios y el nombre de la voz.",
    views: pairedMac,
    agent: hubAnswers(hubAI()),
    size: { width: 1440, height: 1500 },
    steps: [
      ...toAI,
      { click: "role=button[name='Cedro']" },
      { click: "role=checkbox[name='Escuchar tus notas de voz y llamadas']" },
      { click: "role=checkbox[name='Voz de los asistentes']" },
    ],
  }),
  firstRun({
    id: "primera-vez-ia-sin-hub",
    state: "5 · Tu IA, sin hub",
    description:
      "Sin emparejar, «La IA vive en tu hub» con «● Necesita tu hub» y «Emparejar el hub», que vuelve al paso 2.",
    steps: [...toAssistants, next, { wait: "text=La IA vive en tu hub" }],
  }),
  firstRun({
    id: "primera-vez-ia-sin-respuesta",
    state: "5 · Tu IA, sin respuesta",
    description: "El hub no contesta: por qué, y «Reintentar».",
    views: pairedMac,
    agent: (call) =>
      call.call === "ai_settings"
        ? { outcome: { outcome: "failed", refusal: { code: "hub_unreachable" } } }
        : null,
    steps: [...pairedToAssistants, next, { wait: "role=alert" }],
  }),
];
