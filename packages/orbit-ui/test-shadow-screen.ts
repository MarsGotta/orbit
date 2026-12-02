import {
  buildQueries,
  getConfig,
  getQueriesForElement,
  isInaccessible,
  queryAllByRole,
  queryAllByText,
  screen,
  type ByRoleMatcher,
  type ByRoleOptions,
  type Matcher,
  type SelectorMatcherOptions,
} from "@testing-library/react";

function* openRoots(
  root: HTMLElement | ShadowRoot,
  includeHost: (host: Element) => boolean,
): Generator<HTMLElement> {
  // Testing Library accepts a DocumentFragment at runtime. Its types name only HTMLElement.
  yield root as HTMLElement;
  for (const host of root.querySelectorAll("*")) {
    if (host.shadowRoot && includeHost(host)) yield* openRoots(host.shadowRoot, includeHost);
  }
}

function queryAllDeepByRole(root: HTMLElement, role: ByRoleMatcher, options?: ByRoleOptions) {
  const hidden = options?.hidden ?? getConfig().defaultHidden;
  return Array.from(openRoots(root, (host) => hidden || !isInaccessible(host))).flatMap((scope) =>
    queryAllByRole(scope, role, options),
  );
}

function queryAllDeepByText(root: HTMLElement, text: Matcher, options?: SelectorMatcherOptions) {
  return Array.from(openRoots(root, () => true)).flatMap((scope) =>
    queryAllByText(scope, text, options),
  );
}

const [queryByRole, getAllByRole, getByRole, findAllByRole, findByRole] = buildQueries<
  [role: ByRoleMatcher, options?: ByRoleOptions]
>(
  queryAllDeepByRole,
  (_root, role, options) =>
    `Found multiple controls with role "${role}" and name ${String(options?.name)}`,
  (_root, role, options) =>
    `Unable to find a control with role "${role}" and name ${String(options?.name)}`,
);
const [queryByText, getAllByText, getByText, findAllByText, findByText] = buildQueries<
  [text: Matcher, options?: SelectorMatcherOptions]
>(
  queryAllDeepByText,
  (_root, text) => `Found multiple elements with text "${text}"`,
  (_root, text) => `Unable to find an element with text "${text}"`,
);

const shadowQueries = {
  queryAllByRole: queryAllDeepByRole,
  queryByRole,
  getAllByRole,
  getByRole,
  findAllByRole,
  findByRole,
  queryAllByText: queryAllDeepByText,
  queryByText,
  getAllByText,
  getByText,
  findAllByText,
  findByText,
};

/** Opt in when a test needs role or text queries across open shadow roots. */
export function shadowWithin(root: HTMLElement) {
  return getQueriesForElement<typeof shadowQueries>(root, shadowQueries) as Pick<
    typeof screen,
    keyof typeof shadowQueries
  >;
}

export const shadowScreen = {
  ...screen,
  ...shadowWithin(document.body),
};
