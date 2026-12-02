export function noteRoute(path: string, markdown = false): string {
  return `#/vault/n/${encodeURIComponent(path.replace(/^\//, ""))}${markdown ? "?md=1" : ""}`;
}

export function proposalRoute(id: string) {
  return `#/vault/distill/${encodeURIComponent(id)}`;
}
