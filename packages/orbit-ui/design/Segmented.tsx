import { KiSegment } from "@kimen/react/ki-segment";
import { KiSegmentedControl } from "@kimen/react/ki-segmented-control";
import "@kimen/tokens/css/ki-segment";
import "@kimen/tokens/css/ki-segmented-control";
import "./kimen-theme.css";
import styles from "./Segmented.module.css";

export interface SegmentedProps<T extends string> {
  label: string;
  options: readonly { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}

/** Day / 3 days / Week / Month / Agenda, Dark / Light, Busy / Free. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: SegmentedProps<T>) {
  return (
    <KiSegmentedControl
      className={styles.segmented}
      label={label}
      onKiChange={(event) => {
        const option = options.find((item) => item.value === event.detail.value);
        // Keep the controlled choice if the caller declines the change.
        event.target.value = value;
        if (option) onChange(option.value);
      }}
      value={value}
    >
      {options.map((option) => (
        <KiSegment
          key={option.value}
          onClickCapture={(event) => {
            if (option.value !== value) return;
            // Clicking the current view also saves it as the calendar preference.
            event.preventDefault();
            onChange(option.value);
          }}
          value={option.value}
        >
          {option.label}
        </KiSegment>
      ))}
    </KiSegmentedControl>
  );
}
