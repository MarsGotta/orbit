import { describe, expect, it, vi } from "vitest";
import type { FeatureFrame } from "orbit-ui/bridge/generated";
import type { DaemonPort, Report } from "orbit-ui/bridge/port";
import type { AppView } from "orbit-ui/state/app-view";
import { createOrbitStore } from "orbit-ui/state/orbit-store";
import { stateFailures, watchFailures } from "orbit-ui/state/state-failures";
import { openPanelLink } from "../features/call-panel/panel-links";
import { es } from "orbit-ui/i18n/es";
import { reportingAgent, reportingReads } from "./report-failure";

// A cause taken off the screen still lands in the local report log,
// with a typed code and closed data, never text. «Ningún fallo silencioso».

const TOKEN = /^[a-z0-9_.-]{1,64}$/;

function fakePort(overrides: Partial<DaemonPort> = {}) {
  const report = vi.fn<DaemonPort["report"]>(() => Promise.resolve());
  const port: DaemonPort = {
    snapshot: () => Promise.reject(new Error("El daemon dijo algo privado")),
    subscribeFrames: () => Promise.resolve(() => undefined),
    send: () => Promise.resolve({} as never),
    report,
    ...overrides,
  };
  return { port, report };
}

function expectClosed(line: Report) {
  expect(line.code).toMatch(TOKEN);
  for (const value of Object.values(line.data)) {
    if (typeof value === "string") expect(value).toMatch(TOKEN);
  }
  expect(JSON.stringify(line)).not.toMatch(/privado|daemon dijo|ASR|HTTP 5|bytes/);
}

/** A composed view with only what each case sets; the rest is absent. */
function view(parts: Record<string, unknown>): AppView {
  return {
    calendar: { reading: { state: "available" }, writes: [] },
    settings: { update: { state: "idle" } },
    ...parts,
  } as unknown as AppView;
}

function only(reports: ReturnType<typeof stateFailures>) {
  expect(reports).toHaveLength(1);
  return reports[0]!;
}

describe("the connection that failed is reported", () => {
  it("without a refusal: connect_failed, from the interface, no text", async () => {
    const { port, report } = fakePort();
    await createOrbitStore(port).getState().connect();
    expect(report).toHaveBeenCalledTimes(1);
    const line = report.mock.calls[0]![0];
    expect(line).toMatchObject({ code: "connect_failed", class: "silent", source: "ui", data: {} });
    expectClosed(line);
  });

  it("with a refusal: the refusal's own code", async () => {
    const { port, report } = fakePort({
      snapshot: () => Promise.reject({ refusal: { code: "timeout", retry: "never" } }),
    });
    await createOrbitStore(port).getState().connect();
    expect(report.mock.calls.map(([line]) => [line.code, line.source])).toEqual([
      ["timeout", "app"],
    ]);
  });
});

