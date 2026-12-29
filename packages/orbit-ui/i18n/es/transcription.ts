export const transcription = {
  whisper: "El modelo de tu hub",
  mai: "MAI-Transcribe-2 (OpenRouter)",
  privacy:
    "El audio de reuniones, notas de voz y llamadas se envía a Microsoft a través de OpenRouter. Se solicita retención cero de datos (ZDR).",
  compare: "Volver a transcribir con…",
} as const;

export const transcriptionRefusals: Record<string, string> = {
  transcription_key_missing: "Introduce la clave de OpenRouter en Ajustes › Reuniones.",
  transcription_key_invalid: "La clave de OpenRouter no es válida.",
  transcription_key_forbidden: "La clave de OpenRouter no tiene acceso a MAI.",
  transcription_quota_exhausted: "Se ha agotado el saldo de OpenRouter.",
  transcription_rate_limited: "OpenRouter ha limitado las solicitudes; reinténtalo.",
  transcription_connection_error: "No se pudo conectar con el servicio de transcripción.",
  transcription_timeout: "El servicio de transcripción tardó demasiado.",
};
