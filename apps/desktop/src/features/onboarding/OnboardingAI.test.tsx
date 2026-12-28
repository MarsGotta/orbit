import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { chooseOption, selectOptions, selectValue } from "orbit-ui/design/Select.test-utils";
import { shadowScreen } from "orbit-ui/test-shadow-screen";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Agent } from "orbit-ui/bridge/generated/Agent";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AgentPort } from "orbit-ui/shared/agent/agent-port";
import type { AppView } from "orbit-ui/state/app-view";
import { OnboardingView } from "./OnboardingView";
import { aiHub, CEDRO, fn, HUB, inHub } from "./test-ai-hub";

// Step 5, «Tu IA», and its row on step 6, «Listo». The providers, the models
// and the voices are invented.

afterEach(cleanup);

const DEIMOS: Agent = { id: "deimos", name: "Deimos", service: "hermes", color: "c1" };

const OLMO: AiProvider = {
  id: "local-olmo",
  name: "Olmo",
  kind: "local",
  base_url: "http://olmo.example.test/v1",
  key_configured: false,
  models: [
    { id: "olmo-pluma", capabilities: ["text"] },
    { id: "olmo-oido", capabilities: ["transcription"] },
    { id: "olmo-actas", capabilities: ["transcription", "word_timestamps"] },
    { id: "olmo-voz", capabilities: ["speech"] },
  ],
};
const HAIKU = [{ id: "claude-invented-haiku", capabilities: ["text"] }];

const NOTE = "Escribir el resumen y la nota";
const VAULT = "Pasar lo importante a Notas";
const MEETINGS = "Transcribir tus reuniones";
const LISTEN = "Escuchar tus notas de voz y llamadas";
const VOICE = "Voz de los asistentes";

function snapshot(paired: boolean, agents: Agent[]): AppView {
  return {
    settings: {
      hub: { url: paired ? "https://hub.example" : null, paired, device_name: null },
      permissions: {},
      agents,
      default_agent_id: null,
    },
  } as unknown as AppView;
}

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const progress = () => screen.getByText(/^Paso \d de 6 · /).textContent;
const settle = () => act(async () => undefined);

/** Opens the first run and goes on to «Tu IA». */
async function open(port: AgentPort, { paired = true, agents = [DEIMOS] } = {}) {
  render(
    <OnboardingView
      agent={port}
      error={null}
      onComplete={vi.fn()}
      send={vi.fn(async () => undefined)}
      snapshot={snapshot(paired, agents)}
    />,
  );
  press("Empezar");
  press(paired ? "Continuar" : "Emparejar después");
  press("Continuar");
  press("Continuar");
  expect(progress()).toBe("Paso 5 de 6 · Tu IA");
  await settle();
}

const list = () => screen.getByRole("list", { name: "La IA de tu hub" });
const row = (name: string) =>
  within(list()).getByText(name, { selector: "strong" }).closest("li") as HTMLElement;
/** The name, the sentence and the state of each row. */
const rows = () =>
  within(list())
    .getAllByRole("listitem")
    .map((item) => item.textContent);
const pill = (name: string) => within(pills()).getByRole<HTMLButtonElement>("button", { name });
const pills = () => screen.getByRole("group", { name: "¿Prefieres otro proveedor?" });
const box = (name: string) => screen.getByRole<HTMLInputElement>("checkbox", { name });
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const model = (label: string) =>
  shadowScreen.findByRole<HTMLButtonElement>("combobox", { name: label });
const offered = async (label: string) =>
  (await selectOptions(await model(label))).map((option) => option.textContent);