describe("each failure the screen no longer explains is reported", () => {
  const reads = [
    {
      report: "notes_index_failed",
      notes: (code: string) => ({ index: { state: "failed", cause: code, detail: null } }),
    },
    {
      report: "note_read_problem",
      notes: (_code: string, detail: string) => ({
        open_read: { recording_id: "rec-1", revision: 3, state: "failed", detail },
      }),
    },
    {
      report: "note_read_problem",
      notes: (_code: string, detail: string) => ({
        open_read: { recording_id: "rec-1", revision: 3, state: "available", detail },
      }),
    },
    {
      report: "transcript_read_failed",
      notes: (_code: string, detail: string) => ({
        open: { recording_id: "rec-1", transcript: { error: detail } },
      }),
    },
    {
      report: "library_read_failed",
      notes: (_code: string, detail: string) => ({
        library: { read: "failed", read_detail: detail },
      }),
    },
    {
      report: "library_read_failed",
      notes: (_code: string, detail: string) => ({
        library: { read: "available", templates: { state: "failed", detail } },
      }),
    },
  ];

  it.each(reads)("uses the read cause before reporting $report", ({ report, notes }) => {
    const disconnected = JSON.stringify({
      code: "hub_unreachable",
      since_ms: null,
      retry: { kind: "check_outcome" },
    });
    const httpError = JSON.stringify({
      code: "upstream_failed",
      service: "hub",
      status: 503,
      retry: { kind: "check_outcome" },
    });
    const connection = { hub: "offline" };
    const failures = (code: string, detail: string) =>
      stateFailures(view({ connection, notes: notes(code, detail) }));
    expect(only(failures("daemon_call_timeout", "deadline has elapsed")).code).toBe(report);
    expect(only(failures("upstream_failed", httpError)).code).toBe(report);
    expect(failures("hub_unreachable", disconnected)).toEqual([]);
  });

  it("a note read that failed", () => {
    const failure = only(
      stateFailures(
        view({
          notes: {
            open_read: { recording_id: "rec-1", revision: 3, state: "failed", detail: "privado" },
          },
        }),
      ),
    );
    expect(failure).toMatchObject({ code: "note_read_problem", data: { stage: "failed" } });
  });

  it("a note read with parts missing", () => {
    const failure = only(
      stateFailures(
        view({
          notes: {
            open_read: {
              recording_id: "rec-1",
              revision: 3,
              state: "available",
              detail: "Transcripción: privado",
            },
          },
        }),
      ),
    );
    expect(failure).toMatchObject({ code: "note_read_problem", data: { stage: "incomplete" } });
  });

  it("never a meeting that no longer exists", () => {
    const gone = view({
      notes: {
        open: null,
        open_read: { recording_id: "rec-1", revision: 3, state: "gone", detail: null },
      },
    });
    expect(stateFailures(gone)).toEqual([]);
  });

  it("a transcript that could not be read", () => {
    const failure = only(
      stateFailures(
        view({
          notes: {
            open: { recording_id: "rec-1", transcript: { error: "El archivo ASR no supera" } },
          },
        }),
      ),
    );
    expect(failure.code).toBe("transcript_read_failed");
  });

  // A run of the real test on the Mac found that, before pairing, the hub out
  // of reach was logged as two failures. Without the hub, notes and templates
  // are unknown, not failed.
  it("nothing when the notes and the templates need the hub", () => {
    expect(
      stateFailures(
        view({
          notes: {
            index: { state: "needs_hub", more: false, detail: null },
            library: {
              read: "available",
              templates: { state: "needs_hub", detail: null },
              links: { state: "needs_hub", detail: null },
              items: [],
              assignments: [],
              refusals: [],
              restores: [],
            },
          },
        }),
      ),
    ).toEqual([]);
  });

  it("a notes index that failed", () => {
    const failure = only(
      stateFailures(view({ notes: { index: { state: "failed", detail: "privado" } } })),
    );
    expect(failure.code).toBe("notes_index_failed");
  });

  // ORBIT-APP-1: 207 reports of this code arrived with no cause at all.
  it("a notes index that failed carries its cause's code, never its text", () => {
    const failed = (cause: string) =>
      only(
        stateFailures(view({ notes: { index: { state: "failed", detail: "privado", cause } } })),
      );
    expect(failed("upstream_failed").data).toEqual({ cause: "upstream_failed" });
    expect(failed("daemon_call_timeout").data).toEqual({ cause: "daemon_call_timeout" });
    expect(failed("Algo privado del hub").data).toEqual({});
  });

  it("while Orbit closes, the reads it cuts off are not failures", () => {
    const failing = view({ notes: { index: { state: "failed", detail: "cerrado" } } });
    expect(stateFailures(failing, true)).toEqual([]);
    expect(stateFailures(failing)).toHaveLength(1);
  });

  it("an update that failed, with its cause kind as a token", () => {
    const failure = only(
      stateFailures(
        view({
          settings: {
            update: {
              state: "failed",
              refusal: { code: "update", cause: { kind: "http_status", url: "https://x" } },
            },
          },
        }),
      ),
    );
    expect(failure).toMatchObject({
      code: "update_failed",
      data: { stage: "check", cause: "http_status" },
    });
  });

  it("an installation that did not finish", () => {
    const failure = only(
      stateFailures(
        view({
          settings: {
            update: {
              state: "idle",
              last_installation: { failure: "install.sh terminó con estado 1" },
            },
          },
        }),
      ),
    );
    expect(failure).toMatchObject({ code: "update_failed", data: { stage: "install" } });
  });

  it("a template library that could not be read", () => {
    const failure = only(
      stateFailures(
        view({
          notes: {
            library: {
              read: "failed",
              read_detail: "privado",
              templates: { state: "failed" },
              refusals: [],
            },
          },
        }),
      ),
    );
    expect(failure.code).toBe("library_read_failed");
  });

  it("a change the hub refused, with the hub's code and no message", () => {
    const failure = only(
      stateFailures(
        view({
          notes: {
            library: {
              read: "available",
              templates: { state: "available" },
              refusals: [
                {
                  target_kind: "template",
                  target_id: "t-1",
                  action: "save",
                  status: 409,
                  code: "note_templates_full",
                },
              ],
            },
          },
        }),
      ),
    );
    expect(failure).toMatchObject({
      code: "library_refused",
      data: { code: "note_templates_full" },
    });
  });

  it("an agenda read that failed", () => {
    const failure = only(
      stateFailures(
        view({
          calendar: {
            reading: { state: "unavailable", detail: "agenda_request_failed:privado" },
            writes: [],
          },
        }),
      ),
    );
    expect(failure.code).toBe("agenda_read_failed");
  });

  it("a time zone the system could not give, with its cause as a token", () => {
    const failure = only(
      stateFailures(view({ system_timezone_error: "timezone_io_failed:privado" })),
    );
    expect(failure).toMatchObject({
      code: "timezone_failed",
      data: { cause: "timezone_io_failed" },
    });
  });

  it("a calendar write refused or of unknown outcome, with its code and stage", () => {
    const reports = stateFailures(
      view({
        calendar: {
          reading: { state: "available" },
          writes: [
            { request_id: "w-1", stage: "refused", code: "not_editable", notice: "privado" },
            { request_id: "w-2", stage: "outcome_unknown", notice: "privado" },
            { request_id: "w-3", stage: "saved" },
          ],
        },
      }),
    );
    expect(reports.map((report) => [report.code, report.data])).toEqual([
      ["calendar_write_failed", { code: "not_editable", stage: "refused" }],
      ["calendar_write_failed", { stage: "outcome_unknown" }],
    ]);
  });

  it("no data value is free text", () => {
    const reports = stateFailures(
      view({
        system_timezone_error: "El sistema dijo algo privado",
        notes: { open: { recording_id: "rec-1", review_detail: "privado" } },
      }),
    );
    for (const report of reports)
      expectClosed({ op: "0123abcd", class: "silent", source: "ui", ...report });
  });
});

