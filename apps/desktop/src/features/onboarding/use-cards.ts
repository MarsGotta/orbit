import { useEffect, useId, useRef, useState } from "react";

/** What the step says after an action: it worked, or what is needed first. */
export type Said = { text: string; tone: "ok" | "warn" };

/**
 * The cards of «Tu IA»: a provider's, by its key, or the voice's. One is open
 * at a time, so what the hub last refused is always the open one's. Closing it
 * returns the focus to what opened it, or to its row when choosing took that
 * button away.
 */
export function useCards() {
  const prefix = useId();
  const idOf = (key: string) => `${prefix}-${key}`;
  const [open, setOpen] = useState<string | null>(null);
  const [said, setSaid] = useState<Said | null>(null);
  const last = useRef<string | null>(null);
  useEffect(() => {
    if (open === null && last.current !== null) {
      const opener = document.getElementById(idOf(last.current));
      (opener ?? document.getElementById(idOf(`${last.current}-row`)))?.focus();
    }
    last.current = open;
  }, [open]);
  return {
    open,
    said,
    idOf,
    /** Opens a card, or with null closes the one open; what was said before goes. */
    show: (key: string | null, words: Said | null = null) => {
      setOpen(key);
      setSaid(words);
    },
  };
}
export type Cards = ReturnType<typeof useCards>;
