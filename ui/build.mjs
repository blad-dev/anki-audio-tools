// Builds the web bundles into addon/snappy_audio_editor/web/ (SPEC §5.3), one set per language, and reports their sizes.
import { build } from "esbuild";
import { cpSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUAGES, catalog, l10n } from "./l10n.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const outdir = join(here, "..", "addon", "snappy_audio_editor", "web");
const bundles = { "editor-core": "src/editor/core.ts", "editor-lazy": "src/editor/lazy.ts", "editor-review": "src/editor/review.ts", "editor-svelte": "src/editor/svelte.ts", dialogs: "src/dialogs/host.ts" };
const test = { "editor-test": "src/editor/test-api.ts" };

// A class's private names get short ones (P12): those that stand nowhere but after "this.", so nothing else can mean them.
const sources = readdirSync(join(here, "src"), { recursive: true }).filter((path) => path.endsWith(".ts"));
const source = sources.map((path) => readFileSync(join(here, "src", path), "utf8")).join("\n");
const count = (pattern) => source.match(new RegExp(pattern, "g"))?.length ?? 0;
const PRIVATE = String.raw`\bprivate (?:readonly |async )*`;
const privates = [...new Set(Array.from(source.matchAll(new RegExp(`${PRIVATE}(\\w+)`, "g")), ([, name]) => name))].filter(
  (name) => count(`(?<![\\w$])${name}(?![\\w$])`) === count(`\\bthis\\.${name}(?![\\w$])`) + count(`${PRIVATE}${name}(?![\\w$])`),
);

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
    mangleProps: new RegExp(`^(${privates.join("|")})$`),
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
const LIMITS = { "editor-core": 40, "editor-lazy": 150 }; // KB, P12
for (const language of ["", ...LANGUAGES])
  for (const [name, limit] of Object.entries(LIMITS))
    if (size(language, `${name}.js`) > limit * 1024) throw new Error(`${language}/${name}.js is larger than ${limit} KB (P12)`);
