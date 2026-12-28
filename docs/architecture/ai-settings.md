# Hub AI settings

Ajustes › IA owns paired-device overrides; `orbit.toml` remains the operator
configuration. The first run shows and changes the same settings, on its step
«Tu IA»; it adds nothing by itself and never rewrites the operator's file.

Providers and independent function choices live in one authenticated,
encrypted `ai_settings` row, using the Store's encryption and capacity check.
Keys are write-only; responses expose `key_configured`. Blank keys preserve an
existing credential only at the same URL; changing the destination never forwards
the old key. The Mac redacts credentials from Debug and from echoed
app answers, including failures. Subscriptions remain assistant-only and are
shown from their existing account status, with a link to Asistentes.

## Consumers and operator defaults

| Function | Existing configuration and consumer | Override |
|---|---|---|
| Meeting transcription | `config.Settings.meeting_transcription`, `meeting_transcription.MeetingTranscriber`; draft `transcription.TranscriptionWorker` and final `meeting_final_pass.FinalPassWorker` | `transcription_preferences.Transcriber` resolves provider/model, retains dictionary hints and pins the choice for durable jobs. Whisper uses the configured endpoint/model; MAI retains its native OpenRouter adapter. |
| Listening: voice notes and calls | `assistant/speech.SpeechBackend`; `assistant/hermes_speech.HermesSpeech` or `assistant/openai_speech.OpenAISpeech`, selected by the default assistant | `Transcriber.interactive` resolves `listening` separately; untouched listening delegates to the default agent's own dictation (Hermes, `openai`), and a default agent without one (Claude Code, Codex) uses configured Whisper, as explicit hub listening does. |
| Assistant speech | Hermes profile or `assistant/openai_settings.SpeechSettings` (`base_url`, `model`, `voice`, optional key file), via `OpenAISpeech` | `ai/consumers.FunctionSpeech` wraps each configured agent and resolves speech per clip. Original voice names are preserved when available; otherwise the compatible endpoint receives `alloy`, also used by the probe. Agents without their own voice retain the default-agent fallback. |
| Meeting summary and note | `config.Settings.processing`, `processing.ProcessingClient`, `notes/worker.NotesWorker` | `ai/consumers.FunctionProcessing` resolves `meeting_notes` once per note, including all map/reduce parts, preserving the operator's reasoning, context and request budgets. An app provider also works without an operator processing entry. |
| Vault distillation | `config.Settings.processing`, used by `distillation/service.Distillations` | `ai/consumers.FunctionProcessing` resolves `vault` when preparing a proposal. A selected provider and model override the operator's processing model and can supply one when `[processing]` is absent. Vault settings report the effective model as `maintenance_model`. |
| API assistants | `[[agents]]` supplies the initial provider and model. | Each assistant's settings select a provider and model with the Tools capability from the Orbit catalogue. The change applies on the next turn. |
| Claude Code and Codex | The vendor runtime supplies the default. | Claude Code accepts the documented aliases through the Python SDK's model option. Codex lists its models through app-server and uses the selected model when it opens a new thread. |
| Voice separation | `config.Settings.diarization`, `meeting_diarization`, final-pass separator | Remains pyannote, displayed read-only. |

## Discovery, bounds and privacy

The hub reads `/v1/models` and probes each local model for text, a forced
synthetic tool call, transcription of silence and speech of invented text.
Word timestamps are detected separately; silence without timestamps requires
a manual capability correction before selecting meeting transcription.
Probe requests never contain user material. Corrections change capabilities
of discovered model IDs and cannot silently invalidate functions using them.

The whole validation has a 20-second deadline, including catalog download and
all probes, and refuses a concurrent settings write rather than building an
unbounded wait queue. Local discovery admits 32 models; cloud catalogs admit
2048 and use capability metadata. OpenRouter validates the credential with
the existing MAI silence probe because its catalog itself is public. An
`api` provider (any OpenAI-compatible API) reads its catalog with its key, up
to 2048 models, and probes none: a paid API is never sent test requests. Its
`models` are the ones the person names with their capabilities, refused with
`ai_models_missing` when absent or empty (before the catalog is read) and with
`ai_models_invalid` when one is not in the catalog.

Anthropic has its own fixed destination and requires a Claude API key. The
hub reads its versioned, paginated model catalogue without a paid test
completion. Models with `structured_outputs.supported: true` offer text for
meeting notes and vault distillation. Discovery omits explicitly retired models.
Anthropic's server-tool metadata does not establish support for Orbit's
streaming assistant tool calls.

