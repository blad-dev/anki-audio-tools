// Builds the web bundles into addon/snappy_audio_editor/web/ (SPEC §5.3), one set per language, and reports their sizes.
import { build } from "esbuild";
import { cpSync, rmSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUAGES, catalog, l10n } from "./l10n.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const outdir = join(here, "..", "addon", "snappy_audio_editor", "web");
const bundles = { "editor-core": "src/editor/core.ts", "editor-lazy": "src/editor/lazy.ts", "editor-review": "src/editor/review.ts", "editor-svelte": "src/editor/svelte.ts", dialogs: "src/dialogs/host.ts" };
const test = { "editor-test": "src/editor/test-api.ts" };

const bundle = (entries, folder, texts) =>
  build({
    entryPoints: Object.fromEntries(Object.entries(entries).map(([name, path]) => [name, join(here, path)])),
    bundle: true,
    minify: true,
    format: "iife",
    target: "chrome90",
    charset: "utf8",
    outdir: folder,
    legalComments: "none",
    logLevel: "warning",
    plugins: [l10n(texts)],
  });

rmSync(outdir, { recursive: true, force: true }); // what is not built any more must not reach a release
await Promise.all([
  bundle({ ...bundles, ...test }, outdir, {}),
  ...LANGUAGES.map((language) => bundle(bundles, join(outdir, language), catalog(language))),
]);
cpSync(join(here, "assets"), outdir, { recursive: true }); // the Settings window's pictures
const size = (...path) => statSync(join(outdir, ...path)).size;
for (const name of Object.keys({ ...bundles, ...test })) console.log(`${name}.js ${size(`${name}.js`)} bytes`);
for (const language of LANGUAGES) console.log(`${language}: ${Object.keys(bundles).map((name) => size(language, `${name}.js`)).join(", ")} bytes`);
