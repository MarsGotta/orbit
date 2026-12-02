import { useEffect, useRef, useState } from "react";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { DaemonPort } from "../../bridge/port";
import { useCopy } from "../../i18n/CopyProvider";
import { newOp } from "../../state/interceptor";
import type { RenderCause } from "./render-generated-surface";
import styles from "./GeneratedSurface.module.css";

type Surface = NonNullable<ChatMessage["ui"]>;

/** The key at the call site tracks the hub's immutable surface revision. */
export function GeneratedSurface({ ui, report }: { ui: Surface; report?: DaemonPort["report"] }) {
  const es = useCopy();
  const [part] = useState(ui);
  const [painted, setPainted] = useState(false);
  const target = useRef<HTMLDivElement>(null);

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
          const cause = renderGeneratedSurface(surface, part);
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
    <section aria-label={es.assistant.generatedSurface} className={styles.surface} tabIndex={0}>
      <div ref={target} />
      {!painted && <p className={styles.fallback}>{part.fallback}</p>}
    </section>
  );
}
