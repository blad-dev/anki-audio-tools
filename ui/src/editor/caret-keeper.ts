// The caret of Anki's new editor, which puts it at the field's end whenever it reads the note anew.

const isText = (node: Node | null): node is Text => node instanceof Text;
// What is typed is often a text node of its own, which the field read anew no longer has: neighbours count as one.
const units = (parent: Node): Node[] => Array.from(parent.childNodes).filter((node) => !(isText(node) && isText(node.previousSibling)));

function unitOf(node: Node): number {
  let first = node;
  while (isText(first) && isText(first.previousSibling)) first = first.previousSibling;
  return units(node.parentNode!).indexOf(first as ChildNode);
}

/** Where ``at`` in ``text`` is ``now``, when another part of it has changed. */
function shifted(text: string, at: number, now: string): number | null {
  if (now.startsWith(text.slice(0, at))) return at;
  return now.endsWith(text.slice(at)) ? now.length - (text.length - at) : null;
}

type Spot = [node: Node, offset: number];

/** Where a spot is, in words that hold for the field read anew, also with another sound's name beside it. */
function describe(root: Node, [node, offset]: Spot): () => Spot | null {
  const text = isText(node) ? node.wholeText : null;
  if (isText(node)) {
    for (let before = node.previousSibling; isText(before); before = before.previousSibling) offset += before.length;
  } else {
    const child = node.childNodes[offset];
    offset = child ? unitOf(child) : units(node).length;
  }
  const path: number[] = [];
  for (let each = node; each !== root; each = each.parentNode!) path.unshift(unitOf(each));
  return () => {
    let now: Node | undefined = root;
    for (const index of path) now = now && units(now)[index];
    if (!now || isText(now) !== (text !== null)) return null;
    if (text === null || !isText(now)) {
      const child = units(now)[offset];
      return [now, child ? Array.from(now.childNodes).indexOf(child as ChildNode) : now.childNodes.length];
    }
    let at = shifted(text, offset, now.wholeText);
    if (at === null) return null;
    let part: Text = now;
    while (at > part.length && isText(part.nextSibling)) {
      at -= part.length;
      part = part.nextSibling;
    }
    return at > part.length ? null : [part, at];
  };
}

/** CodeMirror, the HTML view of a field, as far as we need it. */
interface HtmlView {
  getValue(): string;
  getCursor(): object;
  setCursor(at: object): void;
  indexFromPos(at: object): number;
  posFromIndex(index: number): object;
}

export type Back = (evenIfElsewhere: boolean) => void;

/** Takes the caret, or what is selected, back to where it is now, in the field that has it: null when none has. */
export function keepCaret(): Back | null {
  const host = document.activeElement as HTMLElement | null;
  const inner = (host?.shadowRoot?.activeElement ?? host) as HTMLElement | null; // what can take the focus
  const may = (evenIfElsewhere: boolean): boolean => {
    if (evenIfElsewhere && document.activeElement !== host) inner!.focus({ preventScroll: true });
    return document.activeElement === host;
  };
  const html = host?.closest<HTMLElement & { CodeMirror: HtmlView }>(".CodeMirror")?.CodeMirror;
  if (html) {
    const [text, at] = [html.getValue(), html.indexFromPos(html.getCursor())];
    return (evenIfElsewhere) => {
      const now = shifted(text, at, html.getValue());
      if (may(evenIfElsewhere) && now !== null) html.setCursor(html.posFromIndex(now));
    };
  }
  const shadow = host?.shadowRoot as (ShadowRoot & { getSelection?: () => Selection | null }) | null | undefined;
  const root = shadow?.querySelector("anki-editable");
  const { anchorNode, anchorOffset = 0, focusNode, focusOffset = 0 } = shadow?.getSelection?.() ?? {};
  if (!root || !anchorNode || !focusNode || !root.contains(anchorNode) || !root.contains(focusNode)) return null;
  const anchor = describe(root, [anchorNode, anchorOffset]);
  const focus = describe(root, [focusNode, focusOffset]);
  return (evenIfElsewhere) => {
    if (!may(evenIfElsewhere)) return;
    const [from, to] = [anchor(), focus()];
    if (from && to) shadow!.getSelection!()?.setBaseAndExtent(...from, ...to);
  };
}

/** Takes the caret, or at least the focus, back to where it is now. */
export function keepPlace(): () => void {
  const caret = keepCaret();
  if (caret) return () => caret(true);
  const node = document.activeElement as HTMLElement | null;
  return () => (node === document.body ? (document.activeElement as HTMLElement | null)?.blur() : node?.focus({ preventScroll: true }));
}
