import { defineConfig } from "vitest/config";

// ../tests/audible: the acoustic oracle of the audible e2e scenarios, with its own tests.
export default defineConfig({
  server: { fs: { allow: [".."] } },
  // The oracle works through whole recordings: seconds each on CI's slowest machine.
  test: { testTimeout: 60_000, environment: "jsdom", include: ["test/**/*.test.{ts,mjs}", "../tests/audible/**/*.test.ts"] },
});