describe("a failure is reported when it appears, once", () => {
  it("not again while it stays, again when it comes back", () => {
    const watch = watchFailures();
    const failing = view({ notes: { index: { state: "failed" } } });
    const fine = view({ notes: { index: { state: "available" } } });
    expect(watch(failing).map((report) => report.code)).toEqual(["notes_index_failed"]);
    expect(watch(failing)).toEqual([]);
    expect(watch(fine)).toEqual([]);
    expect(watch(failing).map((report) => report.code)).toEqual(["notes_index_failed"]);
  });

  it("the store reports a failure that arrives in a frame", async () => {
    const { port, report } = fakePort();
    let listener: ((frame: FeatureFrame) => void) | undefined;
    port.subscribeFrames = (next) => {
      listener = next;
      return Promise.resolve(() => undefined);
    };
    port.snapshot = () => Promise.resolve(bootstrap());
    const store = createOrbitStore(port);
    await store.getState().connect();
    expect(report).not.toHaveBeenCalled();
    listener?.(frame("notes", { list: [], index: { state: "failed", total: 0, loaded: 0 } }, 2));
    expect(report.mock.calls.map(([line]) => [line.code, line.class, line.source])).toEqual([
      ["notes_index_failed", "silent", "ui"],
    ]);
  });

  // Real runs of 2026-10-20: 0.55–0.8 s after `orbit_closing` the list was read
  // again, the read failed and a normal quit counted as a failure. The capture's
  // confirmation follows the closing notice 3 ms later, so it is no longer the
  // latest one when the read fails.
  const closing = {
    code: "orbit_closing",
    op: "op-close",
    sequence: 7,
    data: { cause: "shutdown" },
  };
  const confirmed = { code: "capture_cut_confirmed", op: "op-close", sequence: 8, data: {} };
  const failedIndex = { list: [], index: { state: "failed", total: 0, loaded: 0 } };

  it("once the daemon says it is closing, a read it cuts off is not reported", async () => {
    const { port, report } = fakePort();
    let listener: ((frame: FeatureFrame) => void) | undefined;
    port.subscribeFrames = (next) => {
      listener = next;
      return Promise.resolve(() => undefined);
    };
    port.snapshot = () => Promise.resolve(bootstrap());
    const store = createOrbitStore(port);
    await store.getState().connect();
    const status = { connection: { daemon: "ready", hub: "paired" }, settings: {} };
    listener?.(frame("status", { ...status, notices: [closing], notice: closing }, 2));
    listener?.(frame("status", { ...status, notices: [closing, confirmed], notice: confirmed }, 3));
    listener?.(frame("notes", failedIndex, 2));
    expect(report.mock.calls.map(([line]) => line.code)).not.toContain("notes_index_failed");
  });

  // Every read the orderly closure cuts (in flight, or asked after the
  // daemon stopped) ends with the cause the app's channel gives it:
  // `orbit_closing` (`LocalClient::stopped`, crates/orbit-ipc/src/ipc.rs),
  // whether or not the closing notice reached this window first.
  it("a read the orderly close cut is not reported, even before the closing notice", async () => {
    const { port, report } = fakePort();
    let listener: ((frame: FeatureFrame) => void) | undefined;
    port.subscribeFrames = (next) => {
      listener = next;
      return Promise.resolve(() => undefined);
    };
    port.snapshot = () => Promise.resolve(bootstrap());
    const store = createOrbitStore(port);
    await store.getState().connect();
    const cut = { list: [], index: { state: "failed", more: false, detail: "orbit_closing" } };
    listener?.(frame("notes", cut, 2));
    expect(report.mock.calls.map(([line]) => line.code)).not.toContain("notes_index_failed");
  });

  it("the library, the open note and the agenda cut by the orderly close are not failures", () => {
    const cut = view({
      calendar: { reading: { detail: "agenda_request_failed:orbit_closing" }, writes: [] },
      notes: {
        index: { state: "failed", more: false, detail: "orbit_closing" },
        open_read: { recording_id: "rec-1", revision: 3, state: "failed", detail: "orbit_closing" },
        library: { read: "failed", read_detail: "orbit_closing", refusals: [] },
      },
    });
    expect(stateFailures(cut)).toEqual([]);
    // A reread it cut keeps the note on screen with the cause beside it.
    const reread = view({
      notes: {
        open_read: {
          recording_id: "rec-1",
          revision: 3,
          state: "available",
          detail: "orbit_closing",
        },
      },
    });
    expect(stateFailures(reread)).toEqual([]);
    // Any other cause is still a failure.
    const failing = view({
      calendar: { reading: { detail: "agenda_request_failed:El helper no respondió" }, writes: [] },
      notes: {
        index: { state: "failed", more: false, detail: "El hub no respondió" },
        open_read: { recording_id: "rec-1", revision: 3, state: "failed", detail: null },
        library: { read: "failed", read_detail: null, refusals: [] },
      },
    });
    expect(stateFailures(failing).map((failure) => failure.code)).toEqual([
      "note_read_problem",
      "notes_index_failed",
      "library_read_failed",
      "agenda_read_failed",
    ]);
  });

  it("the last session's closing notice does not hide this session's failures", async () => {
    const { port, report } = fakePort();
    let listener: ((frame: FeatureFrame) => void) | undefined;
    port.subscribeFrames = (next) => {
      listener = next;
      return Promise.resolve(() => undefined);
    };
    // The notice log is durable: at the next start its newest notice is the
    // closing of the session before.
    const started = bootstrap() as { frames: FeatureFrame[] };
    for (const item of started.frames)
      if (item.feature === "status")
        Object.assign(item.view, { notices: [closing], notice: closing });
    port.snapshot = () => Promise.resolve(started as never);
    const store = createOrbitStore(port);
    await store.getState().connect();
    listener?.(frame("notes", failedIndex, 2));
    expect(report.mock.calls.map(([line]) => line.code)).toContain("notes_index_failed");
  });
});

