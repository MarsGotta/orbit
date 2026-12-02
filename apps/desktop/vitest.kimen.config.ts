import react from "@vitejs/plugin-react";
import type {} from "@vitest/browser/providers/playwright";
import { defineConfig } from "vitest/config";

// The UI gate runs this project and installs WebKit with --install.
export default defineConfig({
  plugins: [react()],
  server: { fs: { allow: [".", "../../packages/orbit-ui"] } },
  test: {
    include: [
      "../../packages/orbit-ui/design/test-kimen.browser.tsx",
      "src/test-design-controls.browser.tsx",
    ],
    browser: {
      enabled: true,
      headless: true,
      provider: "playwright",
      screenshotFailures: false,
      instances: [{ browser: "webkit" }],
    },
  },
});
