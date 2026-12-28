import type { VaultCall } from "orbit-ui/bridge/generated/VaultCall";
import type { VaultOutcome } from "orbit-ui/bridge/generated/VaultOutcome";
import type { FeatureFrame, FeatureId } from "orbit-ui/bridge/generated";
import type { AgentCall } from "orbit-ui/bridge/generated/AgentCall";
import type { AgentConfig } from "orbit-ui/bridge/generated/AgentConfig";
import type { AgentOutcome } from "orbit-ui/bridge/generated/AgentOutcome";
import type { AppCommand } from "orbit-ui/bridge/generated/AppCommand";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import type { ChatSessionSummary } from "orbit-ui/bridge/generated/ChatSessionSummary";
import type { SkillDocument } from "orbit-ui/bridge/generated/SkillDocument";
import type { Refusal } from "orbit-ui/bridge/refusal";

/** What the daemon publishes for each function, as the generated types say. */
export type Views = { [F in FeatureId]: Extract<FeatureFrame, { feature: F }>["view"] };

/** What the hub answers the reads a view makes itself. */
export interface HubData {
  sessions: ChatSessionSummary[];
  messages: Record<string, ChatMessage[]>;
  agents: Record<string, AgentConfig>;
  skills: Record<string, SkillDocument>;
}

/**
 * One step the capture takes before its picture, as Playwright takes it:
 * `selector` is a Playwright selector (`role=button[name="Enviar"]`, `text=…`).
 */
export type Step =
  | { click: string }
  /** With `at`, the mouse rests that many points from its top left: on one word of a text. */
  | { hover: string; at?: [number, number] }
  | { press: string }
  | { fill: string; text: string }
  /** Scrolls the box that holds it so it sits at the top, or with `end` at the bottom. */
  | { scroll: string; align?: "end" }
  | { wait: string }
  /** A press of the mouse `at` points from its top left, where no control is to aim at. */
  | { mouse: string; at: [number, number] }
  /** Drags it by `by` points with the mouse. */
  | { drag: string; by: [number, number] }
  /** Presses `at` points from its top left and moves by `by` without letting go: a drag in progress. */
  | { hold: string; at: [number, number]; by: [number, number] }
  /** Selects its text, as a person does with the mouse, and lets go. */
  | { select: string }
  /** Moves the page's clock this many milliseconds on, for a time that counts. */
  | { advance: number };

export interface Scenario {
  /** The file name and the `?s=` of the page. */
  id: string;
  /** The view, in Spanish, as the redesign brief names it. */
  view: string;
  /** The state it shows, in Spanish. */
  state: string;
  /** One line, in Spanish, of what the picture shows. */
  description: string;
  /** The floating call panel instead of the main window. */
  panel?: boolean;
  /**
   * The design system's sheet instead of the app: its components in their
   * states, no daemon. `annex` is the sheet of the annex's components.
   */
  sheet?: true | "annex";
  /**
   * The window's size in points, as the app gives it: the main window is
   * 1440 × 900 and the panel 340 points wide, as tall as its card
   * (`tauri.conf.json`, `src-tauri/src/panel.rs`).
   */
  size?: { width: number; height: number };
  /** The route the window opens on, `#/assistant` or `#/notes/<id>`. */
  route: string;
  /** What the daemon publishes at startup, from the showcase's ordinary day. */
  views?: (base: Views) => Views;
  /** What the daemon publishes once the window watches: notices, a new turn. */
  later?: (views: Views) => Partial<Views>;
  hub?: (base: HubData) => HubData;
  vault?: (call: VaultCall) => VaultOutcome | Promise<VaultOutcome>;
  /** The daemon never answers the first snapshot, or refuses it: the app before its first frames. */
  connect?: "hang" | "fail";
  /** The hub never answers the reads of the conversations: the window as it waits for them. */
  stall?: boolean;
  /** The refusal the daemon answers an order with, when it refuses it. */
  refuse?: (command: AppCommand) => Refusal | null;
  /**
   * What the daemon publishes after an order, beyond the showcase's own
   * reactions; a list is published in turn, a moment apart, as a hub's work
   * goes from under way to done.
   */
  react?: (views: Views, command: AppCommand) => Partial<Views> | Partial<Views>[] | null;
  /**
   * What the hub answers an assistant's call (profile, add, sign in…) and
   * what the daemon publishes after it; `null` leaves it to the showcase's
   * reading of the agents' configuration, and `"hang"` never answers.
   */
  agent?: (
    call: AgentCall,
    views: Views,
  ) => { outcome: AgentOutcome; views?: Partial<Views> } | "hang" | null;
  /** The orders the daemon never answers, to show them under way. */
  hold?: (command: AppCommand) => boolean;
  /** The browser storage the app reads at start, beyond onboarding done. */
  storage?: Record<string, string>;
  /** Whether the first-run guide was completed on this Mac (true by default). */
  onboarded?: boolean;
  /** The selector of what must be on screen before the picture. */
  ready: string;
  steps?: Step[];
}
