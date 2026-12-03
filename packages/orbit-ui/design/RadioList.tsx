import { KiRadio } from "@kimen/react/ki-radio";
import { KiRadioGroup } from "@kimen/react/ki-radio-group";
import type { KiRadioGroup as RadioGroupElement } from "@kimen/elements/ki-radio-group";
import "@kimen/tokens/css/ki-radio";
import "@kimen/tokens/css/ki-radio-group";
import "./kimen-theme.css";
import styles from "./RadioList.module.css";

export interface RadioListProps<T extends string> {
  label: string;
  /** The form name that keeps the radios together. */
  name: string;
  options: readonly { value: T; label: string; help?: string }[];
  value: T;
  onChange: (value: T) => void;
}

/** A list of options with an explanation each: «Qué audio grabar» in New recording. */
export function RadioList<T extends string>(props: RadioListProps<T>) {
  const { label, name, options, value, onChange } = props;
  const events = {
    onchange(event: Event) {
      const group = event.currentTarget as RadioGroupElement;
      if (event.target !== group) return;
      const next = options.find((option) => option.value === group.value);
      group.value = value;
      if (next && next.value !== value) onChange(next.value);
    },
  };
  return (
    <KiRadioGroup
      className={styles.list}
      label={label}
      labelHidden
      name={name}
      value={value}
      {...events}
    >
      {options.map((option) => (
        <KiRadio
          className={styles.row}
          data-selected={option.value === value || undefined}
          key={option.value}
          value={option.value}
        >
          <span className={styles.text}>
            <span className={styles.title}>{option.label}</span>
            {option.help && (
              <>
                {" "}
                <span className={styles.help}>{option.help}</span>
              </>
            )}
          </span>
        </KiRadio>
      ))}
    </KiRadioGroup>
  );
}
