import { KiPopover } from "@kimen/react/ki-popover";
import "@kimen/tokens/css/ki-popover";
import {
  useId,
  useLayoutEffect,
  useReducer,
  useRef,
  type ComponentRef,
  type ReactNode,
} from "react";
import "./kimen-theme.css";
import styles from "./Popover.module.css";

export interface PopoverProps {
  /** What the anchored window is for: «Cambiar quién habla». */
  label: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The content of the control it hangs from. */
  trigger: ReactNode;
  triggerClassName?: string;
  /** Which edge of the control it lines up with. */
  align?: "start" | "end";
  children: ReactNode;
}

/**
 * A menu or small window anchored to the control that opens it. Esc or a
 * press outside closes it; Esc gives the focus back to the control. A large
 * change is confirmed as the last step inside it, not in another window.
 */
export function Popover(props: PopoverProps) {
  const { label, open, onOpenChange, trigger, triggerClassName, align = "start", children } = props;
  const id = useId();
  const triggerId = `${id}-trigger`;
  const panel = useRef<ComponentRef<typeof KiPopover>>(null);
  const [dismissals, recordDismissal] = useReducer((count: number) => count + 1, 0);

  useLayoutEffect(() => {
    // Kimen closes before emitting. If the caller kept the panel mounted,
    // restore its controlled state without remounting its fields.
    const element = panel.current;
    if (open && element && !element.open) element.open = true;
  }, [open, dismissals]);

  return (
    <span className={styles.anchor}>
      <button
        aria-controls={open ? id : undefined}
        aria-expanded={open}
        className={triggerClassName ?? styles.trigger}
        aria-haspopup="dialog"
        id={triggerId}
        onClickCapture={(event) => {
          // The caller owns open state and can decline an opening.
          event.preventDefault();
          onOpenChange(!open);
        }}
        type="button"
      >
        {trigger}
      </button>
      {open && (
        <KiPopover
          arrow={false}
          className={styles.panel}
          for={triggerId}
          id={id}
          label={label}
          onKiClose={(event) => {
            if (event.target !== event.currentTarget) return;
            onOpenChange(false);
            recordDismissal();
          }}
          open
          placement={`bottom-${align}`}
          ref={panel}
        >
          {children}
        </KiPopover>
      )}
    </span>
  );
}