Meeting notes, including their map and reduce calls, and vault distillation
use Anthropic's OpenAI-compatible `/v1/chat/completions` endpoint with a
bearer key and strict JSON Schema. The processing client copies the outbound
schema for Anthropic. Required keys, closed objects, basic types, the quote
ID pattern and non-empty arrays remain structural. Non-empty strings use a
single-character pattern where the field has no pattern of its own. Array
and string maxima and the minimum quote timestamp go in field descriptions.
See [Anthropic's schema limitations](https://platform.claude.com/docs/en/build-with-claude/structured-outputs#json-schema-limitations).

In both meeting-note schemas, string and array maxima become descriptions.
Distillation's `JsonValue` keeps scalar property values as native JSON types.
Arrays and objects use JSON text in a closed `{"json": "..."}` wrapper that the
processing client decodes before vault validation. The hub continues to
validate the completed note and proposal with its own models.

The distillation patch array has to describe both existing and new notes, with
property names that can vary by vault. The prompt requires a frontmatter `type`
patch for each new path. When the transcript changes a writable property declared
by the vault or present in an existing note, the prompt calls for a cited property
patch. The hub checks note conformance and leaves conflicting values for human review.

Anthropic requests omit reasoning extensions for local templates. The
privacy line names Anthropic as the destination.

Catalog/probe responses are limited to 2 MiB. The complete stored registry is
limited to 512 KiB, leaving room for operator descriptions in the Mac's
existing response envelope, and there are at most 64 configured providers.
These bounds protect settings work and memory; they do not limit inference
count, meeting duration or audio. Provider labels, URLs and keys have shared
UI/hub guards in `contracts/constants.json`.

URLs require HTTPS except loopback HTTP and cannot contain userinfo, queries
or fragments. Discovery, processing and audio requests disable redirects and
environment proxy inheritance. Only loopback endpoints count as on-hub; a LAN endpoint
is explicitly off-hub. Rows identify audio versus text and the destination.
Hermes runs the model chosen by its profile. External agents choose their
model in their own installation and use the agents-v1 mailbox to claim and
answer turns. This keeps inference with the agent's identity and runtime.
Orbit still provides its own voice, tools and conversation settings.

## The first run

Step 5, «Tu IA», reads `ai_settings` once; step 6, «Listo», sums up the same
answer. Its list has a row per function, without the assistants, and the
assistants' voice. What a row says at its right comes from the codes in
`privacy_copies`: `hub` alone is «✓ En tu hub», `network` or `openrouter`
«Fuera de tu hub», `unconfigured` «● Sin configurar». A row with another code,
a mix or none (an older hub) keeps only the hub's sentence.

A provider is connected and given work in the same card. Nothing starts
ticked, and only the functions one of its models can do are offered. Each one
ticked is one `ai_function_save`, in the list's order; the voice is an
`ai_voice_save` and then an `ai_default_voice`. The first failure stops the
rest. A choice the hub did not confirm is followed by a read, so the list
shows what the hub kept.

Before saving, the Mac says that Anthropic and OpenRouter receive the data.
Whether any other address is on the hub's machine is the hub's rule: the Mac
only says the data leaves if it is not. «Listo» says part of it leaves only
when the hub says so of a function. A chosen voice has no privacy code, so with
one, as with a code the Mac does not place, it says «Lista» and not where.

## Assistant model defaults

An API assistant can return to the operator's entry in `orbit.toml`.
An existing global Assistants choice remains effective for OpenAI-compatible
agents until each gets a personal selection or explicitly returns to its
operator default. The older function route still reads and writes that
global choice for older Macs. The hub validates each new selection against
the Tools-capable catalogue and refuses provider edits that would invalidate
one. The choice stores provider and model identifiers; the provider's
credential stays in the hub's encrypted registry.

Claude Code and Codex offer **Runtime default**, which leaves the model
option unset. Claude Code uses `ClaudeAgentOptions.model` at each turn.
The pinned Python SDK has no documented catalogue of model entries, so
Orbit offers the documented `sonnet`, `opus` and `haiku` aliases. The runtime
resolves them subject to its account and managed settings. For Codex, Orbit
reads visible models using `model/list` under that agent's own app-server
configuration and uses the selected model in `thread/start`. Existing
Codex threads keep their model through resume.

## Compatibility and verification

The hub creates the new table at schema version 10. On load it migrates the
older encrypted OpenRouter key and meeting/listening selection once. The old
transcription route remains available; an old save updates the compatible
function choices. New function selections do not rewrite `orbit.toml` or
assistant profiles. Durable custom transcription selections pin provider ID
and model; meeting views expose the readable model name. Upgrade hub before
Mac, as for other new settings routes.

Tests use local HTTP servers, synthetic credentials, silence, invented text
and an isolated MCP fixture. They cover discovery, two catalogs, corrections,
refusals, deadline, migration, each consumer, a next-turn provider switch,
unchanged defaults, credential redaction across the app/daemon/HTTP bridge,
privacy notices and onboarding. Native playback, permissions, Keychain,
provider-specific voice availability, real accounts and real model quality
still require consented acceptance on a Mac and an isolated hub.
