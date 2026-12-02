import { useCopy } from "../../i18n/CopyProvider";
import { useEffect, useState } from "react";
import type { VaultSettings } from "../../bridge/generated/VaultSettings";
import { message, request, type VaultPort } from "./vault-request";

export function useVaultConfiguration(port: VaultPort | undefined) {
  useCopy();
  const [configuration, setConfiguration] = useState<VaultSettings | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let alive = true;
    setError(null);
    void request(port, { call: "config" })
      .then((answer) => {
        if (alive && answer.outcome === "config") setConfiguration(answer.configuration);
      })
      .catch((error: unknown) => {
        if (alive) setError(error);
      });
    return () => {
      alive = false;
    };
  }, [port, attempt]);
  return {
    configuration,
    setConfiguration,
    error: error === null ? null : message(error),
    retry: () => retry(attempt + 1),
  };
}
