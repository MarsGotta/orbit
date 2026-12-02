import { KiSwitch } from "@kimen/react/ki-switch";
import "@kimen/tokens/css/ki-switch";
import { useCopy } from "../i18n/CopyProvider";
import type { ComponentRef, ReactNode, Ref } from "react";

import { useRequested, type CheckedChange } from "./requested";
import "./kimen-theme.css";
import styles from "./Switch.module.css";

export interface SwitchProps {
  checked: boolean;
  disabled?: boolean;
  /** Its name; with `children` the visible label (at the right, also pressable) names it instead. */
  label: string;
  children?: ReactNode;
  onCheckedChange: CheckedChange;
  ref?: Ref<ComponentRef<typeof KiSwitch>>;
  /**
   * It depends on a permission or on the system: after a press it does not
   * move, it says «Esperando a macOS…» until `checked` changes or the request is refused.
   */
  waitsForSystem?: boolean;
}

export function Switch(props: SwitchProps) {
  const es = useCopy();
  const { checked, children, disabled, label, onCheckedChange, ref, waitsForSystem } = props;
  const { waiting, request } = useRequested(checked, onCheckedChange);
  const held = waitsForSystem === true && waiting;
  return (
    <span className={styles.row}>
      <KiSwitch
        aria-busy={held || undefined}
        aria-label={children === undefined ? label : undefined}
        checked={checked}
        className={styles.switch}
        disabled={disabled}
        onChange={(event) => {
          const next = event.currentTarget.checked;
          // Kimen toggles before emitting change. Restore the confirmed value
          // even when a press is ignored or the consumer does not render.
          event.currentTarget.checked = checked;
          if (held) return;
          if (waitsForSystem === true) request(next);
          else void onCheckedChange(next);
        }}
        onKeyDown={(event) => {
          // Orbit's original button activates on Enter as well as Space.
          if (event.key !== "Enter") return;
          event.preventDefault();
          event.currentTarget.click();
        }}
        ref={ref}
      >
        {children}
      </KiSwitch>
      <span aria-live="polite" className={styles.waiting}>
        {held ? es.controls.waitingForMacos : null}
      </span>
    </span>
  );
}
