export const transcription = {
  whisper: "Your hub's model",
  mai: "MAI-Transcribe-2 (OpenRouter)",
  privacy:
    "Audio from meetings, voice notes and calls is sent to Microsoft through OpenRouter. Zero data retention (ZDR) is requested.",
  compare: "Transcribe again with…",
} as const;

export const transcriptionRefusals: Record<string, string> = {
  transcription_key_missing: "Enter your OpenRouter key in Settings › Meetings.",
  transcription_key_invalid: "The OpenRouter key is invalid.",
  transcription_key_forbidden: "The OpenRouter key can’t access MAI.",
  transcription_quota_exhausted: "OpenRouter credit has run out.",
  transcription_rate_limited: "OpenRouter rate-limited requests. Try again.",
  transcription_connection_error: "Couldn’t connect to the transcription service.",
  transcription_timeout: "The transcription service took too long.",
};
