import { KiDialog } from "@kimen/react/ki-dialog";
import "@kimen/tokens/css/ki-dialog";
import { useCopy } from "../i18n/CopyProvider";
import { useEffect, useLayoutEffect, useRef, type ComponentRef, type ReactNode } from "react";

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
  const previous = useRef<Element | null>(null);
  useLayoutEffect(() => {
    previous.current = document.activeElement;
    // Keep the close button first in Tab order while entering at the first field.
    const field = content.current?.querySelector<HTMLElement>(FIELDS);
    if (!field || content.current?.querySelector("[autofocus]")) return;
    field.setAttribute("autofocus", "");
    return () => field.removeAttribute("autofocus");
  }, []);
  const surface = useDialogSurface(subtitle, Boolean(footer));
  useEffect(() => {
    return () => {
      const opener = previous.current;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return (
    <KiDialog
      className={styles.dialog}
      closeOnBackdrop
      heading={title}
      onKiClose={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      ref={surface}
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
      {footer && (
        <footer className={styles.footer} slot="footer">
          <span className={styles.hint}>{es.controls.escToClose}</span>
          <div className={styles.actions}>{footer}</div>
        </footer>
      )}
    </KiDialog>
  );
}

function useDialogSurface(subtitle: string | undefined, hasFooter: boolean) {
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
      showRequested.current = true;
      void element.show();
      return true;
    };
    if (prepare()) return;
    const rendered = new MutationObserver(() => {
      if (prepare()) rendered.disconnect();
    });
    rendered.observe(shadow, { childList: true, subtree: true, attributeFilter: ["hidden"] });
    return () => rendered.disconnect();
  }, [subtitle, hasFooter]);
  return host;
}