describe("what the hub's AI does, and where", () => {
  it("one row per function, in the hub's order, with its sentence and its state; no assistants", async () => {
    await open(
      aiHub(
        inHub({
          functions: [
            fn("meeting_transcription", "hub"),
            fn("listening", "openrouter"),
            fn("meeting_notes", "hub", "network"),
            fn("vault", "unconfigured"),
            fn("assistants", "hub"),
          ],
        }),
      ).port,
    );
    expect(rows()).toEqual([
      `${MEETINGS}El audio se queda en tu hub.✓ En tu hub`,
      `${LISTEN}El audio sale a Cedro.Fuera de tu hub`,
      `${NOTE}El texto se queda en tu hub. El texto sale a Cedro, fuera de tu hub, por tu red o Internet.Fuera de tu hub`,
      `${VAULT}Tu hub no tiene ningún modelo para esto. Elige un proveedor.Sin configurar`,
      `${VOICE}roble · Cedro✓ Elegida`,
    ]);
    expect(
      screen.getByText("Falta algo por elegir. Hazlo ahora o más tarde en Ajustes › IA."),
    ).toBeTruthy();
  });

  it("says nothing at the right of what the hub does not place: another code, a mix, or an older hub", async () => {
    await open(
      aiHub(
        inHub({
          functions: [
            fn("meeting_transcription", "hermes"),
            fn("listening", "hub", "operator"),
            fn("meeting_notes"),
            { ...fn("vault"), privacy_copies: undefined },
          ],
          voices: undefined,
          default_voice_id: undefined,
        }),
      ).port,
    );
    expect(rows()).toEqual([
      `${MEETINGS}El audio se envía a Hermes en Cedro; su configuración determina si los datos se envían a otro proveedor.`,
      `${LISTEN}El audio se queda en tu hub. Se usa la configuración del operador; el servicio puede enviar datos fuera del hub.`,
      `${NOTE}privacy of meeting_notes`,
      `${VAULT}privacy of vault`,
    ]);
    expect(
      screen.getByText("Tu hub ya la trae configurada. Puedes seguir sin tocar nada."),
    ).toBeTruthy();
  });

  it("the voice is the one chosen, each assistant's own, or still to choose", async () => {
    const none = { voices: [], default_voice_id: undefined };
    await open(aiHub(inHub(none)).port, { agents: [{ ...DEIMOS, voice: true }] });
    expect(row(VOICE).textContent).toBe(`${VOICE}La eliges en cada asistente.✓ Elegida`);
    cleanup();
    // One the hub no longer keeps is none, and an assistant that does not say has none.
    await open(aiHub(inHub({ voices: [], default_voice_id: "roble" })).port);
    expect(row(VOICE).textContent).toBe(
      `${VOICE}Para que te contesten hablando.Sin elegirElegir voz`,
    );
    expect(screen.getByText(/^Falta algo por elegir\./)).toBeTruthy();
  });
});

describe("choosing the voice in its row", () => {
  const none = { voices: [], default_voice_id: undefined };

  it("saves it with the only model that speaks and makes it the default", async () => {
    const hub = aiHub(inHub(none));
    await open(hub.port);
    press("Elegir voz");
    expect(selectValue(await model("Proveedor y modelo de voz"))).not.toBe("");
    expect(button("Usar esta voz").disabled).toBe(true);
    type("Nombre de la voz en el proveedor", " roble ");
    press("Usar esta voz");
    await settle();
    const [save, choose] = hub.orders();
    expect(save).toEqual({
      call: "ai_voice_save",
      voice_id: expect.stringMatching(/^[a-z0-9-]{1,64}$/),
      voice: { provider_id: CEDRO.id, model: "cedro-voz", voice: "roble" },
    });
    expect(choose).toEqual({
      call: "ai_default_voice",
      voice_id: save?.call === "ai_voice_save" && save.voice_id,
    });
    expect(hub.orders()).toHaveLength(2);
    expect(row(VOICE).textContent).toBe(`${VOICE}roble · Cedro✓ Elegida`);
  });

  it("a second try after the default was refused saves the same voice, not another", async () => {
    let refusals = 1;
    const hub = aiHub(inHub(none), {
      fails: (call) =>
        call.call === "ai_default_voice" && refusals-- > 0 ? "ai_settings_busy" : undefined,
    });
    await open(hub.port);
    press("Elegir voz");
    type("Nombre de la voz en el proveedor", "roble");
    press("Usar esta voz");
    await settle();
    expect(within(row(VOICE)).getByRole("alert").textContent).toBe(
      "Ya hay una comprobación de IA en curso; espera a que termine.",
    );
    press("Usar esta voz");
    await settle();
    const saved = hub.orders().flatMap((call) => ("voice_id" in call ? [call.voice_id] : []));
    expect(saved).toHaveLength(4);
    expect(new Set(saved).size).toBe(1);
  });

  it("without a provider that speaks, goes to the providers and says one is needed first", async () => {
    const hub = aiHub(inHub({ ...none, providers: [HUB] }));
    await open(hub.port);
    press("Elegir voz");
    expect(document.activeElement).toBe(pill("Anthropic"));
    expect(screen.getByRole("status").textContent).toBe(
      "Conecta antes un proveedor con un modelo de voz.",
    );
    expect(hub.orders()).toEqual([]);
  });
});

