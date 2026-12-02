import type { ComponentPropsWithRef } from "react";
import styles from "./TextInput.module.css";

export type TextInputVariant = "transparent" | "dotted";

export interface TextInputProps extends ComponentPropsWithRef<"input"> {
  variant?: TextInputVariant;
}

export function TextInput({ className, variant = "transparent", ...props }: TextInputProps) {
  return <input className={`${styles.input} ${styles[variant]} ${className ?? ""}`} {...props} />;
}