describe("reads and the panel's links report their refusals", () => {
  it("a read the daemon refused is reported with the refusal's code", async () => {
    const { port, report } = fakePort({
      readSessionsPage: () =>
        Promise.resolve({ state: "absent", refusal: { code: "hub_unreachable", retry: "never" } }),
      readSessionMessages: () => Promise.reject(new Error("privado")),
    });
    const reads = reportingReads(port);
    await reads.readSessionsPage?.(null);
    await expect(reads.readSessionMessages?.("session", null)).rejects.toThrow();
    expect(report.mock.calls.map(([line]) => [line.code, line.source])).toEqual([
      ["hub_unreachable", "app"],
      ["internal", "app"],
    ]);
    for (const [line] of report.mock.calls) expectClosed(line);
  });

  // ORBIT-APP-G: a `timeout` arrived once with no data, so nobody knew which wait it was.
  it("a read that timed out says which wait it was and its numbers, as codes", async () => {
    const timeout = (operation: string) => ({
      state: "absent" as const,
      refusal: {
        code: "timeout" as const,
        operation,
        waited_ms: 8012,
        deadline_ms: 8000,
        retry: "never",
      },
    });
    const { port, report } = fakePort({
      readSessionsPage: () => Promise.resolve(timeout("session_list")),
      readSessionMessages: () => Promise.resolve(timeout("una espera privada")),
    });
    const reads = reportingReads(port);
    await reads.readSessionsPage?.(null);
    await reads.readSessionMessages?.("session", null);
    expect(report.mock.calls.map(([line]) => [line.code, line.source, line.data])).toEqual([
      ["timeout", "app", { operation: "session_list", elapsed_ms: 8012, timeout_ms: 8000 }],
      ["timeout", "app", { elapsed_ms: 8012, timeout_ms: 8000 }],
    ]);
    for (const [line] of report.mock.calls) expectClosed(line);
  });

  it("an agent's call reports the Mac's refusal or the hub's code, never a skill or a personality", async () => {
    const outcomes = [
      { outcome: "failed", refusal: { code: "not_paired" } },
      {
        outcome: "refused",
        refusal: {
          code: "skill_too_large",
          status: 413,
          numbers: { name: "privado", bytes: 40000, max_bytes: 32768 },
        },
      },
      { outcome: "done" },
    ] as const;
    let next = 0;
    const { port, report } = fakePort({
      agent: (call) => Promise.resolve({ call, outcome: outcomes[next++] ?? { outcome: "done" } }),
    });
    const agent = reportingAgent(port);
    const call = {
      call: "skill_save",
      agent_id: "vega",
      name: "privado",
      content: "---\nname: privado\n---\nTexto privado",
    } as const;
    for (let index = 0; index < outcomes.length; index += 1) await agent?.(call);
    expect(report.mock.calls.map(([line]) => [line.code, line.source])).toEqual([
      ["not_paired", "app"],
      ["skill_too_large", "app"],
    ]);
    for (const [line] of report.mock.calls) expectClosed(line);
  });

  it("a link the panel could not open is reported with the refusal's code", async () => {
    const { port, report } = fakePort({
      openUrl: () =>
        Promise.reject({
          refusal: { code: "invalid_parameter", parameter: "url", retry: "never" },
        }),
    });
    expect(await openPanelLink(port, "javascript:alert(1)")).toBe(es.meetingQuestion.linkRefused);
    expect(report.mock.calls.map(([line]) => [line.code, line.class])).toEqual([
      ["invalid_parameter", "failed"],
    ]);
  });
});

const FEATURES = [
  "status",
  "permissions",
  "agenda",
  "notes",
  "note",
  "recording",
  "assistant",
  "control",
  "briefing",
  "local",
] as const;

function frame(feature: string, view: Record<string, unknown>, counter: number): FeatureFrame {
  return { feature, view, revision: { epoch: 1, counter } } as unknown as FeatureFrame;
}

function bootstrap() {
  const views: Record<string, Record<string, unknown>> = {
    status: { connection: { daemon: "ready", hub: "paired" }, settings: {}, notices: [] },
    agenda: { reading: { state: "available" }, writes: [] },
    notes: { list: [], index: { state: "available", total: 0, loaded: 0 } },
    local: { update: { state: "idle" } },
    recording: { meeting: { phase: "idle" } },
  };
  return {
    revision: { epoch: 1, counter: 1 },
    frames: FEATURES.map((feature) => frame(feature, views[feature] ?? {}, 1)),
  } as never;
}