describe("another provider: connecting it and using it, in one place", () => {
  it("offers first those the hub has, by their name, then the ones to add", async () => {
    await open(
      aiHub(
        inHub({
          providers: [
            HUB,
            OLMO,
            { ...OLMO, id: "openrouter", kind: "openrouter", name: "OpenRouter" },
          ],
        }),
      ).port,
    );
    expect(
      within(pills())
        .getAllByRole("button")
        .map((each) => each.textContent),
    ).toEqual(["Olmo", "OpenRouter", "Anthropic", "Un servidor tuyo", "Otra API"]);
  });

  it("Anthropic: its key, its model and the two functions, with the exact calls in order", async () => {
    const hub = aiHub(inHub(), { models: HAIKU });
    await open(hub.port);
    press("Anthropic");
    expect(pill("Anthropic").getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement).toBe(screen.getByLabelText("Clave de API"));
    expect(button("Conectar").disabled).toBe(true);
    type("Clave de API", "invented-anthropic-key");
    press("Conectar");
    await settle();
    // Connected, and nothing uses it yet: sending data out is the person's decision.
    expect(screen.getByText("✓ Conectado")).toBeTruthy();
    expect(screen.queryByDisplayValue("invented-anthropic-key")).toBeNull();
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
    expect(box(NOTE).checked).toBe(false);
    expect(box(VAULT).checked).toBe(false);
    expect(button("Usar Anthropic").disabled).toBe(true);
    expect(selectValue(await model("Modelo para escribir"))).toBe("claude-invented-haiku");
    expect(screen.getAllByText("El texto saldrá de tu hub hacia Anthropic.")).toHaveLength(2);
    fireEvent.click(box(NOTE));
    fireEvent.click(box(VAULT));
    press("Usar Anthropic");
    await settle();
    const choice = { provider_id: "anthropic", model: "claude-invented-haiku" };
    expect(hub.orders()).toEqual([
      {
        call: "ai_provider_save",
        provider_id: "anthropic",
        provider: {
          name: "Anthropic",
          kind: "anthropic",
          base_url: "https://api.anthropic.com/v1",
          api_key: "invented-anthropic-key",
        },
      },
      { call: "ai_function_save", function: "meeting_notes", choice },
      { call: "ai_function_save", function: "vault", choice },
    ]);
    expect(row(NOTE).textContent).toContain("Fuera de tu hub");
    expect(row(VAULT).textContent).toContain("Fuera de tu hub");
    expect(row(MEETINGS).textContent).toContain("✓ En tu hub");
    // The card is closed, it is announced, and the focus is back on its pill.
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe(`✓ Anthropic: ${NOTE}, ${VAULT}.`);
    expect(pill("Anthropic").getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(pill("Anthropic"));
  });

  it("a server that writes, listens and speaks: each function only with the models that can", async () => {
    const hub = aiHub(inHub({ providers: [HUB, OLMO] }));
    await open(hub.port);
    press("Olmo");
    expect(screen.queryByLabelText("Clave (opcional)")).toBeNull();
    expect(await offered("Modelo para escribir")).toEqual(["olmo-pluma"]);
    // Either could listen: none is chosen for the person.
    expect(await offered("Modelo para escuchar")).toEqual([
      "Elige un modelo",
      "olmo-oido",
      "olmo-actas",
    ]);
    expect(selectValue(await model("Modelo para escuchar"))).toBe("");
    expect(await offered("Modelo para hablar")).toEqual(["olmo-voz"]);
    expect(
      screen.getAllByText("Si Olmo no está en la máquina de tu hub, el audio saldrá de él."),
    ).toHaveLength(2);
    expect(
      screen.getAllByText("Si Olmo no está en la máquina de tu hub, el texto saldrá de él."),
    ).toHaveLength(3);
    fireEvent.click(box(LISTEN));
    expect(button("Usar Olmo").disabled).toBe(true);
    await chooseOption(await model("Modelo para escuchar"), "olmo-oido");
    expect(button("Usar Olmo").disabled).toBe(false);
    // Only one of them times each word, as the meetings need.
    fireEvent.click(box(MEETINGS));
    expect(await offered("Modelo para escuchar")).toEqual(["olmo-actas"]);
    fireEvent.click(box(VOICE));
    expect(button("Usar Olmo").disabled).toBe(true);
    type("Nombre de la voz en el proveedor", "encina");
    press("Usar Olmo");
    await settle();
    const choice = { provider_id: OLMO.id, model: "olmo-actas" };
    expect(hub.orders()).toEqual([
      { call: "ai_function_save", function: "meeting_transcription", choice },
      { call: "ai_function_save", function: "listening", choice },
      {
        call: "ai_voice_save",
        voice_id: expect.any(String),
        voice: { provider_id: OLMO.id, model: "olmo-voz", voice: "encina" },
      },
      { call: "ai_default_voice", voice_id: expect.any(String) },
    ]);
    expect(row(VOICE).textContent).toBe(`${VOICE}encina · Olmo✓ Elegida`);
  });

  it("two functions no single model does are not chosen together, and it says why", async () => {
    const models = [
      { id: "olmo-oido", capabilities: ["transcription"] },
      { id: "olmo-reloj", capabilities: ["word_timestamps"] },
    ];
    await open(aiHub(inHub({ providers: [HUB, { ...OLMO, models }] })).port);
    press("Olmo");
    fireEvent.click(box(LISTEN));
    expect(selectValue(await model("Modelo para escuchar"))).toBe("olmo-oido");
    expect(box(MEETINGS).disabled).toBe(true);
    expect(screen.getByText("Necesita otro modelo. Guarda antes lo que has marcado.")).toBeTruthy();
    fireEvent.click(box(LISTEN));
    expect(box(MEETINGS).disabled).toBe(false);
  });

  it("with several models and none chosen, or nothing ticked, saves nothing", async () => {
    const models = [HAIKU[0]!, { id: "claude-invented-mayor", capabilities: ["text"] }];
    const hub = aiHub(inHub({ providers: [HUB, { ...OLMO, models }] }));
    await open(hub.port);
    press("Olmo");
    fireEvent.click(box(NOTE));
    expect(selectValue(await model("Modelo para escribir"))).toBe("");
    expect(button("Usar Olmo").disabled).toBe(true);
    fireEvent.submit(button("Usar Olmo").closest("form") as HTMLFormElement);
    await chooseOption(await model("Modelo para escribir"), "claude-invented-mayor");
    fireEvent.click(box(NOTE));
    expect(button("Usar Olmo").disabled).toBe(true);
    fireEvent.submit(button("Usar Olmo").closest("form") as HTMLFormElement);
    await settle();
    expect(hub.orders()).toEqual([]);
  });

  it("the second function fails: it says so, goes no further, and the list shows the first", async () => {
    const hub = aiHub(inHub({ providers: [HUB, OLMO] }), {
      fails: (call) =>
        call.call === "ai_function_save" && call.function === "listening"
          ? "ai_capability_missing"
          : undefined,
    });
    await open(hub.port);
    press("Olmo");
    for (const name of [MEETINGS, LISTEN, NOTE]) fireEvent.click(box(name));
    press("Usar Olmo");
    await settle();
    expect(
      hub.orders().map((call) => (call.call === "ai_function_save" ? call.function : call.call)),
    ).toEqual(["meeting_transcription", "listening"]);
    expect(screen.getByRole("alert").textContent).toBe(
      "El modelo no tiene la capacidad que necesita esta función.",
    );
    expect(row(MEETINGS).textContent).toContain("Fuera de tu hub");
    expect(row(LISTEN).textContent).toContain("✓ En tu hub");
    expect(box(NOTE).checked).toBe(true);
    // The failure belongs to this card: another opens without it.
    press("Anthropic");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("an answer that never arrives: the list shows what the hub kept", async () => {
    const hub = aiHub(inHub({ providers: [HUB, OLMO] }), {
      fails: (call) => (call.call === "ai_function_save" ? "lost" : undefined),
    });
    await open(hub.port);
    press("Olmo");
    fireEvent.click(box(NOTE));
    press("Usar Olmo");
    await settle();
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(row(NOTE).textContent).toContain("Fuera de tu hub");
  });

  it("while it connects it says so; a refused key is said there and only the key goes", async () => {
    let answer: () => void = () => undefined;
    const waiting = new Promise<void>((resolve) => (answer = resolve));
    const hub = aiHub(inHub(), {
      fails: (call) => (call.call === "ai_provider_save" ? "ai_key_invalid" : undefined),
    });
    const port: AgentPort = async (call) => {
      if (call.call === "ai_provider_save") await waiting;
      return hub.port(call);
    };
    await open(port);
    press("Un servidor tuyo");
    expect(document.activeElement).toBe(screen.getByLabelText("Nombre del proveedor"));
    type("Nombre del proveedor", "Pinar");
    type("URL base", "https://pinar.example.test/v1");
    type("Clave (opcional)", "invented-bad-key");
    press("Conectar");
    expect(button("Comprobando en el hub…")).toBeTruthy();
    await act(async () => answer());
    expect(screen.getByRole("alert").textContent).toBe("El proveedor rechazó la clave.");
    expect(screen.getByLabelText<HTMLInputElement>("Nombre del proveedor").value).toBe("Pinar");
    expect(screen.getByLabelText<HTMLInputElement>("URL base").value).toBe(
      "https://pinar.example.test/v1",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Clave (opcional)").value).toBe("");
    expect(hub.orders()).toHaveLength(1);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(within(pills()).queryByRole("button", { name: "Pinar" })).toBeNull();
  });

  it("a refusal stays in its card: the next one opens without it, and says its own", async () => {
    const hub = aiHub(inHub(), {
      fails: (call) => (call.call === "ai_provider_save" ? "ai_key_invalid" : undefined),
    });
    await open(hub.port);
    for (const cloud of ["Anthropic", "OpenRouter"]) {
      press(cloud);
      expect(screen.queryByRole("alert")).toBeNull();
      type("Clave de API", "invented-bad-key");
      press("Conectar");
      await settle();
      expect(screen.getByRole("alert").textContent).toBe("El proveedor rechazó la clave.");
    }
  });

  it("OpenRouter does not connect without its key, which the hub requires", async () => {
    await open(aiHub(inHub()).port);
    press("OpenRouter");
    expect(button("Conectar").disabled).toBe(true);
    type("Clave de API", "invented-router-key");
    expect(button("Conectar").disabled).toBe(false);
  });

  it("a server just connected gets its own pill, stays open, and «Ahora no» leaves it on the hub", async () => {
    const hub = aiHub(inHub(), { models: [{ id: "pinar-pluma", capabilities: ["text"] }] });
    await open(hub.port);
    press("Un servidor tuyo");
    type("Nombre del proveedor", "Pinar");
    type("URL base", "https://pinar.example.test/v1");
    press("Conectar");
    await settle();
    expect(pill("Pinar").getAttribute("aria-expanded")).toBe("true");
    expect(pill("Un servidor tuyo").getAttribute("aria-expanded")).toBe("false");
    press("Ahora no");
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(document.activeElement).toBe(pill("Pinar"));
    expect(hub.orders()).toHaveLength(1);
  });

  it("a provider without a model for any of this says so", async () => {
    const models = [{ id: "olmo-manos", capabilities: ["tools"] }];
    await open(aiHub(inHub({ providers: [HUB, { ...OLMO, models }] })).port);
    press("Olmo");
    expect(screen.getByText("Ningún modelo de Olmo sirve para esto.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Usar Olmo" })).toBeNull();
    press("Ahora no");
    expect(document.activeElement).toBe(pill("Olmo"));
  });
});

describe("without the hub, or without its answer", () => {
  it("not paired: one row, no call, and «Emparejar el hub» goes back to step 2", async () => {
    const hub = aiHub(inHub());
    await open(hub.port, { paired: false, agents: [] });
    expect(rows()).toEqual(["La IA vive en tu hubNecesita tu hubEmparejar el hub"]);
    expect(screen.queryByText("¿Prefieres otro proveedor?")).toBeNull();
    expect(hub.calls).toEqual([]);
    press("Emparejar el hub");
    expect(progress()).toBe("Paso 2 de 6 · Tu hub");
  });

  it("waits while it reads, says when there is no answer, and «Reintentar» reads again", async () => {
    let silent = true;
    let first: () => void = () => undefined;
    const arrived = new Promise<void>((resolve) => (first = resolve));
    const hub = aiHub(inHub(), { fails: () => (silent ? "ai_settings_busy" : undefined) });
    await open(async (call) => {
      await arrived;
      return hub.port(call);
    });
    expect(screen.getByRole("status").textContent).toBe("Leyendo la IA de tu hub…");
    await act(async () => first());
    expect(screen.getByRole("alert").textContent).toBe(
      "Ya hay una comprobación de IA en curso; espera a que termine.",
    );
    expect(screen.queryByRole("list", { name: "La IA de tu hub" })).toBeNull();
    silent = false;
    press("Reintentar");
    await settle();
    expect(hub.reads()).toBe(2);
    expect(row(NOTE).textContent).toContain("✓ En tu hub");
    press("Continuar");
    expect(progress()).toBe("Paso 6 de 6 · Listo");
  });

  it("«Reintentar» keeps the focus while it reads, and when there is still no answer", async () => {
    let answer: () => void = () => undefined;
    let waiting = Promise.resolve();
    const hub = aiHub(inHub(), { fails: () => "hub_unreachable" });
    await open(async (call) => {
      await waiting;
      return hub.port(call);
    });
    waiting = new Promise<void>((resolve) => (answer = resolve));
    button("Reintentar").focus();
    press("Reintentar");
    expect(document.activeElement).toBe(button("Leyendo la IA de tu hub…"));
    expect(screen.queryByRole("alert")).toBeNull();
    await act(async () => answer());
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(document.activeElement).toBe(button("Reintentar"));
  });

  it("goes on without an answer", async () => {
    await open(aiHub(inHub(), { fails: () => "ai_settings_busy" }).port);
    press("Continuar");
    expect(progress()).toBe("Paso 6 de 6 · Listo");
    press("Atrás");
    expect(progress()).toBe("Paso 5 de 6 · Tu IA");
  });
});

describe("«Listo» says how the AI is left", () => {
  const ready = () => {
    press("Continuar");
    const item = within(screen.getByRole("list", { name: "Lo que has configurado" }))
      .getByText("IA")
      .closest("li") as HTMLElement;
    return [item.textContent, item.getAttribute("data-tone")];
  };
  const perAssistant = {
    agents: [{ ...DEIMOS, voice: true }],
    ai: { voices: [], default_voice_id: undefined },
  };

  it("everything on the hub, read once for both steps", async () => {
    const hub = aiHub(inHub(perAssistant.ai));
    await open(hub.port, perAssistant);
    expect(ready()).toEqual(["IATodo en tu hub", "ok"]);
    expect(hub.reads()).toBe(1);
  });

  it("ready, with part of it out, when the hub says so of a function", async () => {
    const functions = [fn("vault", "network"), fn("listening", "hermes")];
    await open(aiHub(inHub({ functions })).port);
    expect(ready()).toEqual(["IALista. Parte sale de tu hub.", "ok"]);
  });

  it.each([
    [
      "a function the hub does not place",
      { ...perAssistant.ai, functions: [fn("vault", "hermes")] },
    ],
    ["a voice chosen here", {}],
  ])("ready, and nothing of where, with %s", async (_, change) => {
    await open(aiHub(inHub(change)).port, perAssistant);
    expect(ready()).toEqual(["IALista", "ok"]);
  });

  it("what is missing, by its name", async () => {
    await open(
      aiHub(
        inHub({
          functions: [fn("meeting_notes", "unconfigured"), fn("assistants", "unconfigured")],
          voices: [],
          default_voice_id: undefined,
        }),
      ).port,
    );
    expect(ready()).toEqual([`IAFalta: ${NOTE} y ${VOICE}. Elígelo en Ajustes › IA.`, "warn"]);
  });

  it("that it needs the hub, that it could not be read, or that it is still reading", async () => {
    await open(aiHub(inHub()).port, { paired: false, agents: [] });
    expect(ready()).toEqual(["IANecesita tu hub", "warn"]);
    cleanup();
    await open(aiHub(inHub(), { fails: () => "ai_settings_busy" }).port);
    expect(ready()).toEqual(["IANo se pudo leer. Mírala en Ajustes › IA.", "warn"]);
    cleanup();
    await open(() => new Promise(() => undefined));
    expect(ready()).toEqual(["IALeyendo la IA de tu hub…", "wait"]);
  });
});
