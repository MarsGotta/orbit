import react from "@vitejs/plugin-react";
import type {} from "@vitest/browser/providers/playwright";
import { defineConfig } from "vitest/config";

// The UI gate runs this project and installs WebKit with --install.
export default defineConfig({
  plugins: [react()],
  // Prebundle the lazy surface before a browser test first opens it.
  optimizeDeps: {
    entries: ["../../packages/orbit-ui/features/assistant/render-generated-surface.ts"],
  },
  server: { fs: { allow: [".", "../../packages/orbit-ui", "../../contracts/genui"] } },
  test: {
    include: [
      "../../packages/orbit-ui/design/test-kimen.browser.tsx",
      "src/features/assistant/test-generated-surface.browser.tsx",
      "src/features/assistant/test-generated-action.browser.tsx",
    ],
    browser: {
      enabled: true,
      headless: true,
      provider: "playwright",
      screenshotFailures: false,
      instances: [{ browser: "webkit" }],
      commands: {
        reduceMotion: ({ page }, enabled: boolean) =>
          page.emulateMedia({ reducedMotion: enabled ? "reduce" : null }),
      },
    },
  },
});
