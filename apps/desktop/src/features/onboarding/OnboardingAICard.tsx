import { useState, type ReactNode } from "react";
import { Button } from "orbit-ui/design/Button";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import type { AIView } from "./hub-ai";
import styles from "./OnboardingView.module.css";

/** Something to do, in amber and always with its word. */
export function Missing({ children }: { children: ReactNode }) {
  return (
    <span className={styles.missing}>
      <span aria-hidden="true" className={styles.missingDot} />
      {children}
    </span>
  );
}

/** The first field of a card that opens. Outside any component: a new function each render would focus again. */
export const focusOnMount = (field: HTMLElement | null) => field?.focus();

interface Props {
  onClose: () => void;
  pendingLabel?: string;
  ready: boolean;
  submit: string;
  view: AIView;
}

/**
 * The end of every card: the refusal of what it sent, «Ahora no» and its
 * action. A refusal from before the card opened is another's, and is not shown.
 */
export function CardActions({ onClose, pendingLabel, ready, submit, view }: Props) {
  const copy = useCopy().onboardingInline;
  const [old, setOld] = useState(view.error !== "");
  // A card opens with nothing under way: what the hub does from here on is its own.
  if (old && view.busy) setOld(false);
  return (
    <>
      {view.error !== "" && !old && (
        <p className={`${styles.result} ${styles.failed}`} role="alert">
          {view.error}
        </p>
      )}
      <div className={styles.cardActions}>
        <Button disabled={view.busy} onClick={onClose} size={32} variant="ghost">
          {copy.notNow}
        </Button>
        <Button
          disabled={!ready}
          feedback={view.busy ? "pending" : "idle"}
          pendingLabel={pendingLabel}
          size={32}
          type="submit"
          variant="accent"
        >
          {submit}
        </Button>
      </div>
    </>
  );
}
