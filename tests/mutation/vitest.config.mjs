// The UI's tests as Stryker runs them (scripts/mutants.py puts this file beside Stryker's copies of ui/). l10n.test.mjs
// reads the sources' texts, which Stryker rewrites; graph and core tests take the longest, so the limit is generous.
export default {
  test: { testTimeout: 60_000, environment: "jsdom", include: ["test/**/*.test.ts"] },
};
