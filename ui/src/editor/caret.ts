// Anki leaves the input the caret is in as it is when the note changes, and its next key would save the text it
// shows: the old file would be back. So the file names are changed in there as well, around the caret.

interface CodeMirror {
  hasFocus(): boolean;
  getValue(): string;
  posFromIndex(index: number): unknown;
  replaceRange(text: string, from: unknown, to: unknown): void;
}

// As Python reads them: a name may have a ] itself, before its extension.
const SOUND = /\[sound:(?:(?:(?!\[sound:)[^])*\.(?:aac|flac|m4a|mp3|oga|ogg|opus|wav|webm)[\s.]*|[^\]]*)\]/gi;

/**
 * Every sound that differs from ``wanted``, last first; none if there are more or fewer: that text is another one. But a
 * single new one, with all others as they are, goes after the one before it.
 */
function outdated<T>(found: [string, T][], wanted: readonly string[]): [string, T, string][] {
  if (found.length > 0 && wanted.length === found.length + 1) {
    const added = [...found, null].findIndex((sound, index) => sound?.[0] !== wanted[index]);
    const before = found[added - 1];
    const same = found.slice(added).every(([name], index) => name === wanted[added + 1 + index]);
    return before && same ? [[before[0], before[1], `${before[0]} ${wanted[added]}`]] : [];
  }
  if (found.length !== wanted.length) return [];
  return found.flatMap(([old, at], index) => (old === wanted[index] ? [] : [[old, at, wanted[index]] as [string, T, string]])).reverse();
}

const sounds = <T>(text: string, at: (index: number) => T): [string, T][] => Array.from(text.matchAll(SOUND), (match) => [match[0], at(match.index)]);

/** Shows the sounds of the field's new ``html`` in the input of ``container`` that has the caret. */
export function showSounds(container: Element, html: string): void {
  if (!container.contains(document.activeElement)) return; // Anki shows the new text itself
  const source = container.querySelector<HTMLElement & { CodeMirror?: CodeMirror }>(".CodeMirror")?.CodeMirror;
  if (source?.hasFocus()) {
    for (const [old, index, name] of outdated(sounds(source.getValue(), Number), html.match(SOUND) ?? [])) {
      source.replaceRange(name, source.posFromIndex(index), source.posFromIndex(index + old.length));
    }
    return;
  }
  const editable = container.querySelector(".rich-text-editable")?.shadowRoot?.querySelector("anki-editable");
  if (!editable) return;
  const found: [string, [Text, number]][] = [];
  const walker = document.createTreeWalker(editable, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    const text = node;
    found.push(...sounds(text.data, (index): [Text, number] => [text, index]));
  }
  const text = new DOMParser().parseFromString(html, "text/html").body.textContent;
  for (const [old, [node, index], name] of outdated(found, text.match(SOUND) ?? [])) node.replaceData(index, old.length, name);
}
