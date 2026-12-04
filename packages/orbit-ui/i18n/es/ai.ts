import { formatQuantity } from "../locale";
export const aiCopy = {
  title: "IA",
  lead: "Tus proveedores y el modelo que hace cada cosa. Las claves se guardan cifradas en el hub.",
  agentModel: "Modelo",
  runtimeModel: "El del runtime",
  codexModelHelp: "Los cambios se aplican a las conversaciones nuevas de Codex.",
  noToolsModels: "Añade un modelo con herramientas en Ajustes › IA.",
  readingModels: "Leyendo los modelos disponibles…",
  voices: "Voces de Orbit",
  defaultVoice: "Voz por defecto",
  noVoice: "Sin voz",
  addVoice: "Añadir voz",
  noSpeechProvider: "Añade un proveedor con un modelo de voz.",
  speechProvider: "Proveedor y modelo de voz",
  voiceName: "Nombre de la voz en el proveedor",
  voice: "Voz",
  agentVoice: "Voz de este agente",
  useDefaultVoice: "Usar la voz por defecto",
  previewVoice: "Oír la voz",
  voiceSample: "Hola. Así suena mi voz en Orbit.",
  functions: {
    meeting_transcription: "Transcripción de reuniones",
    listening: "Notas de voz y llamadas: escuchar",
    speech: "Voz de los asistentes: hablar",
    meeting_notes: "Resumen y nota de la reunión",
    vault: "Destilado y revisión de Notas",
    assistants: "Asistentes compatibles con OpenAI",
  } as const,
  capabilities: {
    text: "Texto",
    tools: "Herramientas",
    transcription: "Transcripción",
    word_timestamps: "Tiempos por palabra",
    speech: "Voz",
  } as const,
  unavailable: "No se pudo leer la configuración de IA. Comprueba la conexión con tu hub.",
  saved: "Guardado en el hub",
  providerName: "Nombre del proveedor",
  baseUrl: "URL base",
  key: "Clave (opcional)",
  requiredKey: "Clave de API",
  keyHelp:
    "Déjala vacía para conservar la clave guardada en la misma URL. Nunca vuelve desde el hub.",
  add: "Añadir un proveedor",
  save: "Comprobar y guardar",
  saving: "Comprobando en el hub…",
  local: "IA en local",
  cloud: "En la nube, con clave",
  operator: "Configuración del operador",
  api: "API compatible con OpenAI",
  model: "Modelo",
  modelsHelp:
    "Escribe cada modelo tal como lo lista la API y marca lo que hace. El hub comprueba que está en su catálogo, pero no lo prueba.",
  addModel: "Añadir otro modelo",
};

const aiRefusals: Record<string, string> = {
  ai_voice_missing: "La voz de Orbit ya no está disponible",
  ai_voice_invalid: "El identificador de la voz no es válido",
  ai_key_invalid: "El proveedor rechazó la clave",
  ai_key_missing: "Introduce la clave de API del proveedor",
  ai_anthropic_function_unsupported:
    "Anthropic está disponible para las notas de reunión y el destilado de la bóveda",
  ai_anthropic_models_managed: "Los modelos de Anthropic provienen de su catálogo",
  ai_provider_unreachable: "No se pudo conectar con el proveedor; comprueba su URL",
  ai_invalid_catalog: "El proveedor devolvió un catálogo de modelos no válido",
  ai_settings_invalid:
    "Revisa el nombre, la URL, los modelos y la clave del proveedor. La URL requiere HTTPS, salvo en loopback, y no admite credenciales, consulta ni fragmento",
  ai_settings_busy: "Ya hay una comprobación de IA en curso; espera a que termine",
  ai_provider_invalid:
    "Revisa el identificador del proveedor y su URL. OpenRouter y Anthropic usan URL fijas",
  ai_provider_missing: "El proveedor elegido no está configurado",
  ai_capability_missing: "El modelo no tiene la capacidad que necesita esta función",
  ai_function_invalid: "La función de IA no existe",
  ai_models_invalid: "Corrige sólo los modelos que devolvió el proveedor",
};

export function aiRefusalText(
  refusal: import("../../bridge/generated/AgentRefusal").AgentRefusal,
): string | undefined {
  const n = refusal.numbers;
  // With numbers, an API's named models missing from its catalogue; without them,
  // a capability correction of a detected provider (local or OpenRouter).
  if (refusal.code === "ai_models_invalid" && n.count !== undefined)
    return `Modelos que no están en el catálogo de esta API: ${formatQuantity(n.count)} de ${formatQuantity(n.named)}. El catálogo tiene ${formatQuantity(n.catalogue)}; escríbelos tal como los lista.`;
  switch (refusal.code) {
    case "ai_provider_timeout":
      return `El proveedor no terminó la comprobación en ${formatQuantity(n.timeout_ms)} ms.`;
    case "ai_provider_http_error":
      return `El proveedor devolvió HTTP ${String(n.provider_status)}; comprueba su saldo, cuota o disponibilidad.`;
    case "ai_catalog_size":
      return `El catálogo tiene ${formatQuantity(n.count)} modelos; debe tener entre 1 y ${formatQuantity(n.max_count)}.`;
    case "ai_providers_full":
      return `Hay ${formatQuantity(n.count)} proveedores; el máximo es ${formatQuantity(n.max_count)}.`;
    case "ai_voices_full":
      return `Hay ${formatQuantity(n.count)} voces de Orbit; el máximo es ${formatQuantity(n.max_count)}.`;
    case "ai_response_too_large":
    case "ai_registry_full":
      return `La configuración o respuesta ocupa ${formatQuantity(n.bytes)} bytes; el máximo es ${formatQuantity(n.max_bytes)}.`;
    default:
      return Object.hasOwn(aiRefusals, refusal.code)
        ? `${aiRefusals[refusal.code]}${n.provider_status === undefined ? "" : ` (HTTP ${String(n.provider_status)})`}.`
        : undefined;
  }
}
