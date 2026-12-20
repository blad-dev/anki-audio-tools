import { defineConfig } from "vitest/config";

// ../tests/audible: the acoustic oracle of the audible e2e scenarios, with its own tests.
export default defineConfig({
  server: { fs: { allow: [".."] } },
  test: { environment: "jsdom", include: ["test/**/*.test.ts", "../tests/audible/**/*.test.ts"] },
});
