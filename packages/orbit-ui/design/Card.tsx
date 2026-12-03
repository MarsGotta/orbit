import { KiCard } from "@kimen/react/ki-card";
import "@kimen/tokens/css/ki-card";
import "./kimen-theme.css";
import type { ReactNode } from "react";
import styles from "./Card.module.css";

export interface CardProps {
  children: ReactNode;
}

export function Card({ children }: CardProps) {
  return (
    <KiCard className={styles.card}>
      <div className={styles.content}>{children}</div>
    </KiCard>
  );
}
