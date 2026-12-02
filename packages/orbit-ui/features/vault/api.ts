export function readFilter(
  operation: import("../../bridge/generated/VaultRead").VaultRead["operation"],
  path = "",
  page = 1,
  query = "",
): import("../../bridge/generated/VaultRead").VaultRead {
  return {
    operation,
    path,
    page,
    query,
    content: true,
    page_size: 50,
    state: "all",
    owner: "",
    today: "",
  };
}
