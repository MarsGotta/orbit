import { useCopy } from "../../i18n/CopyProvider";
import { useEffect, useState } from "react";
import type { VaultOutcome } from "../../bridge/generated/VaultOutcome";
import type { VaultRead } from "../../bridge/generated/VaultRead";
import { message, request, type VaultPort } from "../../shared/vault/vault-request";

export function useVaultRead(port: VaultPort | undefined, filter: VaultRead | null) {
  useCopy();
  const [answer, setAnswer] = useState<VaultOutcome | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, retry] = useState(0);
  const key = JSON.stringify(filter);
  useEffect(() => {
    const changed = () => retry((value) => value + 1);
    window.addEventListener("orbit-vault-content-changed", changed);
    return () => window.removeEventListener("orbit-vault-content-changed", changed);
  }, []);
  useEffect(() => {
    let alive = true;
    setAnswer(null);
    setError(null);
    const parsed = JSON.parse(key) as VaultRead | null;
    if (parsed === null) return;
    void request(port, { call: "read", request: parsed })
      .then((value) => {
        if (alive) setAnswer(value);
      })
      .catch((error: unknown) => {
        if (alive) setError(error);
      });
    return () => {
      alive = false;
    };
  }, [port, key, attempt]);
  return { answer, error: error === null ? null : message(error), retry: () => retry(attempt + 1) };
}
