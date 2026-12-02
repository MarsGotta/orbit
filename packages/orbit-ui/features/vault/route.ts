import { useEffect, useState } from "react";
import { noteRoute } from "../../shared/vault/vault-links";

export interface VaultRoute {
  section: "home" | "tasks" | "map" | "note" | "distill";
  path: string;
  markdown: boolean;
}
export function readRoute(): VaultRoute {
  const route = window.location.hash.slice(1);
  const [path = "", query = ""] = route.split("?");
  const section = path.startsWith("/vault/distill/")
    ? "distill"
    : path.startsWith("/vault/n/")
      ? "note"
      : path === "/vault/tasks"
        ? "tasks"
        : path === "/vault/map"
          ? "map"
          : "home";
  let note = "";
  try {
    if (section === "distill") note = decodeURIComponent(path.slice("/vault/distill/".length));
    if (section === "note") note = decodeURIComponent(path.slice("/vault/n/".length));
  } catch {
    note = "";
  }
  return { section, path: note, markdown: new URLSearchParams(query).get("md") === "1" };
}
export function openNote(path: string) {
  window.location.hash = noteRoute(path);
}
export function useVaultRoute() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const changed = () => setRoute(readRoute());
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  return route;
}
