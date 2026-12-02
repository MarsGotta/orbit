import { useId, useState } from "react";
import { useCopy } from "../../i18n/CopyProvider";
import { Button } from "../../design/Button";
import type { SignInView } from "./use-sign-in";
import styles from "./SignInWaiting.module.css";
import fields from "./AssistantFields.module.css";

/** The code Claude's page shows after signing in, pasted back into Orbit. */
function PasteCode({
  vendor,
  view,
  onSubmit,
}: {
  vendor: string;
  view: Extract<SignInView, { state: "waiting" }>;
  onSubmit: (code: string) => void;
}) {
  const copy = useCopy().extras.assistantsCopy;
  const [code, setCode] = useState("");
  const id = useId();
  return (
    <span className={styles.pasteCode}>
      <label className={fields.fieldLabel} htmlFor={id}>
        {copy.pasteCode}
      </label>
      <span className={styles.pasteRow}>
        <input
          aria-describedby={`${id}-help`}
          className={fields.input}
          id={id}
          onChange={(event) => setCode(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && code.trim() !== "") onSubmit(code);
          }}
          spellCheck={false}
          type="text"
          value={code}
        />
        <Button
          disabled={code.trim() === "" || view.sendingCode}
          onClick={() => onSubmit(code)}
          size={32}
        >
          {copy.sendCode}
        </Button>
      </span>
      <span className={fields.fieldHint} id={`${id}-help`}>
        {copy.pasteCodeHelp(vendor)}
      </span>
      {view.codeError !== undefined && (
        <span className={fields.fieldError} role="alert">
          {view.codeError}
        </span>
      )}
    </span>
  );
}

/** While the browser is open: what to do there, Codex's code or Claude's to paste, and «Cancelar». */
export function SignInWaiting({
  vendor,
  view,
  onCode,
  onCancel,
}: {
  vendor: string;
  view: Extract<SignInView, { state: "waiting" }> | { state: "starting" };
  onCode: (code: string) => void;
  onCancel: () => void;
}) {
  const copy = useCopy().extras.assistantsCopy;
  return (
    <>
      <span className={styles.block}>{copy.waitingText(vendor)}</span>
      {view.state === "waiting" && view.code !== undefined && (
        <span className={styles.deviceCode}>{copy.deviceCode(view.code)}</span>
      )}
      {view.state === "waiting" && view.browserFailed && view.url !== undefined && (
        <span className={styles.block}>
          {copy.browserNotOpened} <span className={styles.url}>{view.url}</span>
        </span>
      )}
      {view.state === "waiting" && view.expectsCode && (
        <PasteCode onSubmit={onCode} vendor={vendor} view={view} />
      )}
      <span className={styles.block}>
        <Button onClick={onCancel} size={28} variant="ghost">
          {copy.cancelSignIn}
        </Button>
      </span>
    </>
  );
}
