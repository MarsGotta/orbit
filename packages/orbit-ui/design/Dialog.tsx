import { KiDialog } from "@kimen/react/ki-dialog";
import "@kimen/tokens/css/ki-dialog";
import { useCopy } from "../i18n/CopyProvider";
import {
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  type ComponentRef,
  type ReactNode,
} from "react";

import { Icon } from "./Icon";
import "./kimen-theme.css";
import styles from "./Dialog.module.css";

export interface DialogProps {
  title: string;
  subtitle?: string;
  children: ReactNode;
  /** The actions at the bottom right: a quiet «Cancelar» and the one main action. */
  footer?: ReactNode;
  onClose: () => void;
}

const FIELDS =
  "input:not(:disabled):not([type=hidden]), textarea:not(:disabled), select:not(:disabled)";

/**
 * A window over the view. Esc, a press outside it or its × close it; the focus
 * goes to its first field (or first button) and back to whatever opened it.
 */
export function Dialog({ title, subtitle, children, footer, onClose }: DialogProps) {
  const es = useCopy();
  const content = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    // Keep the close button first in Tab order while entering at the first field.
    const field = content.current?.querySelector<HTMLElement>(FIELDS);
    if (!field || content.current?.querySelector("[autofocus]")) return;
    field.setAttribute("autofocus", "");
    return () => field.removeAttribute("autofocus");
  }, []);
  return (
    <DialogSurface
      title={title}
      subtitle={subtitle}
      onClose={onClose}
      footer={
        footer && (
          <footer className={styles.footer}>
            <span className={styles.hint}>{es.controls.escToClose}</span>
            <div className={styles.actions}>{footer}</div>
          </footer>
        )
      }
    >
      <div className={styles.content} ref={content}>
        <button
          aria-label={es.controls.close}
          className={styles.close}
          onClick={onClose}
          type="button"
        >
          <Icon name="close" size={16} />
        </button>
        {subtitle && <p className={styles.subtitle}>{subtitle}</p>}
        {children}
      </div>
    </DialogSurface>
  );
}

interface DialogSurfaceProps extends DialogProps {
  className?: string;
  backdropDismiss?: boolean;
  initialFocus?: string;
}

/** The native modal and its focus lifecycle, also used by dialogs with custom headers. */
export function DialogSurface({
  title,
  subtitle,
  className,
  backdropDismiss = true,
  initialFocus,
  onClose,
  children,
  footer,
}: DialogSurfaceProps) {
  const previous = useRef<Element | null>(null);
  useLayoutEffect(() => {
    previous.current = document.activeElement;
  }, []);
  const surface = useDialogSurface(subtitle, Boolean(footer), initialFocus, onClose);
  useEffect(() => {
    return () => {
      const opener = previous.current;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return (
    <KiDialog
      className={[styles.dialog, className && styles.custom, className].filter(Boolean).join(" ")}
      closeOnBackdrop={backdropDismiss}
      heading={title}
      onKiClose={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      ref={surface}
    >
      {children}
      {footer && <div slot="footer">{footer}</div>}
    </KiDialog>
  );
}

function useDialogSurface(
  subtitle: string | undefined,
  hasFooter: boolean,
  initialFocus: string | undefined,
  onClose: () => void,
) {
  const dismiss = useEffectEvent(onClose);
  const host = useRef<ComponentRef<typeof KiDialog>>(null);
  const showRequested = useRef(false);
  useLayoutEffect(() => {
    const element = host.current;
    const shadow = element?.shadowRoot;
    if (!element || !shadow) return;

    const prepare = () => {
      const dialog = shadow.querySelector('[part="dialog"]');
      if (!dialog) return false;
      if (subtitle) dialog.setAttribute("aria-description", subtitle);
      else dialog.removeAttribute("aria-description");
      if (showRequested.current) return true;

      // Kimen reveals the footer in a later render. Opening sooner lets its
      // Shift+Tab handler consume the key while the last action is still hidden.
      if (hasFooter && !dialog.querySelector('[part="footer"]:not([hidden])')) return false;
      const target = initialFocus ? element.querySelector<HTMLElement>(initialFocus) : null;
      if (initialFocus && !target) return false;
      showRequested.current = true;
      // Kimen's entry focus does not include CodeMirror's editable div, and
      // Kimen moves the focus itself until it announces the opening.
      if (target) element.addEventListener("ki-open", opened, { once: true });
      void element.show();
      return true;
    };
    const opened = () => {
      const target = initialFocus ? element.querySelector<HTMLElement>(initialFocus) : null;
      target?.focus({ preventScroll: true });
    };
    const cancel = (event: Event) => {
      if (event.defaultPrevented || event.target !== shadow.querySelector('[part="dialog"]')) {
        return;
      }
      // Close through React before the browser restores the opener. Kimen's
      // deferred close can otherwise dismiss a reopen from that same opener.
      event.preventDefault();
      dismiss();
    };
    shadow.addEventListener("cancel", cancel, true);

    const rendered = new MutationObserver(() => {
      if (prepare()) rendered.disconnect();
    });
    if (!prepare()) {
      rendered.observe(shadow, { childList: true, subtree: true, attributeFilter: ["hidden"] });
      if (initialFocus) rendered.observe(element, { childList: true, subtree: true });
    }
    return () => {
      shadow.removeEventListener("cancel", cancel, true);
      element.removeEventListener("ki-open", opened);
      rendered.disconnect();
    };
  }, [subtitle, hasFooter, initialFocus]);
  return host;
}
