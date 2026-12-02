import { KiOption } from "@kimen/react/ki-option";
import { KiSelect } from "@kimen/react/ki-select";
import "@kimen/tokens/css/ki-select";
import { useCallback, useEffect, useRef, type ComponentRef } from "react";
import "./kimen-theme.css";
import styles from "./Select.module.css";

type SelectElement = ComponentRef<typeof KiSelect>;

interface SelectProps {
  className?: string;
  disabled?: boolean;
  id?: string;
  label: string;
  labelHidden?: boolean;
  onChange: (value: string) => void;
  options: readonly { value: string; label: string }[];
  ref?: (trigger: HTMLButtonElement | HTMLSelectElement | null) => void;
  value: string;
}

export function Select(props: SelectProps) {
  const { options, value } = props;
  const shown = options.some((option) => option.value === value)
    ? value
    : (options[0]?.value ?? "");
  // Older supported WebKit builds can open the popover but cannot anchor it.
  if (globalThis.CSS?.supports?.("position-area", "bottom") === false)
    return <NativeSelect {...props} value={shown} />;
  return <KimenSelect {...props} value={shown} />;
}

function NativeSelect({
  className,
  disabled,
  id,
  label,
  labelHidden,
  onChange,
  options,
  ref,
  value,
}: SelectProps) {
  return (
    <label className={[styles.native, className].filter(Boolean).join(" ")}>
      {!labelHidden && <span>{label}</span>}
      <select
        aria-label={label}
        disabled={disabled}
        id={id}
        onChange={(event) => onChange(event.currentTarget.value)}
        ref={ref}
        value={value}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function KimenSelect({
  className,
  disabled,
  id,
  label,
  labelHidden,
  onChange,
  options,
  ref,
  value,
}: SelectProps) {
  const attach = useKimenTrigger(ref);
  return (
    <KiSelect
      className={[styles.select, labelHidden && styles.labelHidden, className]
        .filter(Boolean)
        .join(" ")}
      disabled={disabled}
      id={id}
      label={label}
      onChange={(event) => {
        const next = event.currentTarget.value;
        event.currentTarget.value = value;
        if (next !== value) onChange(next);
      }}
      onKeyDown={(event) => {
        // The listbox handles Escape before a surrounding Orbit popover does.
        if (event.key === "Escape" && event.defaultPrevented) event.stopPropagation();
      }}
      ref={attach}
      value={value}
    >
      {options.map((option) => (
        <KiOption key={option.value} value={option.value}>
          {option.label}
        </KiOption>
      ))}
    </KiSelect>
  );
}

function useKimenTrigger(ref: SelectProps["ref"]) {
  const host = useRef<SelectElement>(null);
  useEffect(() => {
    const root = host.current?.shadowRoot;
    if (!ref || !root) return;
    let active = true;
    let reported = false;
    const ready = new MutationObserver(reportTrigger);
    function reportTrigger() {
      if (!active || reported) return;
      const trigger = root?.querySelector<HTMLButtonElement>('[part="trigger"]');
      if (!trigger) return;
      ready.disconnect();
      reported = true;
      ref?.(trigger);
    }
    // A caller can focus the live button once both React and Kimen have mounted.
    ready.observe(root, { childList: true });
    queueMicrotask(reportTrigger);
    return () => {
      active = false;
      ready.disconnect();
      if (reported) ref(null);
    };
  }, [ref]);

  return useCallback((node: SelectElement | null) => {
    // Kimen distinguishes an explicit empty option from a missing default
    // by the attribute, even when the React adapter sets value to "".
    node?.setAttribute("value", "");
    host.current = node;
  }, []);
}
