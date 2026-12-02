import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { AppCommand } from "../../bridge/generated";
import type { UiActionStatus } from "../../bridge/generated/UiActionStatus";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { DaemonPort } from "../../bridge/port";
import { useCopy } from "../../i18n/CopyProvider";
import { newOp } from "../../state/interceptor";
import type { Gesture, RenderCause } from "./render-generated-surface";
import styles from "./GeneratedSurface.module.css";

type Surface = NonNullable<ChatMessage["ui"]>;

interface SurfaceProps {
  ui: Surface;
  report?: DaemonPort["report"];
  send: (command: AppCommand) => unknown;
  sessionId?: string | null;
  messageId: string;
  status?: UiActionStatus;
}

function useSurfaceAction({
  ui,
  send,
  sessionId,
  messageId,
  status,
}: Omit<SurfaceProps, "report">) {
  const es = useCopy();
  const sending = useRef<string | null>(null);
  const [submitted, setSubmitted] = useState<string | null>(null);
  const [notSent, setNotSent] = useState(false);
  // A local command acknowledgment can arrive before its assistant topic.
  const waiting =
    status?.state === "pending" || (submitted !== null && status?.submission_id !== submitted);
  const settled =
    status !== undefined && status.submission_id === submitted && status.state !== "pending";
  useEffect(() => {
    if (!settled) return;
    sending.current = null;
    setSubmitted(null);
  }, [settled]);

  const blocked = useEffectEvent(() => waiting || sending.current !== null);
  const submit = useEffectEvent(async (gesture: Gesture) => {
    if (sessionId == null || blocked()) return;
    const id = newOp();
    sending.current = id;
    setSubmitted(id);
    setNotSent(false);
    function couldNotQueue() {
      if (sending.current !== id) return;
      sending.current = null;
      setSubmitted(null);
      setNotSent(true);
    }
    try {
      const queued = await send({
        command: "chat_ui_action",
        submission_id: id,
        params: {
          session_id: sessionId,
          message_id: messageId,
          surface_id: ui.id,
          revision: ui.revision,
          ...gesture,
        },
      });
      if (queued === false) couldNotQueue();
    } catch {
      couldNotQueue();
    }
  });
  const error = notSent
    ? es.assistant.uiActionNotSent
    : status?.state === "refused" && !waiting
      ? es.assistant.uiActionRefusal(status.refusal.code, status.refusal.numbers)
      : undefined;

  return { waiting, blocked, submit, error };
}

/** The key at the call site tracks the hub's immutable surface revision. */
export function GeneratedSurface({ ui, report, ...action }: SurfaceProps) {
  const es = useCopy();
  const [part] = useState(ui);
  const [painted, setPainted] = useState(false);
  const target = useRef<HTMLDivElement>(null);
  const { waiting, blocked, submit, error } = useSurfaceAction({ ui: part, ...action });

  useEffect(() => {
    const surface = target.current;
    if (surface === null) return;
    let active = true;
    function rejected(cause: RenderCause | "renderer_error" | "renderer_unavailable") {
      if (!active) return;
      void report?.({
        op: newOp(),
        class: "failed",
        source: "ui",
        code: "chat_ui_render_failed",
        data: { cause },
      }).catch(() => undefined);
    }

    void import("./render-generated-surface").then(
      ({ renderGeneratedSurface }) => {
        if (!active) return;
        try {
          const cause = renderGeneratedSurface(
            surface,
            part,
            (gesture) => {
              if (active) void submit(gesture);
            },
            () => !active || blocked(),
          );
          if (cause === undefined) setPainted(true);
          else rejected(cause);
        } catch {
          surface.replaceChildren();
          rejected("renderer_error");
        }
      },
      () => rejected("renderer_unavailable"),
    );
    return () => {
      active = false;
    };
  }, [part, report]);

  return (
    <section
      aria-busy={waiting || undefined}
      aria-label={es.assistant.generatedSurface}
      className={styles.surface}
      tabIndex={0}
    >
      <div ref={target} />
      {!painted && <p className={styles.fallback}>{part.fallback}</p>}
      {error !== undefined && <p role="alert">{error}</p>}
    </section>
  );
}
