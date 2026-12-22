// Builds the web bundles into addon/snappy_audio_editor/web/ (SPEC §5.3) and reports their sizes.
import { build } from "esbuild";
import { cpSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const outdir = join(here, "..", "addon", "snappy_audio_editor", "web");
const bundles = { "editor-core": "src/editor/core.ts", "editor-lazy": "src/editor/lazy.ts", "editor-review": "src/editor/review.ts", "editor-test": "src/editor/test-api.ts", dialogs: "src/dialogs/host.ts" };

await build({
  entryPoints: Object.fromEntries(Object.entries(bundles).map(([name, path]) => [name, join(here, path)])),
  bundle: true,
  minify: true,
  format: "iife",
  target: "chrome90",
  outdir,
  legalComments: "none",
  logLevel: "warning",
});
cpSync(join(here, "assets"), outdir, { recursive: true }); // the Settings window's pictures
for (const name of Object.keys(bundles)) {
  console.log(`${name}.js ${statSync(join(outdir, `${name}.js`)).size} bytes`);
}
