// The languages (F-UX-01): the build's translating, and catalogs that have every text the add-on shows.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import { LANGUAGES, catalog, marked, translate } from "../l10n.mjs";
import { t } from "../src/shared/t";

const ADDON = join(import.meta.dirname, "..", "..", "addon", "snappy_audio_editor");
const SRC = join(import.meta.dirname, "..", "src");
const values = (text) => [...new Set(text.match(/\{\d+\}/g) ?? [])].sort();

function pageTexts() {
  const texts = new Set();
  for (const name of readdirSync(SRC, { recursive: true, encoding: "utf8" }).filter((path) => path.endsWith(".ts"))) {
    for (const { text } of marked(readFileSync(join(SRC, name), "utf8"), name)) texts.add(text);
  }
  return texts;
}

function pythonTexts() {
  const texts = new Set();
  for (const name of readdirSync(ADDON).filter((path) => path.endsWith(".py") && path !== "l10n.py")) {
    const source = readFileSync(join(ADDON, name), "utf8");
    const calls = [...source.matchAll(/\btr\(\s*("(?:[^"\\]|\\.)*")/g)];
    expect(calls.length, `${name}: tr() needs a text in "…" of one piece`).toBe([...source.matchAll(/\btr\(/g)].length);
    for (const [, text] of calls) texts.add(JSON.parse(text));
  }
  return texts;
}

const pythonCatalog = (language) => JSON.parse(readFileSync(join(ADDON, "locales", `${language}.json`), "utf8"));

test.each([
  ["page", pageTexts, catalog],
  ["Python", pythonTexts, pythonCatalog],
])("each %s catalog has every text that is shown, with its values, and no other", (_name, shown, catalogOf) => {
  const texts = shown();
  expect(LANGUAGES).toEqual(["de", "ja", "ru", "vi", "zh_CN", "zh_TW"]);
  for (const language of LANGUAGES) {
    const found = catalogOf(language);
    expect(Object.keys(found).filter((text) => !texts.has(text)), `${language}: not shown any more`).toEqual([]);
    expect([...texts].filter((text) => !found[text]), `${language}: not translated`).toEqual([]);
    expect([...texts].filter((text) => values(text).join() !== values(found[text]).join()), `${language}: other values`).toEqual([]);
  }
});

describe("translate", () => {
  const evaluated = (source, texts, name = "x") =>
    new Function(name, `return ${translate(source, texts)}`)(name === "x" ? 5 : undefined);

  test("puts the text in, its values where the language wants them", () => {
    expect(evaluated("t`${x} of ${x + 1}`", { "{0} of {1}": "{1} / {0}" })).toBe("6 / 5");
  });

  test("a text within another's value is translated too", () => {
    const texts = { "Saved {0}": "{0} gespeichert", nothing: "nichts" };
    expect(evaluated("t`Saved ${x ? t`nothing` : 1}` + t`nothing`", texts)).toBe("nichts gespeichertnichts");
  });

  test("signs that code would read are only text", () => {
    expect(evaluated("t`a`", { a: "`${x}`\\\n'" })).toBe("`${x}`\\\n'");
  });

  test("without a translation the English text stays, without its hint", () => {
    expect(evaluated("t`Normal¦recording`", {})).toBe("Normal");
    expect(t`Normal¦recording`).toBe("Normal");
    expect(t`${1} of ${2}`).toBe("1 of 2");
  });

  test("other code stays as it is", () => {
    const source = "const at = `a ${1}`; // t`x`\nconst s = 't`x`';";
    expect(translate(source, { x: "y" })).toBe(source);
  });
});
