import { KiCheckbox } from "@kimen/react/ki-checkbox";
import "@kimen/tokens/css/ki-checkbox";
import { useCopy } from "../i18n/CopyProvider";
import type { ComponentRef, ReactNode, Ref } from "react";

import { useRequested, type CheckedChange } from "./requested";
import "./kimen-theme.css";
import styles from "./Checkbox.module.css";

export interface CheckboxProps {
  checked: boolean;
  disabled?: boolean;
  /** The visible label, which names it and presses it too. */
  children: ReactNode;
  onCheckedChange: CheckedChange;
  ref?: Ref<ComponentRef<typeof KiCheckbox>>;
}

/**
 * An action or a pending item: a press shows the new state at once, struck
 * through, with «Guardando…» beside it until the hub confirms. It never turns
 * back by itself; only a refusal puts back what the hub has.
 */
export function Checkbox({ checked, children, disabled, onCheckedChange, ref }: CheckboxProps) {
  const es = useCopy();
  const { requested, waiting, request } = useRequested(checked, onCheckedChange);
  const shown = requested ?? checked;
  return (
    <span className={styles.row}>
      <KiCheckbox
        aria-busy={waiting || undefined}
        checked={shown}
        className={styles.checkbox}
        disabled={disabled}
        onChange={(event) => request(event.currentTarget.checked)}
        onKeyDown={(event) => {
          // Orbit's original button activates on Enter as well as Space.
          if (event.key !== "Enter") return;
          event.preventDefault();
          event.currentTarget.click();
        }}
        ref={ref}
      >
        {children}
      </KiCheckbox>
      <span aria-live="polite" className={styles.saving}>
        {waiting ? es.controls.saving : null}
      </span>
    </span>
  );
}
