import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

// Unit and component tests run in jsdom against the same `@` alias the app
// uses. They never talk to a real backend: each test mocks `@/services/api`,
// so a green run proves UI behaviour, not server behaviour (that is covered by
// the backend suite and the documented live browser run).
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    restoreMocks: true,
    clearMocks: true,
    // The component suite drives real user-event interactions across many
    // files in parallel. CI machines are slower than a developer laptop, so
    // allow a generous per-test budget rather than weakening assertions.
    testTimeout: 15000,
    hookTimeout: 15000,
  },
});
