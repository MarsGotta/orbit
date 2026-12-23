import react from "@vitejs/plugin-react";
import { playwright } from "@vitest/browser-playwright";
import { defineConfig } from "vitest/config";

// The UI gate runs this project and installs WebKit with --install.
export default defineConfig({
  plugins: [react()],
  resolve: { dedupe: ["react", "react-dom"] },
  // Prebundle the lazy surface and the Kimen wrappers before a browser test first opens them.
  optimizeDeps: {
    entries: ["../../packages/orbit-ui/features/assistant/render-generated-surface.ts"],
    include: [
      "@testing-library/react",
      "zustand",
      "orbit-ui > @kimen/react/ki-avatar",
      "orbit-ui > @kimen/react/ki-badge",
      "orbit-ui > @kimen/react/ki-card",
      "orbit-ui > @kimen/react/ki-icon",
      "orbit-ui > @kimen/react/ki-progress",
      "orbit-ui > @kimen/react/ki-radio",
      "orbit-ui > @kimen/react/ki-radio-group",
      "orbit-ui > @kimen/react/ki-tool-call",
      "orbit-ui > @kimen/react/ki-reasoning",
      "orbit-ui > @kimen/react/ki-plan-step",
      "orbit-ui > @kimen/react/ki-plan",
      "orbit-ui > @kimen/react/ki-file-card",
      "orbit-ui > @kimen/react/ki-code-block",
      "orbit-ui > @kimen/react/ki-checkbox",
      "orbit-ui > @kimen/react/ki-dialog",
      "orbit-ui > @kimen/react/ki-menu",
      "orbit-ui > @kimen/react/ki-menu-item",
      "orbit-ui > @kimen/react/ki-option",
      "orbit-ui > @kimen/react/ki-popover",
      "orbit-ui > @kimen/react/ki-segment",
      "orbit-ui > @kimen/react/ki-segmented-control",
      "orbit-ui > @kimen/react/ki-skeleton",
      "orbit-ui > @kimen/react/ki-spinner",
      "orbit-ui > @kimen/react/ki-switch",
      "orbit-ui > @kimen/react/ki-toast",
      "orbit-ui > @kimen/react/ki-toaster",
      // Reached only through a step on another Mac (WorkMacs).
      "orbit-ui > @kimen/elements/icons/unplug",
    ],
  },
  server: { fs: { allow: [".", "../../packages/orbit-ui", "../../contracts/genui"] } },
  test: {
    include: [
      "../../packages/orbit-ui/design/test-kimen.browser.tsx",
      "src/features/assistant/test-generated-surface.browser.tsx",
      "src/features/assistant/test-generated-action.browser.tsx",
      "src/features/assistant/test-generated-native-select.browser.tsx",
      "src/test-design-choices.browser.tsx",
      "src/test-design-forms.browser.tsx",
      "src/test-design-select.browser.tsx",
      "src/test-design-controls.browser.tsx",
      "src/test-design-dialog.browser.tsx",
      "src/test-design-pieces.browser.tsx",
      "src/test-assistant-pieces.browser.tsx",
      "src/test-assistant-dialogs.browser.tsx",
      "src/test-assistant-work.browser.tsx",
      "src/test-design-overlays.browser.tsx",
    ],
    browser: {
      enabled: true,
      headless: true,
      provider: playwright(),
      screenshotFailures: false,
      instances: [{ browser: "webkit" }],
      commands: {
        reduceMotion: ({ page }, enabled: boolean) =>
          page.emulateMedia({ reducedMotion: enabled ? "reduce" : null }),
      },
    },
  },
});
