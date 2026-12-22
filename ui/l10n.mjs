// The pages' languages (F-UX-01): each has its own build, with its texts from the add-on's `locales/` in the place of
// the English ones that t`…` marks (src/shared/t.ts). Python picks the build (`runtime.web_url`).
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const folder = join(dirname(fileURLToPath(import.meta.url)), "..", "addon", "snappy_audio_editor", "locales");

export const LANGUAGES = readdirSync(folder).map((name) => name.replace(".json", ""));

export const catalog = (language) => JSON.parse(readFileSync(join(folder, `${language}.json`), "utf8"));

// Every t`…` of a source file: its text, with {0}, {1}… for its values, and where it is.
export function marked(source, path = "source.ts") {
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true);
  const found = [];
  const visit = (node) => {
    if (ts.isTaggedTemplateExpression(node) && node.tag.getText() === "t") {
      const { template } = node;
      const values = ts.isTemplateExpression(template) ? template.templateSpans : [];
      const text = (values.length ? template.head : template).text + values.map((span, index) => `{${index}}${span.literal.text}`).join("");
      found.push({ text, node, values: values.map((span) => span.expression) });
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return found;
}

const plain = (text) => text.replace(/[\\`]|\$\{/g, "\\$&").replaceAll("\n", "\\n");

// `source` with each marked text replaced by its translation, or by itself without its mark.
export function translate(source, texts, path) {
  const found = marked(source, path);
  const inside = (node) => {
    let code = "";
    let at = node.getStart();
    for (const inner of found.filter((each) => each.node.getStart() >= at && each.node.getEnd() <= node.getEnd())) {
      if (inner.node.getStart() < at) continue; // within one that is done
      code += source.slice(at, inner.node.getStart()) + replaced(inner);
      at = inner.node.getEnd();
    }
    return code + source.slice(at, node.getEnd());
  };
  const replaced = ({ text, values }) =>
    "`" +
    (texts[text] ?? text)
      .split("¦")[0]
      .split(/(\{\d+\})/)
      .map((part) => (/^\{\d+\}$/.test(part) ? "${" + inside(values[Number(part.slice(1, -1))]) + "}" : plain(part)))
      .join("") +
    "`";
  let code = "";
  let at = 0;
  for (const each of found) {
    if (each.node.getStart() < at) continue;
    code += source.slice(at, each.node.getStart()) + replaced(each);
    at = each.node.getEnd();
  }
  return code + source.slice(at);
}

export const l10n = (texts) => ({
  name: "l10n",
  setup(build) {
    build.onLoad({ filter: /[\\/]src[\\/].*\.ts$/ }, ({ path }) => ({
      contents: translate(readFileSync(path, "utf8"), texts, path),
      loader: "ts",
    }));
  },
});
