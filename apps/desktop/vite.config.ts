import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { TEST_BUDGET_MS } from "../../packages/orbit-ui/test-budgets";
import { TEST_TIMEZONE } from "../../packages/orbit-ui/test-clock";

const PACKAGE = "../../packages/orbit-ui";
const EXCLUDED = ["node_modules/**", "dist/**", `${PACKAGE}/node_modules/**`];
const DESIGN_TESTS = `${PACKAGE}/design/**/*.test.{ts,tsx}`;

export default defineConfig({
  clearScreen: false,
  plugins: [react()],
  server: {
    strictPort: true,
    // Vitest serves the package's files; without this it denies them and finds no tests.
    fs: { allow: [".", PACKAGE] },
  },
  test: {
    // The zone is pinned too, so a run in another zone reads the same
    // labels. Node resets ICU when `process.env.TZ` is assigned, which is what
    // this does in every worker before the setup file runs.
    env: { TZ: TEST_TIMEZONE },
    environment: "jsdom",
    restoreMocks: true,
    // Vitest 4 restores only `vi.spyOn` spies; this also clears the calls of
    // the `vi.fn()` mocks a file creates once, as `restoreMocks` did in 3.
    mockReset: true,
    setupFiles: [`${PACKAGE}/test-setup.ts`],
    // Derived from how long a test takes under load, not Vitest's
    // default 5 s, which was below the measured p99. See `packages/orbit-ui/test-budgets.ts`.
    testTimeout: TEST_BUDGET_MS,
    exclude: EXCLUDED,
    // Only the design system's tests read styles from the stylesheets, so only
    // they load them. With the stylesheets in, jsdom matches every rule's
    // selector for each style it computes, and nwsapi keeps compiled selectors
    // in an LRU of 1 000 (`CACHE_LIMIT`): once the app's rules passed that
    // (about 950 when this was measured), the cache missed on every match and
    // a paging test went from 11 s to 64 s on its own, past its budget. Measured
    // on 2026-10-15: the whole suite takes 149 s with the stylesheets and 17 s
    // without, and without them only these ten tests fail
    // (`design/{tokens,primitives}.test.tsx`; the second was removed since).
    projects: [
      {
        extends: true,
        test: { name: "design", include: [DESIGN_TESTS], css: true },
      },
      {
        extends: true,
        test: {
          name: "app",
          include: ["src/**/*.test.{ts,tsx}", `${PACKAGE}/**/*.test.{ts,tsx}`],
          exclude: [...EXCLUDED, DESIGN_TESTS],
          css: { include: [] },
        },
      },
    ],
  },
});
