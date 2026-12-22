// Marks a text the user sees: t`Volume ${db} dB`. The build puts each language's text in its place (l10n.mjs), so the
// pages carry one language and look nothing up. A text that needs two translations names which one is meant after a ¦.
// Without the build, as in the tests, it is the English text.
export function t(parts: TemplateStringsArray, ...values: unknown[]): string {
  return parts.reduce((text, part, index) => text + String(values[index - 1]) + part).split("¦")[0];
}
