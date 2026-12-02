import { KiToast } from "@kimen/react/ki-toast";
import { KiToaster } from "@kimen/react/ki-toaster";
import "@kimen/tokens/css/ki-toast";
import "@kimen/tokens/css/ki-toaster";
import { useCopy } from "../i18n/CopyProvider";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import type { NoticeClass } from "../bridge/generated/NoticeClass";

import { Spinner } from "./Spinner";
import { useCornerPlace } from "./toast-queue";
import "./kimen-theme.css";
import styles from "./Toast.module.css";

const STACK_ID = "orbit-notices";
// Five seconds is enough to read a short confirmation without covering the view.
const DONE_VISIBLE_MS = 5_000;
// A notice the reader can act on (undo a deletion, open the saved note) stays
// ten seconds: reaching its button takes longer than reading it (reported 2026-10-20).
const ACTIONABLE_VISIBLE_MS = 10_000;

/** The corner, top right, where every notice of the window appears. */
export function ToastStack() {
  const es = useCopy();
  return (
    <KiToaster className={styles.stack} id={STACK_ID} label={es.shell.notice} placement="top-end" />
  );
}

export type ToastKind = Exclude<NoticeClass, "silent">;

export interface ToastProps {
  embedded?: boolean;
  persistent?: boolean;
  /** The title: what happened. */
  message: string;
  /** One line more: why, or what to do. */
  detail?: ReactNode;
  /**
   * `done` goes after 5 s (10 s with an action or «Deshacer»); `working`
   * stays until its work ends; `fixable` and `failed` stay until closed.
   */
  kind?: ToastKind;
  action?: ReactNode;
  onClose: () => void;
  onUndo?: () => void;
}

/** One presentation and lifecycle for the interceptor and local confirmations. */
export function Toast({ persistent, ...props }: ToastProps) {
  const es = useCopy();
  const { embedded, kind = "done", action, onClose, onUndo } = props;
  const [visible, setVisible] = useState(true);
  const [stack, setStack] = useState<HTMLElement | null>(null);
  const shown = useCornerPlace(embedded !== true && visible);
  const close = useRef(onClose);
  const dismissed = useRef(false);
  const duration =
    onUndo !== undefined || action !== undefined ? ACTIONABLE_VISIBLE_MS : DONE_VISIBLE_MS;

  const dismiss = useCallback((beforeClose?: () => void) => {
    if (dismissed.current) return;
    dismissed.current = true;
    setVisible(false);
    beforeClose?.();
    close.current();
  }, []);

  useEffect(() => {
    close.current = onClose;
  }, [onClose]);
  useEffect(() => {
    if (embedded !== true) setStack(document.getElementById(STACK_ID));
  }, [embedded]);
  useEffect(() => {
    if (!visible || !shown || persistent || kind !== "done") return;
    const timer = window.setTimeout(() => dismiss(), duration);
    return () => window.clearTimeout(timer);
  }, [dismiss, duration, kind, persistent, shown, visible]);

  if (!visible || !shown) return null;
  // Orbit starts the timer when a corner place opens and keeps it running
  // through hover and focus. Kimen supplies the live region and the surface.
  const toast = (
    <KiToast
      className={`${styles.toast} ${embedded ? styles.embedded : ""}`}
      data-expires={(kind === "done" && !persistent) || undefined}
      data-kind={kind}
      dismissible={false}
      duration={0}
      onKiDismiss={(event) => {
        if (event.target === event.currentTarget) dismiss();
      }}
      tone={kind === "fixable" || kind === "failed" ? "danger" : "neutral"}
      style={{ "--notice-duration": `${duration}ms` } as CSSProperties}
    >
      <ToastBody {...props} kind={kind} dismiss={dismiss} closeLabel={es.shell.closeNotice} />
    </KiToast>
  );
  return stack && !embedded ? createPortal(toast, stack) : toast;
}

function ToastBody(
  props: ToastProps & {
    kind: ToastKind;
    dismiss: (beforeClose?: () => void) => void;
    closeLabel: string;
  },
) {
  const { message, detail, kind, action, onUndo, dismiss, closeLabel } = props;
  return (
    <div className={styles.row}>
      <span aria-hidden="true" className={styles.signal} data-signal={kind}>
        {kind === "working" && <Spinner size={12} />}
      </span>
      <div className={styles.body}>
        <span className={styles.message}>{message}</span>
        {detail && <span className={styles.detail}>{detail}</span>}
        {(action !== undefined || onUndo !== undefined) && (
          <div className={styles.actions}>
            {action}
            {onUndo && <UndoButton onUndo={() => dismiss(onUndo)} />}
          </div>
        )}
      </div>
      <button
        aria-label={closeLabel}
        className={styles.close}
        onClick={() => dismiss()}
        type="button"
      >
        <span aria-hidden="true">×</span>
      </button>
    </div>
  );
}

/** «Deshacer 9s»: the real undo, offered while the notice lasts. */
function UndoButton({ onUndo }: { onUndo: () => void }) {
  const es = useCopy();
  const [count, setCount] = useState(ACTIONABLE_VISIBLE_MS / 1_000);
  useEffect(() => {
    const interval = window.setInterval(() => {
      setCount((current) => Math.max(0, current - 1));
    }, 1_000);
    return () => window.clearInterval(interval);
  }, []);
  return (
    <button onClick={onUndo} type="button">
      {es.design.undo} {es.shellInline.undoCountdown(count)}
    </button>
  );
}
