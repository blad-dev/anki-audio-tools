// The editor runtime as the page sees it: mount, toolbar, Play, edits and status (SPEC §5.3).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_QUICK, unnamed, withDefaults } from "./defaults";
import type { FieldControls, MenuHost } from "../src/editor/shared";

import type { MountData, ToolbarButton } from "../src/shared/contracts";

type Runtime = { mount(data: MountData): void; receive(event: unknown): void; key(command: string): void; quiet(): void };
declare global {
  interface Window {
    __snappy?: Runtime;
    __snappyQ?: MountData[];
    __snappyTest?: unknown;
    pycmd?: (message: string) => void;
  }
}

function fieldsPage(count: number): void {
  document.body.innerHTML = `<div class="fields">${Array.from(
    { length: count },
    (_, index) => `<div class="field-container" data-index="${index}"><div class="field">f${index}</div></div>`,
  ).join("")}</div>`;
}

// What the runtime of the test before listens to on the document: jsdom keeps the document, a page would not.
const listening: Parameters<Document["removeEventListener"]>[] = [];
const listen = document.addEventListener.bind(document);
document.addEventListener = (...added: Parameters<Document["addEventListener"]>) => {
  listening.push(added);
  listen(...added);
};

// ``lazy``: the menus (editor-lazy.js) are already on the page, as after their first use.
async function loadRuntime(lazy = true): Promise<Runtime> {
  for (const args of listening.splice(0)) document.removeEventListener(...args);
  vi.resetModules();
  delete window.__snappy;
  delete (window as { __snappyLazy?: unknown }).__snappyLazy;
  document.head.querySelectorAll("script").forEach((node) => node.remove());
  if (lazy) await import("../src/editor/lazy");
  await import("../src/editor/test-api");
  await import("../src/editor/core");
  return withDefaults((window as Window).__snappy as Runtime);
}

function controls(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>(".sae-controls"));
}

function button(ord: number, command: string): HTMLButtonElement {
  return document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-command="${command}"]`)!;
}

/** The tooltip of a button, once the pointer has reached its toolbar (the texts are in editor-lazy.js). */
function titleOf(node: HTMLElement): string {
  // Not on the button itself: a hovered one lends its title to the tooltip.
  node.closest(".sae-controls")!.dispatchEvent(new Event("pointerover", { bubbles: true }));
  return node.title;
}

function status(ord: number): HTMLElement {
  return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-status`)!;
}

// The status text without what follows it: a Help link, Convert to MP3.
function message(ord: number): string {
  return status(ord).firstChild?.textContent ?? "";
}

let sent: string[];

beforeEach(() => {
  sent = [];
  window.pycmd = (message: string) => sent.push(unnamed(message));
  delete window.__snappyQ;
  delete (window as unknown as { __snappyE?: unknown }).__snappyE;
  delete window.__snappyTest;
  fieldsPage(3);
  // A loaded clip, as Anki's media server gives one; jsdom alone never loads media.
  vi.spyOn(window.HTMLMediaElement.prototype, "readyState", "get").mockReturnValue(4);
});

describe("mounting", () => {
  it("puts one toolbar with Play, the edits and a status line after each audio field", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 2, files: ["c b.mp3"] }] });
    expect(controls().map((node) => [node.dataset.saeOrd, node.dataset.saeSource])).toEqual([
      ["0", "a.mp3"],
      ["2", "c b.mp3"],
    ]);
    const first = controls()[0];
    expect(first.previousElementSibling?.getAttribute("data-index")).toBe("0");
    expect(first.getAttribute("role")).toBe("toolbar");
    expect(Array.from(first.querySelectorAll("[data-sae-command]")).map((node) => [node.getAttribute("data-sae-command"), node.textContent])).toEqual([
      ["play", "Play"],
      ["graph", "Graph"],
      ["show-file", "Folder"],
      ["share", "Share"],
      ["copy-file", "Copy to field"],
      ["preset", "Preset"],
      ["denoise", "Denoise"],
      ["remove-pauses", "Shorten Pauses"],
      ["slower", "Slower"],
      ["faster", "Faster"],
      ["volume-down", "Volume -"],
      ["volume-up", "Volume +"],
      ["loudness", "Same Loudness"],
      ["chorusing-back", "Back"],
      ["chorusing-forward", "Forward"],
      ["record-voice", "Record"],
      ["play-recording", "Play yours"],
      ["share-recording", "Share yours"],
      ["show-recording-file", "Show yours"],
      ["pitch-hum", "Pitch Hum"],
      ["convert", "Convert"],
      ["reduce-size", "Compress Audio"],
      ["undo", "Undo"],
      ["redo", "Redo"],
      ["settings", "Settings"],
    ]);
    expect(titleOf(button(0, "slower"))).toBe("Create a new file with slower audio");
    expect(titleOf(button(0, "faster"))).toBe("Create a new file with faster audio");
    expect(titleOf(button(0, "volume-down"))).toBe("Create a new file with quieter audio");
    expect(titleOf(button(0, "volume-up"))).toBe("Create a new file with louder audio");
    expect(status(0).getAttribute("role")).toBe("status");
  });

  it("mounts the moment Anki's fields appear, in the same mutation callback", async () => {
    document.body.innerHTML = "";
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 1, files: ["b.mp3"] }] });
    expect(controls()).toHaveLength(0);
    let seenWithFields = -1;
    new MutationObserver(() => {
      if (document.querySelector(".field-container") && seenWithFields < 0) seenWithFields = controls().length;
    }).observe(document.body, { childList: true, subtree: true });
    fieldsPage(2);
    await Promise.resolve();
    expect(controls().map((node) => node.dataset.saeOrd)).toEqual(["1"]);
  });

  it("a newer note replaces the older note's controls, so only the current note has any", async () => {
    const runtime = await loadRuntime();
    for (let index = 0; index < 8; index += 1) {
      runtime.mount({ note: `n${index}`, fields: [{ ord: 0, files: [`clip${index}.mp3`] }] });
    }
    expect(controls().map((node) => node.dataset.saeSource)).toEqual(["clip7.mp3"]);
    runtime.mount({ note: "plain", fields: [] });
    expect(controls()).toHaveLength(0);
  });

  // P1: laying out a new toolbar on every switch froze the page past the limit; a kept one only changes state.
  it("keeps a field's toolbar across notes while its field stays, reset to exactly what a new one shows", async () => {
    const runtime = await loadRuntime();
    const toolbar: ToolbarButton[] = [
      { command: "play", mode: "icon" },
      { command: "faster", mode: "text" },
      { command: "undo", mode: "icon" },
    ];
    runtime.mount({ note: "z", fields: [{ ord: 0, files: ["z.mp3"] }], toolbar } as MountData);
    const fresh = controls()[0].outerHTML;
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }], toolbar } as MountData);
    const kept = controls()[0];
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["x.mp3"], redo: [] });
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "boom", code: "AQE-AUDIO-001", title: "t" });
    button(0, "faster").click();
    document.querySelector<HTMLButtonElement>('[data-sae-menu="undo"]')?.click();
    expect(kept.outerHTML).not.toBe(fresh);
    runtime.mount({ note: "z", fields: [{ ord: 0, files: ["z.mp3"] }], toolbar } as MountData);
    expect(controls()).toEqual([kept]);
    expect(kept.outerHTML).toBe(fresh);
    button(0, "faster").click();
    expect(sent[sent.length - 1]).toContain('"note":"z"');
  });

  // P1: every write to a kept toolbar dirties its style, even one that sets what is already there.
  it("a kept toolbar is written only where the next note differs (P1)", async () => {
    const painted = (): Promise<void> => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["x.mp3"], redo: [] });
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["b.mp3"] }] });
    await painted();
    const writes: string[] = [];
    const observer = new MutationObserver((records) => {
      for (const record of records) writes.push(`${record.type}:${record.attributeName ?? ""}`);
    });
    observer.observe(document.body, { subtree: true, attributes: true, childList: true, characterData: true });
    runtime.mount({ note: "n3", fields: [{ ord: 0, files: ["c.mp3"] }] });
    await painted();
    writes.push(...observer.takeRecords().map((record) => `${record.type}:${record.attributeName ?? ""}`));
    observer.disconnect();
    expect(writes).toEqual(["attributes:data-sae-source"]);
  });

  it("builds a new toolbar when Anki rebuilt the fields, moved one, or the toolbar changed", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n0", fields: [{ ord: 0, files: ["a.mp3"] }] });
    const gone = controls()[0];
    fieldsPage(3);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }] });
    expect(controls()[0]).not.toBe(gone);
    const [first, second] = controls();
    const moved = document.querySelector('.field-container[data-index="1"]') as HTMLElement;
    document.querySelector(".fields")?.append(moved);
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }] });
    expect(controls()[0]).toBe(first);
    expect(controls()[1]).not.toBe(second);
    expect(second.isConnected).toBe(false);
    expect(controls()[1].previousElementSibling).toBe(moved);
    runtime.mount({ note: "n3", fields: [{ ord: 0, files: ["a.mp3"] }], toolbar: [{ command: "play", mode: "icon" }] } as MountData);
    expect(controls()).toHaveLength(1);
    expect(controls()[0]).not.toBe(first);
    runtime.mount({ note: "n4", fields: [{ ord: 2, files: ["c.mp3"] }] });
    expect(controls().map((node) => node.dataset.saeOrd)).toEqual(["2"]);
  });

  it("mounts notes queued by the bootstrap before the script loaded", async () => {
    window.__snappyQ = [
      { note: "old", fields: [{ ord: 0, files: ["old.mp3"] }] },
      { note: "new", fields: [{ ord: 1, files: ["new.mp3"] }], quick: DEFAULT_QUICK, test: true },
    ];
    await loadRuntime();
    expect(controls().map((node) => node.dataset.saeSource)).toEqual(["new.mp3"]);
    expect(window.__snappyQ).toEqual([]);
    expect((window.__snappyTest as { loadMs: number }).loadMs).toBeGreaterThan(0);
  });

  it("exposes the test API only when the harness asks for it", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n", fields: [{ ord: 0, files: ["a.mp3"] }] });
    expect(window.__snappyTest).toBeUndefined();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["a.mp3"] }], test: true });
    expect(window.__snappyTest).toBeDefined();
  });
});

describe("Edits", () => {
  it.each(["slower", "faster", "volume-down", "volume-up"])("%s sends its edit command", async (op) => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    button(0, op).click();
    const value = op === "slower" || op === "faster" ? 1.5 : 15;
    expect(sent.map((message) => JSON.parse(message.slice("snappy:".length)))).toEqual([{ cmd: "edit", note: "n1", ord: 0, file: 0, op, value }]);
    expect(button(0, op).disabled).toBe(true);
  });

  it("shows the engine's command in the status and its tooltip while processing", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    button(0, "slower").click();
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "processing", text: "Processing with ffmpeg: ffmpeg -i a.mp3", title: "ffmpeg -i a.mp3" });
    expect(status(0).textContent).toBe("Processing with ffmpeg: ffmpeg -i a.mp3");
    expect(status(0).title).toBe("ffmpeg -i a.mp3");
    expect(button(0, "slower").disabled).toBe(true);
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a__aqe_1.mp3", html: "[sound:a__aqe_1.mp3]", text: "Decreased speed to x1.5." });
    expect(status(0).title).toBe("");
  });

  it("disables the toolbar, shows Processing... and sends one edit command", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    button(0, "faster").click();
    expect(sent.map((message) => JSON.parse(message.slice("snappy:".length)))).toEqual([
      { cmd: "edit", note: "n1", ord: 0, file: 0, op: "faster", value: 1.5 },
    ]);
    expect(sent[0].startsWith("snappy:")).toBe(true);
    expect(button(0, "faster").disabled).toBe(true);
    expect(button(0, "play").disabled).toBe(true);
    expect(status(0).textContent).toBe("Processing...");
    expect(status(0).dataset.kind).toBe("processing");
    button(0, "faster").click();
    expect(sent).toHaveLength(1);
  });

  it("shows the new file, re-enables the toolbar and plays the new source next", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a__aqe_1.mp3", html: "x [sound:a__aqe_1.mp3]", text: "Increased speed to x1.5." });
    expect(controls()[0].dataset.saeSource).toBe("a__aqe_1.mp3");
    expect(button(0, "faster").disabled).toBe(false);
    expect(status(0).textContent).toBe("Increased speed to x1.5.");
    expect(status(0).dataset.kind).toBe("info");
  });

  it("shows coded errors and ignores events for another note", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    button(0, "faster").click();
    runtime.receive({ type: "status", note: "stale", ord: 0, kind: "error", text: "old" });
    expect(status(0).textContent).toBe("Processing...");
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Audio processing failed.", code: "AQE-AUDIO-001" });
    expect(message(0)).toBe("AQE-AUDIO-001: Audio processing failed.");
    expect(status(0).dataset.kind).toBe("error");
    expect(button(0, "faster").disabled).toBe(false);
  });

  it.each([
    ["AQE-AUDIO-001", "https://ganqqwerty.github.io/anki-audio-tools/errors/AQE-AUDIO-001/"],
    ["AQE-SHARE-001", undefined], // no page explains it
    [undefined, undefined],
  ])("an error with the code %s links to its help page, if there is one (F-STA-01)", async (code, page) => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "It failed.", code });
    const link = status(0).querySelector("a");
    expect([link?.textContent, link?.href]).toEqual([page && "Help", page]);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Better." });
    expect(status(0).innerHTML).toBe("Better.");
  });
});

describe("Undo and redo", () => {
  function commands(): unknown[] {
    return sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  }

  function toggle(ord: number, direction: string): HTMLButtonElement {
    return document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="${direction}"]`)!;
  }

  function items(ord: number, direction: string): HTMLButtonElement[] {
    return Array.from(
      document.querySelectorAll<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-history="${direction}"]`),
    );
  }

  async function mounted(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }] });
    return runtime;
  }

  it("start disabled, next to a history menu toggle", async () => {
    await mounted();
    expect(button(0, "undo").disabled).toBe(true);
    expect(button(0, "redo").disabled).toBe(true);
    expect(toggle(0, "undo").getAttribute("aria-label")).toBe("Undo history");
    expect(toggle(0, "undo").getAttribute("aria-haspopup")).toBe("menu");
    expect(toggle(0, "undo").getAttribute("aria-expanded")).toBe("false");
    expect(toggle(0, "redo").getAttribute("aria-label")).toBe("Redo history");
  });

  it("stay disabled when an operation ends without a new file", async () => {
    const runtime = await mounted();
    button(0, "faster").click();
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Broken." });
    for (const ord of [0, 1]) expect([button(ord, "undo").disabled, button(ord, "redo").disabled]).toEqual([true, true]);
  });

  it("follow the field's history events, and ignore other notes' and fields'", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Previous edit"], redo: [] });
    runtime.receive({ type: "history", note: "old", ord: 1, file: 0, undo: ["x"], redo: ["y"] });
    expect(button(0, "undo").disabled).toBe(false);
    expect(titleOf(button(0, "undo"))).toBe("Undo the last action and restore the previous file");
    expect(button(0, "redo").disabled).toBe(true);
    expect(button(1, "undo").disabled).toBe(true);
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: [], redo: ["Increased speed to x1.5."] });
    expect(button(0, "undo").disabled).toBe(true);
    expect(button(0, "redo").disabled).toBe(false);
    expect(titleOf(button(0, "redo"))).toBe("Redo the last undone action and restore the next file");
  });

  it("send one step and wait for Python like an edit", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Previous edit"], redo: [] });
    button(0, "undo").click();
    expect(commands()).toEqual([{ cmd: "history", note: "n1", ord: 0, file: 0, direction: "undo", steps: 1 }]);
    expect(button(0, "faster").disabled).toBe(true);
    expect(toggle(0, "undo").disabled).toBe(true);
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: [], redo: ["Increased speed to x1.5."] });
    expect(button(0, "redo").disabled).toBe(true);
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a.mp3", html: "[sound:a.mp3]", text: "Undid: Original audio." });
    expect(status(0).textContent).toBe("Undid: Original audio.");
    expect(button(0, "faster").disabled).toBe(false);
    expect(button(0, "undo").disabled).toBe(true);
    expect(button(0, "redo").disabled).toBe(false);
  });

  it("list the history newest first and jump several steps from the menu", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Increased volume by 15 dB.", "Increased speed to x1.5."], redo: [] });
    toggle(0, "undo").click();
    const menu = document.querySelector<HTMLElement>('.sae-controls[data-sae-ord="0"] [role="menu"]')!;
    expect(menu.getAttribute("aria-label")).toBe("Undo history");
    expect(toggle(0, "undo").getAttribute("aria-expanded")).toBe("true");
    expect(items(0, "undo").map((node) => [node.textContent, node.dataset.saeSteps, node.getAttribute("role")])).toEqual([
      ["Increased volume by 15 dB.", "1", "menuitem"],
      ["Increased speed to x1.5.", "2", "menuitem"],
    ]);
    items(0, "undo")[1].click();
    expect(commands()).toEqual([{ cmd: "history", note: "n1", ord: 0, file: 0, direction: "undo", steps: 2 }]);
    expect(items(0, "undo")).toHaveLength(0);
    expect(toggle(0, "undo").getAttribute("aria-expanded")).toBe("false");
  });

  it("refresh an open menu when the history arrives later", async () => {
    const runtime = await mounted();
    toggle(0, "undo").click();
    expect(items(0, "undo")).toHaveLength(0);
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Decreased speed to x1.5."], redo: [] });
    expect(items(0, "undo").map((node) => node.textContent)).toEqual(["Decreased speed to x1.5."]);
  });

  it("keep a history that arrives before the script or the field, and apply it when the field mounts", async () => {
    document.body.innerHTML = "";
    window.__snappyQ = [{ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] }];
    (window as unknown as { __snappyE: unknown[] }).__snappyE = [
      { type: "history", note: "n1", ord: 0, file: 0, undo: ["Increased speed to x1.5."], redo: [] },
      { type: "history", note: "old", ord: 0, file: 0, undo: ["stale"], redo: [] },
    ];
    await loadRuntime();
    expect((window as unknown as { __snappyE: unknown[] }).__snappyE).toEqual([]);
    fieldsPage(1);
    await Promise.resolve();
    expect(button(0, "undo").disabled).toBe(false);
    toggle(0, "undo").click();
    expect(items(0, "undo").map((node) => node.textContent)).toEqual(["Increased speed to x1.5."]);
  });

  it("close the menu on Escape, on a second toggle click and on a click elsewhere", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["a", "b"], redo: ["c"] });
    toggle(0, "undo").click();
    expect(document.activeElement).toBe(items(0, "undo")[0]);
    items(0, "undo")[0].dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
    expect(document.activeElement).toBe(items(0, "undo")[1]);
    items(0, "undo")[1].dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(items(0, "undo")).toHaveLength(0);
    expect(document.activeElement).toBe(toggle(0, "undo"));
    toggle(0, "undo").click();
    toggle(0, "undo").click();
    expect(items(0, "undo")).toHaveLength(0);
    toggle(0, "redo").click();
    expect(items(0, "redo").map((node) => node.textContent)).toEqual(["c"]);
    document.querySelector<HTMLElement>(".field")!.click();
    expect(items(0, "redo")).toHaveLength(0);
    expect(sent).toEqual([]);
  });
});

describe("One operation at a time (F-OPS-22)", () => {
  function allButtons(): HTMLButtonElement[] {
    return Array.from(document.querySelectorAll<HTMLButtonElement>(".sae-controls button:not(.sae-help)"));
  }

  async function threeFields(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [0, 1, 2].map((ord) => ({ ord, files: [`${ord}.mp3`] })) });
    return runtime;
  }

  it("an edit in one field locks every field's controls, marked busy, and other clicks send nothing", async () => {
    const runtime = await threeFields();
    button(0, "faster").click();
    expect(allButtons().every((node) => node.disabled)).toBe(true);
    expect(controls().map((node) => node.dataset.busy)).toEqual(["true", "true", "true"]);
    button(1, "faster").click();
    button(2, "volume-up").click();
    expect(sent).toHaveLength(1);
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "0b.mp3", html: "[sound:0b.mp3]", text: "Increased speed to x1.5." });
    expect([0, 1, 2].map((ord) => [button(ord, "play").disabled, button(ord, "faster").disabled])).toEqual([
      [false, false],
      [false, false],
      [false, false],
    ]);
    expect(controls().map((node) => node.dataset.busy)).toEqual([undefined, undefined, undefined]);
  });

  it("only the busy field's own result or final status ends the lock", async () => {
    const runtime = await threeFields();
    button(0, "faster").click();
    runtime.receive({ type: "status", note: "n1", ord: 1, kind: "info", text: "Nothing to undo yet." });
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "processing", text: "Still processing. Please wait." });
    expect(button(2, "volume-up").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Audio processing failed.", code: "AQE-AUDIO-001" });
    expect(button(2, "volume-up").disabled).toBe(false);
  });

  it("history that arrives for another field while locked shows once the lock ends", async () => {
    const runtime = await threeFields();
    button(0, "faster").click();
    runtime.receive({ type: "history", note: "n1", ord: 1, file: 0, undo: ["Previous edit"], redo: [] });
    expect(button(1, "undo").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "failed" });
    expect(button(1, "undo").disabled).toBe(false);
    expect(button(1, "redo").disabled).toBe(true);
  });
});

describe("Play", () => {
  function fakeAudio() {
    const calls: string[] = [];
    const proto = window.HTMLMediaElement.prototype;
    let paused = true;
    vi.spyOn(proto, "play").mockImplementation(function (this: HTMLMediaElement) {
      calls.push(`play ${this.getAttribute("src")}`);
      paused = false;
      return Promise.resolve();
    });
    vi.spyOn(proto, "pause").mockImplementation(() => {
      calls.push("pause");
      paused = true;
    });
    vi.spyOn(proto, "paused", "get").mockImplementation(() => paused);
    return calls;
  }

  it("prepares the audio element when the pointer enters, so the click only plays", async () => {
    const calls = fakeAudio();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a b/ü.mp3"] }] });
    expect(document.querySelector("audio")).toBeNull();
    controls()[0].dispatchEvent(new window.MouseEvent("pointerover", { bubbles: true }));
    const audio = document.querySelector("audio")!;
    expect(audio.getAttribute("src")).toBe("a%20b/%C3%BC.mp3");
    expect(audio.preload).toBe("auto");
    button(0, "play").click();
    button(0, "play").click();
    expect(calls).toEqual(["play a%20b/%C3%BC.mp3", "pause"]);
  });

  it("plays the edited file after an edit, and Play then pauses it", async () => {
    const calls = fakeAudio();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "new.mp3", html: "[sound:new.mp3]" });
    button(0, "play").click();
    expect(calls).toEqual(["play new.mp3", "pause"]);
  });

  it("an edit stops every field's playback", async () => {
    const calls = fakeAudio();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }] });
    button(1, "play").click();
    button(0, "faster").click();
    expect(calls).toEqual(["play b.mp3", "pause"]);
  });
});

describe("Playback (F-PLY-01..03, F-TB-06)", () => {
  type Playback = { state: string; repeat: boolean; pause: number; label: string; src: string | null };
  const api = () => (window as unknown as { __snappyTest: { playback(ord: number): Playback } }).__snappyTest;

  function fakeAudio() {
    const calls: string[] = [];
    let time = 0;
    let seeks = 0;
    const proto = window.HTMLMediaElement.prototype;
    const paused = new WeakMap<HTMLMediaElement, boolean>();
    vi.spyOn(proto, "play").mockImplementation(function (this: HTMLMediaElement) {
      calls.push(`play ${this.getAttribute("src")} at ${this.currentTime}`);
      paused.set(this, false);
      return Promise.resolve();
    });
    vi.spyOn(proto, "pause").mockImplementation(function (this: HTMLMediaElement) {
      paused.set(this, true);
    });
    const loaded = new WeakMap<HTMLMediaElement, string | null>();
    vi.spyOn(proto, "load").mockImplementation(function (this: HTMLMediaElement) {
      const src = this.getAttribute("src");
      if (loaded.get(this) === src) calls.push(`load ${src}`); // a reload of the same source
      loaded.set(this, src);
      time = 0;
    });
    vi.spyOn(proto, "paused", "get").mockImplementation(function (this: HTMLMediaElement) {
      return paused.get(this) ?? true;
    });
    vi.spyOn(proto, "currentTime", "get").mockImplementation(() => time);
    vi.spyOn(proto, "currentTime", "set").mockImplementation((value: number) => {
      seeks += 1;
      time = value;
    });
    return { calls, setTime: (value: number) => (time = value), seeks: () => seeks };
  }

  function audio(ord: number): HTMLAudioElement {
    return document.querySelector<HTMLAudioElement>(`.sae-controls[data-sae-ord="${ord}"] audio`)!;
  }

  function playMenu(ord: number): HTMLElement {
    document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="play"]`)!.click();
    return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-menu`)!;
  }

  it("a shortcut plays from the beginning again: what plays, before the field one types in (SPEC C58)", async () => {
    const { calls, setTime } = fakeAudio();
    const runtime = await mounted(false);
    button(1, "play").click();
    setTime(0.6);
    runtime.key("play-from-start");
    expect(calls).toEqual(["play b.mp3 at 0", "play b.mp3 at 0"]);
    button(1, "play").click();
    expect(api().playback(1).state).toBe("paused");
    setTime(0.6);
    runtime.key("play-from-start");
    expect(calls[calls.length - 1]).toBe("play b.mp3 at 0");
    audio(1).dispatchEvent(new Event("ended"));
    runtime.key("play-from-start");
    expect(calls[calls.length - 1]).toBe("play a.mp3 at 0"); // nothing plays: the first field, as for the other keys
    button(1, "faster").click();
    const before = calls.length;
    runtime.key("play-from-start");
    expect(calls).toHaveLength(before); // not during an edit
  });

  describe("a card was opened (SPEC C57)", () => {
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    const open = (runtime: Runtime, note: string, files: string[][], more = {}) =>
      runtime.mount({ note, fields: files.map((each, ord) => ({ ord, files: each })), play: { repeat: true, pause: 0 }, hear: true, test: true, ...more });
    const end = (ord: number) => audio(ord).dispatchEvent(new Event("ended"));

    it("a slow page, whose fields come later than the sounds would start, still plays them", async () => {
      const { calls } = fakeAudio();
      const runtime = await loadRuntime();
      const fields = Array.from(document.querySelectorAll(".field-container"));
      const parent = fields[0].parentElement!;
      fields.forEach((field) => field.remove());
      open(runtime, "n1", [["a.mp3"], ["b.mp3"]]);
      await wait(130);
      expect(calls).toEqual([]);
      parent.append(fields[1]);
      await wait(130);
      expect(calls).toEqual([]);
      parent.prepend(fields[0]);
      await wait(130);
      expect(calls).toEqual(["play a.mp3 at 0"]);
    });

    it("its sounds play once each, one after another, and the first file is picked again", async () => {
      const { calls } = fakeAudio();
      const runtime = await loadRuntime();
      open(runtime, "n1", [["a.mp3", "b.mp3"], ["c.mp3"]]);
      expect(calls).toEqual([]);
      await wait(70);
      expect(calls).toEqual(["play a.mp3 at 0"]);
      end(0);
      expect(calls[calls.length - 1]).toBe("play b.mp3 at 0");
      expect(document.querySelector('[data-sae-menu="file"]')!.textContent).toContain("2/2");
      end(0);
      expect(calls[calls.length - 1]).toBe("play c.mp3 at 0");
      expect(document.querySelector('[data-sae-menu="file"]')!.textContent).toContain("1/2");
      end(1);
      expect(calls.filter((call) => call.startsWith("play"))).toHaveLength(3);
      expect([api().playback(0).state, api().playback(1).state]).toEqual(["stopped", "stopped"]);
    });

    it("a card the user only passes by is silent, and the next one stops the one before", async () => {
      const { calls } = fakeAudio();
      const runtime = await loadRuntime();
      open(runtime, "n1", [["a.mp3"], ["b.mp3"]]);
      await wait(20);
      open(runtime, "n2", [["c.mp3"], ["d.mp3"]]);
      await wait(70);
      expect(calls).toEqual(["play c.mp3 at 0"]);
      const before = audio(0);
      open(runtime, "n3", [["e.mp3"], ["f.mp3"]]);
      expect(before.paused).toBe(true);
      await wait(70);
      expect(calls.filter((call) => call.startsWith("play"))).toEqual(["play c.mp3 at 0", "play e.mp3 at 0"]);
    });

    it("Pause ends it, and several selected cards do, before and after the first sound starts", async () => {
      const { calls } = fakeAudio();
      const runtime = await loadRuntime();
      open(runtime, "n1", [["a.mp3"], ["b.mp3"]]);
      await wait(70);
      button(0, "play").click();
      expect(api().playback(0).state).toBe("paused");
      open(runtime, "n2", [["c.mp3"]]);
      runtime.quiet();
      await wait(70);
      expect(calls).toEqual(["play a.mp3 at 0"]);
    });

    it("a sound that cannot be played is passed over", async () => {
      const { calls } = fakeAudio();
      const runtime = await loadRuntime();
      open(runtime, "n1", [["gone.mp3"], ["b.mp3"]]);
      await wait(70);
      audio(0).dispatchEvent(new Event("error"));
      expect(calls[calls.length - 1]).toBe("play b.mp3 at 0");
    });

    it("without the engine they play, too", async () => {
      const { calls } = fakeAudio();
      const runtime = await loadRuntime();
      runtime.receive({ type: "engine", text: "Downloading audio engine… 42%" });
      open(runtime, "n1", [["a.mp3"]], { graph: true });
      await wait(70);
      expect(calls).toEqual(["play a.mp3 at 0"]);
    });
  });

  async function mounted(repeat: boolean, pause = 0): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({
      note: "n1",
      fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }],
      play: { repeat, pause },
      test: true,
    });
    return runtime;
  }

  it("Play becomes Pause while playing and Play again when the clip ends without repeat", async () => {
    const { calls, setTime, seeks } = fakeAudio();
    await mounted(false);
    expect(api().playback(0)).toEqual({ state: "stopped", repeat: false, pause: 0, label: "Play", src: null });
    button(0, "play").click();
    expect(api().playback(0)).toMatchObject({ state: "playing", label: "Pause", src: "a.mp3" });
    expect(titleOf(button(0, "play"))).toBe("Play or pause the current audio");
    setTime(1);
    audio(0).dispatchEvent(new Event("ended"));
    expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
    button(0, "play").click();
    expect(calls).toEqual(["play a.mp3 at 0", "load a.mp3", "play a.mp3 at 0"]);
    expect(seeks()).toBe(0); // a fresh or reloaded source starts at 0: seeking before metadata breaks Ogg
  });

  it("a note change silences each field's media at once and frees it right after the new card is there", async () => {
    fakeAudio();
    const runtime = await mounted(false);
    button(0, "play").click();
    const old = audio(0);
    vi.useFakeTimers();
    try {
      runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["c.mp3"] }] });
      expect(old.paused).toBe(true);
      expect(old.isConnected).toBe(false);
      expect(old.hasAttribute("src")).toBe(true); // freeing it costs time that the switch does not have (SPEC P1)
      vi.advanceTimersByTime(300);
      expect(old.hasAttribute("src")).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it("Play after a stop rewinds a clip that is part-way through", async () => {
    const { calls, setTime, seeks } = fakeAudio();
    const runtime = await mounted(false);
    button(0, "play").click();
    setTime(0.4);
    button(0, "faster").click(); // an edit stops playback (F-OPS-22)
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Audio processing failed." });
    button(0, "play").click();
    expect(calls).toEqual(["play a.mp3 at 0", "play a.mp3 at 0"]);
    expect(seeks()).toBe(1);
  });

  it.each([
    ["a.ogg", true],
    ["a.OPUS", true],
    ["a.oga", true],
    ["a.mp3", false],
  ])("a rewind of %s loads it anew: %s (Qt WebEngine can't seek some Ogg clips once they played)", async (name, reloads) => {
    const { calls, setTime } = fakeAudio();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: [name] }], play: { repeat: false, pause: 0 }, test: true });
    button(0, "play").click();
    setTime(0.4);
    button(0, "faster").click(); // an edit stops playback
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Audio processing failed." });
    button(0, "play").click();
    expect(calls).toEqual([`play ${name} at 0`, ...(reloads ? [`load ${name}`] : []), `play ${name} at 0`]);
  });

  it("an Ogg clip with a graph seeks in its WAV copy; the copy goes with the note", async () => {
    const { calls } = fakeAudio();
    const revoked: string[] = [];
    vi.stubGlobal("fetch", async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(8) }));
    vi.stubGlobal("OfflineAudioContext", class {
      async decodeAudioData() {
        return { numberOfChannels: 1, sampleRate: 48000, getChannelData: () => new Float32Array(4) };
      }
    });
    Object.assign(URL, { createObjectURL: () => "blob:copy", revokeObjectURL: (url: string) => revoked.push(url) });
    try {
      const runtime = await loadRuntime();
      runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.ogg"] }], play: { repeat: false, pause: 0 }, test: true });
      button(0, "graph").click();
      runtime.receive({
        type: "graph", note: "n1", ord: 0, file: 0, filename: "a.ogg", duration_ms: 2000, pitch_min_hz: 100, pitch_max_hz: 200,
        times_ms: [0, 1000], pitch_hz: [100, 200], intensity: [0, 1], decoder: "ffmpeg",
      });
      const field = (runtime as unknown as { fields: Map<number, { marks: Map<string, { cursorMs: number }> }> }).fields.get(0)!;
      field.marks.set("a.ogg", { cursorMs: 700 });
      button(0, "play").click(); // before the copy is there: Play waits for it
      expect(calls).toEqual([]);
      await vi.waitFor(() => expect(calls).toEqual(["play blob:copy at 0.7"]));
      expect(api().playback(0)).toMatchObject({ state: "playing", src: "a.ogg" });
      runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["c.mp3"] }], test: true });
      expect(revoked).toEqual(["blob:copy"]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("the pause between repeats stays with its field position on later notes, and is counted down over the graph", async () => {
    fakeAudio();
    const runtime = await mounted(true);
    const input = playMenu(0).querySelector<HTMLInputElement>('[data-testid="sae-split-0-play-value"]')!;
    input.value = "2";
    input.dispatchEvent(new Event("change", { bubbles: true }));
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }], play: { repeat: true, pause: 0 }, test: true });
    expect(api().playback(0).pause).toBe(2);
    expect(api().playback(1).pause).toBe(0);
  });

  it("a popover higher than the room it has is cut to it and scrolls, also when its content grows", async () => {
    await mounted(false);
    let content = 100;
    vi.spyOn(window.HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (!this.classList.contains("sae-menu")) return new DOMRect(0, 300, 80, 30); // the split button, in a 480 px window
      return new DOMRect(0, 0, 200, Math.min(content, Number.parseFloat(this.style.maxHeight) || 320));
    });
    vi.stubGlobal("innerHeight", 480);
    try {
      const menu = playMenu(0);
      expect([menu.style.top, menu.style.maxHeight]).toEqual(["342px", ""]); // below, whole
      content = 310;
      window.dispatchEvent(new Event("resize"));
      expect([menu.style.top, menu.style.maxHeight]).toEqual(["8px", "280px"]); // above is more room
      content = 60;
      window.dispatchEvent(new Event("resize"));
      expect([menu.style.top, menu.style.maxHeight]).toEqual(["342px", ""]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("a press on a command keeps the caret where it is; a press on a menu's input does not", async () => {
    await mounted(false);
    const press = (node: Element) => !node.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
    expect(press(button(0, "play"))).toBe(true);
    expect(press(button(0, "faster"))).toBe(true);
    expect(press(playMenu(0).querySelector("input")!)).toBe(false);
  });

  it("Play in one field stops the other field's audio, also while it waits to repeat", async () => {
    fakeAudio();
    await mounted(true, 1);
    button(0, "play").click();
    audio(0).dispatchEvent(new Event("ended"));
    button(1, "play").click();
    expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
    expect(audio(0).paused).toBe(true);
    expect(api().playback(1)).toMatchObject({ state: "playing", label: "Pause" });
  });

  it("Pause and Play resume where the audio was", async () => {
    const { calls, setTime } = fakeAudio();
    await mounted(false);
    button(0, "play").click();
    setTime(0.4);
    button(0, "play").click();
    expect(api().playback(0)).toMatchObject({ state: "paused", label: "Play" });
    button(0, "play").click();
    expect(calls).toEqual(["play a.mp3 at 0", "play a.mp3 at 0.4"]);
  });

  it("Repeat reloads the finished clip and plays it again after the pause between repeats; Pause cancels the wait", async () => {
    vi.useFakeTimers();
    try {
      const { calls } = fakeAudio();
      await mounted(true, 1.5);
      button(0, "play").click();
      audio(0).dispatchEvent(new Event("ended"));
      expect(api().playback(0)).toMatchObject({ state: "playing", label: "Pause" });
      vi.advanceTimersByTime(1499);
      expect(calls).toHaveLength(1);
      vi.advanceTimersByTime(1);
      expect(calls).toEqual(["play a.mp3 at 0", "load a.mp3", "play a.mp3 at 0"]);
      expect(audio(0).loop).toBe(false);
      audio(0).dispatchEvent(new Event("ended"));
      button(0, "play").click();
      vi.advanceTimersByTime(5000);
      expect(calls).toHaveLength(3);
      expect(api().playback(0)).toMatchObject({ state: "paused", label: "Play" });
    } finally {
      vi.useRealTimers();
    }
  });

  describe("with 1.5 s between the passes", () => {
    let runtime: MenuHost, field: FieldControls, calls: string[];
    const ended = () => audio(0).dispatchEvent(new Event("ended"));

    beforeEach(async () => {
      vi.useFakeTimers();
      ({ calls } = fakeAudio());
      const mount = (await mounted(true, 1.5)) as unknown as MenuHost & { fields: Map<number, FieldControls> };
      runtime = mount;
      field = mount.fields.get(0)!;
      button(0, "play").click();
    });
    afterEach(() => void vi.useRealTimers());

    it("an end seen twice is one pass", () => {
      field.passes = { done: 0, of: 5 };
      ended();
      vi.advanceTimersByTime(1000);
      ended();
      expect(field.passes.done).toBe(1);
      vi.advanceTimersByTime(500);
      expect(calls).toHaveLength(3); // the first Play, then load and play
      vi.advanceTimersByTime(5000);
      expect(calls).toHaveLength(3);
    });

    it("a gesture on the graph holds back the next pass, which comes when it is given up", () => {
      ended();
      expect(runtime.suspend(field)).toBe(true);
      vi.advanceTimersByTime(5000);
      expect(calls).toHaveLength(1);
      runtime.resume(field);
      expect(calls).toEqual(["play a.mp3 at 0", "load a.mp3", "play a.mp3 at 0"]);
      vi.advanceTimersByTime(5000);
      expect(calls).toHaveLength(3);
    });

    it("Pause between two passes, then Play, starts where Play began", () => {
      field.track = { filename: "a.mp3", duration_ms: 2000 } as NonNullable<FieldControls["track"]>;
      runtime.mark(field).cursorMs = 800;
      ended();
      button(0, "play").click();
      expect(api().playback(0).state).toBe("paused");
      button(0, "play").click();
      audio(0).dispatchEvent(new Event("loadedmetadata"));
      expect(calls[calls.length - 1]).toBe("play a.mp3 at 0.8");
    });

    it("a cleared selection has no passes to count any more", () => {
      field.passes = { done: 1, of: 2 };
      runtime.moved(field, { selection: null }, false);
      expect(field.passes).toBeNull();
    });

    it("the button shows a pause the browser made itself, and none that belongs to the playback", () => {
      const pausedNow = () => {
        audio(0).pause();
        audio(0).dispatchEvent(new Event("pause"));
        return api().playback(0).state;
      };
      runtime.suspend(field);
      expect(pausedNow()).toBe("playing");
      runtime.resume(field);
      ended();
      expect(pausedNow()).toBe("playing"); // the next pass comes
      vi.advanceTimersByTime(1500);
      vi.advanceTimersByTime(400);
      expect(pausedNow()).toBe("paused");
      button(0, "play").click();
      expect(api().playback(0)).toMatchObject({ state: "playing", label: "Pause" });
    });

    it("a pause that the browser makes right after our start is played over, once", () => {
      const pauseNow = () => {
        audio(0).pause();
        audio(0).dispatchEvent(new Event("pause"));
      };
      ended();
      vi.advanceTimersByTime(1500);
      const before = calls.length;
      pauseNow();
      expect(calls.slice(before)).toEqual(["play a.mp3 at 0"]);
      expect(api().playback(0).state).toBe("playing");
      pauseNow();
      expect(calls).toHaveLength(before + 1);
      expect(api().playback(0).state).toBe("paused");
    });
  });

  it("Repeat switched off during the pause between repeats ends playback", async () => {
    vi.useFakeTimers();
    try {
      const { calls } = fakeAudio();
      await mounted(true, 1.5);
      button(0, "play").click();
      audio(0).dispatchEvent(new Event("ended"));
      document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] [data-sae-menu="play"]')!.click();
      document.querySelector<HTMLInputElement>('[data-testid="sae-split-0-play-repeat"]')!.click();
      expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
      vi.advanceTimersByTime(5000);
      expect(calls).toHaveLength(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("the Play menu sets Repeat and the pause for its field only, starting from the mount settings", async () => {
    await mounted(true, 0.5);
    const menu = playMenu(0);
    expect(menu.getAttribute("role")).toBe("dialog");
    expect(menu.textContent).toContain("Playback and repeat options for this field.");
    const repeat = menu.querySelector<HTMLInputElement>("[data-sae-repeat]")!;
    expect(repeat.checked).toBe(true);
    repeat.click();
    const pause = menu.querySelector<HTMLInputElement>('[data-testid="sae-split-0-play-value"]')!;
    expect([pause.value, pause.min, pause.max]).toEqual(["0.5", "0", "10"]);
    pause.value = "12";
    pause.dispatchEvent(new Event("change", { bubbles: true }));
    expect(pause.value).toBe("10");
    expect(api().playback(0)).toMatchObject({ repeat: false, pause: 10 });
    expect(api().playback(1)).toMatchObject({ repeat: true, pause: 0.5 });
    expect(sent).toEqual([]);
  });

  it("the Play popover's slider and presets set the pause, and Play audio plays the field", async () => {
    const { calls } = fakeAudio();
    await mounted(true);
    const menu = playMenu(0);
    const part = (name: string) => menu.querySelector<HTMLInputElement>(`[data-testid="sae-split-0-play-${name}"]`)!;
    const pin = () => part("slider").parentElement!.querySelector(".sae-pin")!.textContent;
    expect(pin()).toBe("0 s");
    expect(["0", "0.5", "2", "10"].map((preset) => part(`preset-${preset}`).textContent)).toEqual(["0 s", "0.5 s", "2 s", "10 s"]);
    part("preset-2").click();
    expect([part("value").value, part("slider").value, part("preset-2").getAttribute("aria-pressed")]).toEqual(["2", "2", "true"]);
    part("slider").value = "3.5";
    part("slider").dispatchEvent(new Event("input", { bubbles: true }));
    expect([part("value").value, pin(), api().playback(0).pause]).toEqual(["3.5", "3.5 s", 3.5]);
    expect(part("run-play").textContent).toBe("Play audio");
    part("run-play").click();
    expect(calls).toEqual(["play a.mp3 at 0"]);
    expect(document.querySelector(".sae-menu")).toBeNull();
  });

  it("the Play popover's speed slows the field's playback at once and for good, and makes no file (SPEC C19)", async () => {
    fakeAudio();
    await mounted(true);
    button(0, "play").click();
    const audio = controls()[0].querySelector("audio")!;
    expect(audio.playbackRate).toBe(1);
    const speed = playMenu(0).querySelector<HTMLInputElement>('[data-testid="sae-split-0-play-speed"]')!;
    const pin = () => speed.parentElement!.querySelector(".sae-pin")!.textContent;
    const move = (to: number) => {
      speed.value = String(to);
      speed.dispatchEvent(new Event("input", { bubbles: true }));
      return [audio.playbackRate, pin(), speed.getAttribute("aria-valuetext")];
    };
    const middle = Number(speed.value);
    expect([pin(), middle * 2]).toEqual(["100 %", Number(speed.max)]);
    expect(move(0)).toEqual([0.07, "7 %", "7 %"]);
    expect(move(Number(speed.max))).toEqual([16, "1600 %", "1600 %"]);
    expect(move(middle - 5)).toEqual([0.75, "75 %", "75 %"]);
    audio.playbackRate = 1; // what loading the clip anew does
    button(0, "play").click();
    button(0, "play").click();
    expect(audio.playbackRate).toBe(0.75);
    button(1, "play").click();
    expect(controls()[1].querySelector("audio")!.playbackRate).toBe(1);
    expect(sent).toEqual([]);
  });

  const ADVANCE = { chorusing_auto_advance_by_default: false, chorusing_auto_advance_repeats: 3, playback_speed_percent: 100 };

  it("Promote saves Repeat and the pause; later notes and fields without their own pause start from them (F-SPL-04)", async () => {
    fakeAudio();
    vi.useFakeTimers();
    try {
      const runtime = await mounted(true);
      const menu = playMenu(0);
      menu.querySelector<HTMLInputElement>("[data-sae-repeat]")!.click();
      menu.querySelector<HTMLElement>('[data-testid="sae-split-0-play-preset-2"]')!.click();
      const save = menu.querySelector<HTMLElement>('[data-testid="sae-split-0-play-save-default"]')!;
      save.click();
      expect(sent.map((text) => JSON.parse(text.slice(7)))).toEqual([
        { cmd: "defaults", note: "n1", ord: 0, values: { ...ADVANCE, repeat_playback_by_default: false, repeat_pause_seconds: 2 } },
      ]);
      expect(save.classList.contains("saved")).toBe(false); // not before Python saved them
      const quick = { speed_step: 1.5, volume_step_db: 15, output_format: "source", share_target: "litterbox" };
      runtime.receive({ type: "defaults", note: "n1", ord: 0, quick, play: { repeat: false, pause: 2 } });
      expect(save.classList.contains("saved")).toBe(true);
      vi.advanceTimersByTime(1400);
      expect(save.classList.contains("saved")).toBe(false);
      expect(api().playback(1)).toMatchObject({ repeat: true, pause: 2 });
    } finally {
      vi.useRealTimers();
    }
  });

  it("after an edit or an undo the new file plays from the start; a failed edit plays nothing", async () => {
    const { calls } = fakeAudio();
    const runtime = await mounted(true);
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a2.mp3", html: "[sound:a2.mp3]", text: "Increased speed to x1.5." });
    expect(calls).toEqual(["play a2.mp3 at 0"]);
    expect(api().playback(0)).toMatchObject({ state: "playing", label: "Pause", repeat: true });
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Previous edit"], redo: [] });
    button(0, "undo").click();
    expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a.mp3", html: "[sound:a.mp3]", text: "Undid: Original audio." });
    expect(calls).toEqual(["play a2.mp3 at 0", "play a.mp3 at 0"]);
    button(1, "faster").click();
    runtime.receive({ type: "status", note: "n1", ord: 1, kind: "error", text: "Audio processing failed.", code: "AQE-AUDIO-001" });
    expect(calls).toHaveLength(2);
    expect(api().playback(1).state).toBe("stopped");
  });

  it("after an edit the new file plays only once its metadata has loaded (F-PLY-03)", async () => {
    const { calls } = fakeAudio();
    let ready = 0;
    vi.spyOn(window.HTMLMediaElement.prototype, "readyState", "get").mockImplementation(() => ready);
    const readiness = () =>
      (window as unknown as { __snappyTest: { readiness(ord: number): unknown } }).__snappyTest.readiness(0);
    const runtime = await mounted(false);
    expect(readiness()).toEqual({ state: "none", reason: null });
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a2.mp3", html: "[sound:a2.mp3]", text: "Increased speed to x1.5." });
    expect(calls).toEqual([]);
    expect(api().playback(0)).toMatchObject({ state: "playing", label: "Pause", src: "a2.mp3" });
    expect(readiness()).toEqual({ state: "loading_metadata", reason: null });
    ready = 1;
    audio(0).dispatchEvent(new Event("loadedmetadata"));
    expect(calls).toEqual(["play a2.mp3 at 0"]);
    expect(readiness()).toEqual({ state: "ready", reason: null });
    audio(0).dispatchEvent(new Event("loadedmetadata"));
    expect(calls).toHaveLength(1);
  });

  it("Pause while the edited file's metadata loads plays nothing later", async () => {
    const { calls } = fakeAudio();
    vi.spyOn(window.HTMLMediaElement.prototype, "readyState", "get").mockReturnValue(0);
    const runtime = await mounted(false);
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a2.mp3", html: "[sound:a2.mp3]", text: "Increased speed to x1.5." });
    button(0, "play").click();
    expect(api().playback(0)).toMatchObject({ state: "paused", label: "Play" });
    audio(0).dispatchEvent(new Event("loadedmetadata"));
    expect(calls).toEqual([]);
  });

  it("readiness reports a file the page can't decode as failed", async () => {
    fakeAudio();
    await mounted(false);
    button(0, "play").dispatchEvent(new Event("pointerover", { bubbles: true }));
    Object.defineProperty(audio(0), "error", { value: { code: 4 }, configurable: true });
    const api2 = (window as unknown as { __snappyTest: { readiness(ord: number): unknown } }).__snappyTest;
    expect(api2.readiness(0)).toEqual({ state: "failed", reason: "audio_error" });
  });

  it.each([
    [404, 4, "AQE-MEDIA-002: The referenced audio file was not found in Anki's media folder."],
    [200, 4, "AQE-PLAYBACK-002: This audio format cannot be played in Snappy Audio Editor."],
    [200, 2, "Browser audio is unavailable."],
  ])("a file the page can't play (HTTP %i, media error %i) shows why and stops", async (httpStatus, mediaError, text) => {
    fakeAudio();
    const fetched: string[] = [];
    vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
      fetched.push(`${init.method} ${url}`);
      return Promise.resolve({ status: httpStatus });
    });
    try {
      await mounted(false);
      button(0, "play").click();
      Object.defineProperty(audio(0), "error", { value: { code: mediaError }, configurable: true });
      audio(0).dispatchEvent(new Event("error"));
      await vi.waitFor(() => expect(message(0)).toBe(text));
      expect(status(0).dataset.kind).toBe("error");
      expect(fetched).toEqual(["HEAD a.mp3"]);
      expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("a file that can't be loaded says so once the pointer reaches the toolbar, and again on Play", async () => {
    const { calls } = fakeAudio();
    vi.stubGlobal("fetch", () => Promise.resolve({ status: 404 }));
    try {
      await mounted(false);
      controls()[0].dispatchEvent(new window.MouseEvent("pointerover", { bubbles: true }));
      Object.defineProperty(audio(0), "error", { value: { code: 4 }, configurable: true });
      audio(0).dispatchEvent(new Event("error"));
      await vi.waitFor(() => expect(status(0).textContent).toContain("AQE-MEDIA-002"));
      status(0).textContent = "";
      calls.length = 0;
      button(0, "play").click();
      expect(calls).toEqual(["load a.mp3", "play a.mp3 at 0"]); // it may be there by now, after a sync
      audio(0).dispatchEvent(new Event("error"));
      await vi.waitFor(() => expect(status(0).textContent).toContain("AQE-MEDIA-002"));
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("a sound tag changed by hand: the old file stops, nothing autoplays, and Play then plays the new file", async () => {
    const { calls } = fakeAudio();
    const runtime = await mounted(false);
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "a2.mp3", html: "[sound:a2.mp3]", text: "Faster" });
    button(1, "play").click();
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["c d.mp3"] });
    runtime.receive({ type: "source", note: "n2", ord: 1, files: ["other.mp3"] });
    expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
    expect(api().playback(1)).toMatchObject({ state: "playing", src: "b.mp3" });
    expect(controls()[0].dataset.saeSource).toBe("c d.mp3");
    expect(status(0).textContent).toBe("");
    calls.length = 0;
    button(0, "play").click();
    expect(calls).toEqual(["play c%20d.mp3 at 0"]);
  });

  it("a command names the file it is for, as the field may have others by now", async () => {
    const runtime = await mounted(false);
    const raw: string[] = [];
    window.pycmd = (message: string) => raw.push(message);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["c.mp3", "d.mp3"] });
    button(0, "faster").click();
    expect(JSON.parse(raw[0].slice("snappy:".length))).toMatchObject({ cmd: "edit", file: 0, name: "c.mp3" });
  });

  it("a field whose audio was removed by hand stops and explains on Play, and plays again once audio is back", async () => {
    const { calls } = fakeAudio();
    const runtime = await mounted(true);
    button(0, "play").click();
    runtime.receive({ type: "source", note: "n1", ord: 0, files: [] });
    expect(api().playback(0)).toMatchObject({ state: "stopped", label: "Play" });
    controls()[0].dispatchEvent(new window.MouseEvent("pointerover", { bubbles: true }));
    button(0, "play").click();
    expect(message(0)).toBe("AQE-MEDIA-001: No [sound:...] reference found in the current field.");
    expect(status(0).dataset.kind).toBe("error");
    expect(api().playback(0)).toMatchObject({ state: "stopped", src: "a.mp3" });
    expect(calls).toEqual(["play a.mp3 at 0"]);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["d.mp3"] });
    expect(status(0).textContent).toBe("");
    button(0, "play").click();
    expect(calls).toEqual(["play a.mp3 at 0", "play d.mp3 at 0"]);
  });

  it("a source event during the field's own command keeps every field locked", async () => {
    fakeAudio();
    const runtime = await mounted(false);
    button(0, "faster").click();
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["c.mp3"] });
    expect(button(1, "play").disabled).toBe(true);
    expect(status(0).textContent).toBe("Processing...");
    runtime.receive({ type: "field", note: "n1", ord: 0, file: 0, filename: "c2.mp3", html: "[sound:c2.mp3]" });
    expect(button(1, "play").disabled).toBe(false);
  });
});

describe("Toolbar (F-TB-01..03)", () => {
  type Button = { command: string; mode: "text" | "icon" };

  function visibleButtons(ord = 0): HTMLButtonElement[] {
    // The file picker of a one-file field is hidden (SPEC C8).
    return Array.from(document.querySelectorAll<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-button`)).filter(
      (node) => !node.closest("[hidden]"),
    );
  }

  function labels(ord = 0): string[] {
    return visibleButtons(ord).map((node) =>
      node.dataset.saeMenu ? "Options" : (node.getAttribute("aria-label") ?? node.textContent ?? ""),
    );
  }

  async function mountWith(toolbar: Button[]): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }], toolbar } as MountData);
    return runtime;
  }

  it("shows only the configured buttons, in toolbar order, with an Options toggle per split", async () => {
    await mountWith([
      { command: "play", mode: "text" },
      { command: "slower", mode: "text" },
      { command: "faster", mode: "text" },
      { command: "undo", mode: "text" },
      { command: "redo", mode: "text" },
    ]);
    expect(labels()).toEqual(["Play", "Options", "Slower", "Faster", "Options", "Undo", "Options", "Redo", "Options"]);
    expect(button(0, "volume-up")).toBeNull();
    expect(visibleButtons().map((node) => node.querySelectorAll("svg").length)).toEqual([0, 1, 0, 0, 1, 0, 1, 0, 1]);
  });

  it("draws icon-mode buttons as an icon named by the label, text-mode buttons as the label alone", async () => {
    await mountWith([
      { command: "play", mode: "icon" },
      { command: "volume-down", mode: "icon" },
      { command: "volume-up", mode: "text" },
    ]);
    const play = button(0, "play");
    expect(play.querySelectorAll("svg")).toHaveLength(1);
    expect(play.getAttribute("aria-label")).toBe("Play");
    expect(play.textContent).toBe("");
    expect(button(0, "volume-up").textContent).toBe("Volume +");
    expect(button(0, "volume-down").querySelector("svg")?.dataset.icon).toBe("volume-1");
    expect(button(0, "volume-up").querySelector("svg")).toBeNull();
    const strokes = Array.from(document.querySelectorAll(".sae-controls svg")).map((node) => node.getAttribute("stroke"));
    expect(strokes.length).toBeGreaterThan(0);
    expect(strokes.every((stroke) => stroke === "currentColor")).toBe(true);
  });

  it("an icon-mode Play shows the pause icon while playing", async () => {
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
      Object.defineProperty(this, "paused", { configurable: true, value: false });
      return Promise.resolve();
    });
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
    vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => undefined);
    await mountWith([{ command: "play", mode: "icon" }]);
    button(0, "play").click();
    expect(button(0, "play").querySelector("svg")?.dataset.icon).toBe("pause");
    expect(button(0, "play").getAttribute("aria-label")).toBe("Pause");
    button(0, "play").click();
    expect(button(0, "play").querySelector("svg")?.dataset.icon).toBe("play");
    vi.restoreAllMocks();
  });

  it("an empty list leaves only the status line", async () => {
    await mountWith([]);
    expect(visibleButtons()).toEqual([]);
    expect(status(0)).not.toBeNull();
  });

  it("keeps Undo and Redo side by side when the row is too narrow", async () => {
    const pair = () => Array.from(document.querySelectorAll(".sae-pair [data-sae-command]"), (node) => (node as HTMLElement).dataset.saeCommand);
    const text = (...commands: string[]) => mountWith(commands.map((command) => ({ command, mode: "text" })));
    await text("play", "undo", "redo", "settings");
    expect(pair()).toEqual(["undo", "redo"]);
    for (const alone of ["undo", "redo"]) {
      await text("play", alone, "settings");
      expect(document.querySelector(".sae-pair")).toBeNull();
      expect(button(0, "settings").parentElement).toBe(button(0, "play").parentElement!.parentElement);
    }
  });

  it("without a toolbar in the mount data every built command shows as text", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    expect(labels()).toEqual([
      "Play", "Options", "Graph", "Options", "Folder", "Share", "Options", "Options", "Preset", "Options", "Denoise", "Options", "Shorten Pauses", "Options", "Slower", "Faster", "Options", "Volume -", "Volume +", "Options", "Same Loudness", "Back", "Forward", "Record", "Play yours", "Share yours", "Show yours", "Options", "Pitch Hum", "Options", "Convert", "Options",
      "Compress Audio", "Options", "Undo", "Options", "Redo", "Options", "Settings",
    ]);
  });
});

describe("Speed and Volume quick settings (F-TB-16, F-TB-17, F-SPL)", () => {
  const TOOLBAR = ["play", "slower", "faster", "volume-down", "volume-up", "undo", "redo"].map((command) => ({ command, mode: "text" }));

  function commands(): Record<string, unknown>[] {
    return sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  }

  function part(ord: number, slug: string, name: string): HTMLElement | null {
    return document.querySelector<HTMLElement>(`[data-testid="sae-split-${ord}-${slug}-${name}"]`);
  }

  function input(ord: number, slug: string, name: "value" | "slider"): HTMLInputElement {
    return part(ord, slug, name) as HTMLInputElement;
  }

  function open(ord: number, slug: string): HTMLElement {
    document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="${slug}"]`)!.click();
    return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-menu`)!;
  }

  function type(node: HTMLInputElement, value: string, event = "input"): void {
    node.value = value;
    node.dispatchEvent(new Event(event, { bubbles: true }));
  }

  async function mounted(quick = { speed_step: 1.5, volume_step_db: 6 }): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({
      note: "n1",
      fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 2, files: ["c.mp3"] }],
      toolbar: TOOLBAR,
      quick,
    } as MountData);
    return runtime;
  }

  it("groups Slower with Faster and Volume - with Volume + behind one Options toggle each", async () => {
    await mounted();
    const speed = document.querySelector('.sae-controls[data-sae-ord="0"] [data-sae-split="speed"]')!;
    expect(Array.from(speed.querySelectorAll("[data-sae-command]")).map((node) => node.getAttribute("data-sae-command"))).toEqual([
      "slower",
      "faster",
    ]);
    const volume = document.querySelector('.sae-controls[data-sae-ord="0"] [data-sae-split="volume"]')!;
    expect(volume.querySelector('[data-sae-menu="volume"]')?.getAttribute("aria-label")).toBe("Volume quick settings");
  });

  it("the Speed popover starts from the config step, with its range, presets and run buttons", async () => {
    await mounted();
    const menu = open(0, "speed");
    expect(menu.getAttribute("role")).toBe("dialog");
    expect(menu.textContent).toContain("How much faster or slower to make the audio.");
    const value = input(0, "speed", "value");
    expect([value.value, value.min, value.max, value.step]).toEqual(["1.5", "1.01", "5", "0.01"]);
    expect(input(0, "speed", "slider").value).toBe("1.5");
    expect(["1.25", "1.5", "2", "3", "5"].map((preset) => part(0, "speed", `preset-${preset}`)?.getAttribute("aria-pressed"))).toEqual([
      "false", "true", "false", "false", "false",
    ]);
    expect(part(0, "speed", "run-slower")?.textContent).toBe("Make slower");
    expect(part(0, "speed", "run-faster")?.textContent).toBe("Make faster");
    expect(part(0, "speed", "run-faster")?.title).toBe("Create a new file with faster audio");
    expect(part(0, "speed", "save-default")?.getAttribute("aria-label")).toBe("Promote these settings to default");
  });

  it("the Volume popover has its own range and presets", async () => {
    await mounted();
    open(0, "volume");
    const value = input(0, "volume", "value");
    expect([value.value, value.min, value.max, value.step]).toEqual(["6", "1", "40", "0.5"]);
    expect(["3", "6", "15", "24", "40"].every((preset) => part(0, "volume", `preset-${preset}`) !== null)).toBe(true);
    expect(part(0, "volume", "run-volume-down")?.textContent).toBe("Make quieter");
    expect(part(0, "volume", "run-volume-up")?.textContent).toBe("Make louder");
  });

  it("a typed value is the field's own: the edit sends it, the slider follows, config is untouched", async () => {
    await mounted();
    open(0, "volume");
    type(input(0, "volume", "value"), "6.5");
    expect(input(0, "volume", "slider").value).toBe("6.5");
    button(0, "volume-up").click();
    expect(commands()).toEqual([{ cmd: "edit", note: "n1", ord: 0, file: 0, op: "volume-up", value: 6.5 }]);
  });

  it("presets and the slider set the value; the other field keeps its own", async () => {
    const runtime = await mounted();
    open(0, "speed");
    part(0, "speed", "preset-2")!.click();
    expect(input(0, "speed", "value").value).toBe("2");
    expect(part(0, "speed", "preset-2")?.getAttribute("aria-pressed")).toBe("true");
    type(input(0, "speed", "slider"), "3.2");
    expect(input(0, "speed", "value").value).toBe("3.2");
    button(0, "slower").click();
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "done" });
    button(2, "slower").click();
    expect(commands().map((command) => command.value)).toEqual([3.2, 1.5]);
  });

  it("a run button in the popover dispatches with the value and closes the popover (F-SPL-02)", async () => {
    await mounted();
    open(0, "speed");
    part(0, "speed", "preset-3")!.click();
    part(0, "speed", "run-faster")!.click();
    expect(commands()).toEqual([{ cmd: "edit", note: "n1", ord: 0, file: 0, op: "faster", value: 3 }]);
    expect(document.querySelector(".sae-menu")).toBeNull();
  });

  it("clamps typed values to the range and shows the clamped value once typing ends (F-SPL-03)", async () => {
    await mounted();
    open(0, "volume");
    type(input(0, "volume", "value"), "99");
    expect(input(0, "volume", "slider").value).toBe("40");
    type(input(0, "volume", "value"), "99", "change");
    expect(input(0, "volume", "value").value).toBe("40");
    type(input(0, "volume", "value"), "", "change");
    expect(input(0, "volume", "value").value).toBe("40");
  });

  it("one popover at a time; it closes on Escape and on an outside click", async () => {
    await mounted();
    open(0, "speed");
    open(0, "volume");
    expect(document.querySelectorAll(".sae-menu")).toHaveLength(1);
    expect(part(0, "volume", "value")).not.toBeNull();
    input(0, "volume", "value").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(document.querySelector(".sae-menu")).toBeNull();
    open(0, "volume");
    input(0, "volume", "value").click();
    expect(document.querySelector(".sae-menu")).not.toBeNull();
    document.body.click();
    expect(document.querySelector(".sae-menu")).toBeNull();
  });

  it("Promote sends the value; the saved defaults reach every field the user has not changed (F-SPL-04, F-SPL-06)", async () => {
    const runtime = await mounted({ speed_step: 1.5, volume_step_db: 3 });
    open(2, "speed");
    part(2, "speed", "preset-5")!.click();
    open(0, "volume");
    type(input(0, "volume", "slider"), "6");
    part(0, "volume", "save-default")!.click();
    expect(commands()).toEqual([{ cmd: "defaults", note: "n1", ord: 0, values: { volume_step_db: 6 } }]);
    expect(document.querySelector(".sae-menu")).not.toBeNull();
    runtime.receive({ type: "defaults", note: "n1", ord: 0, quick: { speed_step: 2, volume_step_db: 6 }, play: { repeat: true, pause: 0 } });
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Saved quick settings as defaults." });
    expect(status(0).textContent).toBe("Saved quick settings as defaults.");
    open(2, "volume");
    expect(input(2, "volume", "value").value).toBe("6");
    open(2, "speed");
    expect(input(2, "speed", "value").value).toBe("5");
    open(0, "speed");
    expect(input(0, "speed", "value").value).toBe("2");
  });

  it("the saved defaults show at once in a popover that is open", async () => {
    const runtime = await mounted();
    const defaults = (speed_step: number, volume_step_db: number, pause: number) =>
      runtime.receive({ type: "defaults", note: "n1", ord: 2, quick: { speed_step, volume_step_db }, play: { repeat: true, pause } });
    open(0, "speed");
    defaults(2, 6, 0);
    expect(input(0, "speed", "value").value).toBe("2");
    open(0, "volume");
    defaults(2, 15, 0);
    expect(input(0, "volume", "value").value).toBe("15");
    open(0, "play");
    defaults(2, 15, 3);
    expect(input(0, "play", "value").value).toBe("3");
  });

  it("a field's values stay with its position when the next note loads, like the original", async () => {
    const runtime = await mounted();
    open(0, "speed");
    part(0, "speed", "preset-3")!.click();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["d.mp3"] }], toolbar: TOOLBAR, quick: { speed_step: 1.5, volume_step_db: 6 } } as MountData);
    button(0, "faster").click();
    expect(commands()).toEqual([{ cmd: "edit", note: "n2", ord: 0, file: 0, op: "faster", value: 3 }]);
  });

  it("a busy toolbar opens no popover", async () => {
    await mounted();
    button(0, "faster").click();
    document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="2"] [data-sae-menu="speed"]')!.click();
    expect(document.querySelector(".sae-menu")).toBeNull();
  });
});

describe("Denoise (F-TB-14, F-OPS-12)", () => {
  const TOOLBAR = ["play", "denoise", "undo"].map((command) => ({ command, mode: "text" }));
  const QUICK = { speed_step: 1.5, volume_step_db: 15, output_format: "source", denoise_algorithm: "standard", dpdfnet_attn_limit_db: 12 };
  const commands = () => sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  const part = (name: string) => document.querySelector<HTMLElement>(`[data-testid="sae-split-0-denoise-${name}"]`)!;

  async function mounted(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }, { ord: 2, files: ["c.wav"] }], toolbar: TOOLBAR, quick: QUICK } as unknown as MountData);
    return runtime;
  }

  it("cleans the field's file, says so and locks the toolbar until Python answers", async () => {
    const runtime = await mounted();
    expect(titleOf(button(0, "denoise"))).toBe("Create a new cleaned file: Standard");
    button(0, "denoise").click();
    expect(commands()).toEqual([{ cmd: "denoise", note: "n1", ord: 0, file: 0, algorithm: "standard", limit_db: 12 }]);
    expect(status(0).textContent).toBe("Denoising: Standard...");
    expect(button(2, "denoise").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Invalid data", code: "AQE-AUDIO-001" });
    expect(button(2, "denoise").disabled).toBe(false);
  });

  it("the popover has the engine load the model, and its Run cleans the file", async () => {
    await mounted();
    document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]')!.click();
    expect(commands()).toEqual([{ cmd: "warm", note: "n1", ord: 0, model: "standard" }]);
    expect(document.querySelector(".sae-menu")!.textContent).toContain("Removes noise and sometimes music from the audio.");
    expect(part("preset-standard").getAttribute("aria-checked")).toBe("true");
    expect(part("run-denoise").title).toBe("Create a new cleaned file: Standard");
    part("run-denoise").click();
    expect(document.querySelector(".sae-menu")).toBeNull();
    expect(commands()[1]).toEqual({ cmd: "denoise", note: "n1", ord: 0, file: 0, algorithm: "standard", limit_db: 12 });
  });

  it("RNNoise is a choice of the field's own (F-OPS-13)", async () => {
    await mounted();
    document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]')!.click();
    expect(part("preset-rnnoise").textContent).toBe("Light, fast RNNoise");
    part("preset-rnnoise").click();
    expect(commands()[1]).toEqual({ cmd: "warm", note: "n1", ord: 0, model: "rnnoise" });
    expect(titleOf(button(0, "denoise"))).toBe("Create a new cleaned file: Light, fast");
    expect(titleOf(button(2, "denoise"))).toBe("Create a new cleaned file: Standard");
    part("run-denoise").click();
    expect(commands()[2]).toEqual({ cmd: "denoise", note: "n1", ord: 0, file: 0, algorithm: "rnnoise", limit_db: 12 });
    expect(status(0).textContent).toBe("Denoising: Light, fast...");
  });

  it("Spleeter separates the voices (F-OPS-15)", async () => {
    await mounted();
    document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]')!.click();
    expect(part("preset-voice_only").textContent).toBe("Voice without music Spleeter");
    part("preset-voice_only").click();
    expect(commands()[1]).toEqual({ cmd: "warm", note: "n1", ord: 0, model: "voice_only" });
    expect(titleOf(button(0, "denoise"))).toBe("Create a new cleaned file: Voice without music");
    expect(titleOf(button(2, "denoise"))).toBe("Create a new cleaned file: Standard");
    part("run-denoise").click();
    expect(commands()[2]).toEqual({ cmd: "denoise", note: "n1", ord: 0, file: 0, algorithm: "voice_only", limit_db: 12 });
    expect(status(0).textContent).toBe("Separating the voice from the music...");
  });

  it("DPDFNet shows how strongly it cleans, and each field keeps its own strength (F-OPS-14)", async () => {
    await mounted();
    document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]')!.click();
    const levels = part("dpdfnet-aggressiveness").parentElement!;
    expect(levels.hidden).toBe(true);
    part("preset-dpdfnet").click();
    expect(levels.hidden).toBe(false);
    expect(Array.from(levels.querySelectorAll("button"), (node) => node.textContent)).toEqual(["Gentle", "Normal", "Aggressive"]);
    expect(part("dpdfnet-aggressiveness-12").getAttribute("aria-checked")).toBe("true");
    part("dpdfnet-aggressiveness-18").click();
    expect(part("dpdfnet-aggressiveness-18").getAttribute("aria-checked")).toBe("true");
    expect(part("run-denoise").title).toBe("Create a new cleaned file: Speech, strong");
    part("run-denoise").click();
    expect(commands()[2]).toEqual({ cmd: "denoise", note: "n1", ord: 0, file: 0, algorithm: "dpdfnet", limit_db: 18 });
    expect(status(0).textContent).toBe("Denoising: Speech, strong...");
  });

  it("Promote saves the field's algorithm (F-SPL-04)", async () => {
    await mounted();
    document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] [data-sae-menu="denoise"]')!.click();
    part("save-default").click();
    expect(commands()[1]).toEqual({ cmd: "defaults", note: "n1", ord: 0, values: { denoise_algorithm: "standard", dpdfnet_attn_limit_db: 12 } });
  });
});

describe("Shorten Pauses (F-TB-13, F-OPS-10)", () => {
  const TOOLBAR = ["play", "remove-pauses", "undo"].map((command) => ({ command, mode: "text" }));
  const PAUSES = {
    pause_aggressiveness: "normal",
    pause_detection_algorithm: "silencedetect",
    pause_silencedetect_threshold_db: -45,
    pause_silencedetect_min_silence_seconds: 0.3,
    pause_silencedetect_min_speech_seconds: 0.1,
    pause_silencedetect_preprocess_denoise: true,
    pause_silero_threshold: 0.5,
    pause_silero_min_silence_seconds: 0.45,
    pause_silero_min_speech_seconds: 0.1,
    pause_silero_preprocess_denoise: false,
  };
  const COMMAND = { cmd: "remove-pauses", note: "n1", ord: 0, file: 0, detector: "silencedetect" };
  const NORMAL = { aggressiveness: "normal", threshold: -45, min_silence_seconds: 0.3, min_speech_seconds: 0.1, preprocess_denoise: true };
  const commands = () => sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  const part = <T extends HTMLElement = HTMLElement>(name: string) => document.querySelector<T>(`[data-testid="sae-split-0-remove-pauses-${name}"]`)!;
  const open = (ord: number) => document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="remove-pauses"]`)!.click();
  const set = (name: string, value: string) => {
    const input = part<HTMLInputElement>(name);
    input.value = value;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  };

  async function mounted(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }, { ord: 2, files: ["c.wav"] }], toolbar: TOOLBAR, quick: PAUSES } as unknown as MountData);
    return runtime;
  }

  it("shortens the field's file with the saved level and locks the toolbar", async () => {
    await mounted();
    expect(titleOf(button(0, "remove-pauses"))).toBe("Create a new file with shorter pauses");
    button(0, "remove-pauses").click();
    expect(commands()).toEqual([{ ...COMMAND, ...NORMAL }]);
    expect(status(0).textContent).toBe("Processing...");
    expect(button(0, "play").disabled).toBe(true);
  });

  it("a level sets every number, for this field only (F-SPL-01)", async () => {
    await mounted();
    open(0);
    expect(commands()).toEqual([{ cmd: "warm", note: "n1", ord: 0, model: "dpdfnet" }]);
    expect(part("preset-normal").getAttribute("aria-checked")).toBe("true");
    part<HTMLInputElement>("pause-preprocess-denoise").click();
    part("preset-aggressive").click();
    expect(part<HTMLInputElement>("pause-threshold").value).toBe("-52");
    expect(part<HTMLInputElement>("pause-min-silence-seconds").value).toBe("0.14");
    expect(part<HTMLInputElement>("pause-min-speech-seconds").value).toBe("0.04");
    expect(part<HTMLInputElement>("pause-preprocess-denoise").checked).toBe(true);
    part("run-remove-pauses").click();
    expect(commands().slice(-1)[0]).toEqual({ ...COMMAND, aggressiveness: "aggressive", threshold: -52, min_silence_seconds: 0.14, min_speech_seconds: 0.04, preprocess_denoise: true });
  });

  it("each number can be set; it is brought into its range and an empty one keeps its value", async () => {
    await mounted();
    open(0);
    expect(part<HTMLDetailsElement>("pause-advanced-params").open).toBe(false);
    set("pause-threshold", "-200");
    expect(part<HTMLInputElement>("pause-threshold").value).toBe("-100");
    set("pause-threshold", "-35.5");
    set("pause-min-silence-seconds", "0.12345");
    set("pause-min-speech-seconds", "");
    expect(part<HTMLInputElement>("pause-min-speech-seconds").value).toBe("0.1");
    part<HTMLInputElement>("pause-preprocess-denoise").click();
    sent.length = 0;
    part("run-remove-pauses").click();
    expect(commands()).toEqual([{ ...COMMAND, ...NORMAL, threshold: -35.5, min_silence_seconds: 0.123, preprocess_denoise: false }]);
  });

  it("a number set in one field leaves the other field's alone (F-SPL-01)", async () => {
    await mounted();
    open(0);
    set("pause-threshold", "-35");
    open(2);
    expect(document.querySelector<HTMLInputElement>('[data-testid="sae-split-2-remove-pauses-pause-threshold"]')!.value).toBe("-45");
    open(0);
    expect(part<HTMLInputElement>("pause-threshold").value).toBe("-35");
  });

  it("the model is loaded ahead only when a cleaned copy is searched (P4)", async () => {
    await mounted();
    open(0);
    const box = part<HTMLInputElement>("pause-preprocess-denoise");
    sent.length = 0;
    box.click();
    expect(commands()).toEqual([]);
    box.click();
    expect(commands()).toEqual([{ cmd: "warm", note: "n1", ord: 0, model: "dpdfnet" }]);
  });

  it("Pause detection picks what finds the pauses; each detector keeps its own numbers (F-TB-13)", async () => {
    await mounted();
    open(0);
    const detector = (name: string) => part(`pause-detection-algorithm-${name}`);
    const group = part("pause-detection-algorithm");
    expect(group.parentElement!.textContent).toContain("Pause detection");
    expect([...group.querySelectorAll("button")].map((node) => node.textContent)).toEqual(["By volume FFmpeg", "By voice Silero VAD"]);
    expect(detector("silencedetect").getAttribute("aria-checked")).toBe("true");
    set("pause-threshold", "-35");
    part<HTMLDetailsElement>("pause-advanced-params").open = true;
    sent.length = 0;

    detector("silero_vad").click();
    expect(detector("silero_vad").getAttribute("aria-checked")).toBe("true");
    expect(detector("silencedetect").getAttribute("aria-checked")).toBe("false");
    expect(commands()).toEqual([{ cmd: "warm", note: "n1", ord: 0, model: "silero_vad" }]);
    expect(part<HTMLDetailsElement>("pause-advanced-params").open).toBe(true);
    expect(part("pause-advanced-params").textContent).toContain("Threshold (probability)");
    const threshold = part<HTMLInputElement>("pause-threshold");
    expect([threshold.value, threshold.min, threshold.max, threshold.step]).toEqual(["0.5", "0", "1", "0.01"]);
    expect(part<HTMLInputElement>("pause-preprocess-denoise").checked).toBe(false);
    set("pause-threshold", "7");
    expect(part<HTMLInputElement>("pause-threshold").value).toBe("1");
    set("pause-threshold", "0.62");
    sent.length = 0;
    part<HTMLInputElement>("pause-preprocess-denoise").click();
    expect(commands()).toEqual(["silero_vad", "dpdfnet"].map((model) => ({ cmd: "warm", note: "n1", ord: 0, model })));

    detector("silencedetect").click();
    expect(part("pause-advanced-params").textContent).toContain("Threshold (dB)");
    expect(part<HTMLInputElement>("pause-threshold").value).toBe("-35");
    detector("silero_vad").click();
    part("run-remove-pauses").click();
    const numbers = { threshold: 0.62, min_silence_seconds: 0.45, min_speech_seconds: 0.1, preprocess_denoise: true };
    expect(commands().slice(-1)[0]).toEqual({ ...COMMAND, detector: "silero_vad", aggressiveness: "normal", ...numbers });
  });

  it("a level sets the numbers of the chosen detector only", async () => {
    await mounted();
    open(0);
    part("pause-detection-algorithm-silero_vad").click();
    part("preset-aggressive").click();
    const values = () => ["threshold", "min-silence-seconds", "min-speech-seconds"].map((name) => part<HTMLInputElement>(`pause-${name}`).value);
    expect(values()).toEqual(["0.85", "0.15", "0.04"]);
    expect(part<HTMLInputElement>("pause-preprocess-denoise").checked).toBe(false);
    part("pause-detection-algorithm-silencedetect").click();
    expect(values()).toEqual(["-45", "0.3", "0.1"]);
  });

  it("Promote saves the level and the chosen detector's numbers (F-SPL-04)", async () => {
    await mounted();
    open(0);
    part("preset-gentle").click();
    part("save-default").click();
    const values = {
      pause_aggressiveness: "gentle",
      pause_detection_algorithm: "silencedetect",
      pause_silencedetect_threshold_db: -42,
      pause_silencedetect_min_silence_seconds: 0.45,
      pause_silencedetect_min_speech_seconds: 0.12,
      pause_silencedetect_preprocess_denoise: PAUSES.pause_silencedetect_preprocess_denoise,
    };
    expect(commands().slice(-1)[0]).toEqual({ cmd: "defaults", note: "n1", ord: 0, values });
  });
});

describe("Pitch Hum (F-TB-15, F-OPS-19)", () => {
  const TOOLBAR = ["play", "pitch-hum", "undo"].map((command) => ({ command, mode: "text" }));
  const settings = { voice_range: "general", recording_condition: "auto", smoothness: "very_smooth", voice_lock: "balanced", connect_short_dropouts_ms: 240 };
  const COMMAND = { cmd: "pitch-hum", note: "n1", ord: 0, file: 0, mode: "direct", settings };
  const TITLE = "Create a new file that turns speech into a pitch-preserving hum";
  const commands = () => sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  const part = (ord: number, name: string) => document.querySelector<HTMLElement>(`[data-testid="sae-split-${ord}-pitch-hum-${name}"]`)!;
  const open = (ord: number) => document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="pitch-hum"]`)!.click();

  async function mounted(): Promise<Runtime> {
    const runtime = await loadRuntime();
    const quick = { speed_step: 1.5, volume_step_db: 15, output_format: "source", pitch_hum_mode: "direct", graph_voice_range: "general", graph_recording_condition: "auto", graph_smoothness: "very_smooth", graph_voice_lock: "balanced", graph_connect_short_dropouts_ms: 240 };
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }, { ord: 2, files: ["c.wav"] }], toolbar: TOOLBAR, quick } as unknown as MountData);
    return runtime;
  }

  it("hums the field's file, says so and locks the toolbar until Python answers", async () => {
    const runtime = await mounted();
    expect(titleOf(button(0, "pitch-hum"))).toBe(TITLE);
    button(0, "pitch-hum").click();
    expect(commands()).toEqual([COMMAND]);
    expect(status(0).textContent).toBe("Rendering pitch hum...");
    expect(status(0).classList.contains("sae-spin")).toBe(true); // work in progress has the spinner
    expect(button(2, "pitch-hum").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Invalid data", code: "AQE-AUDIO-001" });
    expect(button(2, "pitch-hum").disabled).toBe(false);
  });

  it("the popover picks the field's own mode, and Hum it now uses it (F-SPL-01)", async () => {
    await mounted();
    open(0);
    expect(document.querySelector(".sae-menu")!.textContent).toContain("Turns speech into a pitch-preserving hum by removing consonants and vowel differences.");
    expect(["direct", "pitch_tier"].map((mode) => part(0, `preset-${mode}`).textContent)).toEqual(["Pitch-to-hum", "PitchTier"]);
    expect(part(0, "preset-direct").getAttribute("aria-checked")).toBe("true");
    part(0, "preset-pitch_tier").click();
    expect(part(0, "preset-pitch_tier").getAttribute("aria-checked")).toBe("true");
    expect(part(0, "run-pitch-hum").textContent).toBe("Hum it now");
    expect(part(0, "run-pitch-hum").title).toBe(TITLE);
    part(0, "run-pitch-hum").click();
    expect(commands()).toEqual([{ ...COMMAND, mode: "pitch_tier" }]);
    expect(document.querySelector(".sae-menu")).toBeNull();
  });

  it("Promote saves the mode, and other fields keep theirs (F-SPL-04)", async () => {
    await mounted();
    open(0);
    part(0, "preset-pitch_tier").click();
    part(0, "save-default").click();
    expect(commands()).toEqual([{ cmd: "defaults", note: "n1", ord: 0, values: { pitch_hum_mode: "pitch_tier" } }]);
    open(2);
    expect(part(2, "preset-direct").getAttribute("aria-checked")).toBe("true");
  });
});

describe("Convert and Folder (F-TB-08, F-TB-11, F-PLY-05)", () => {
  const TOOLBAR = ["play", "show-file", "convert", "undo", "settings"].map((command) => ({ command, mode: "text" }));
  const QUICK = { speed_step: 1.5, volume_step_db: 15, output_format: "mp3" };

  function commands(): Record<string, unknown>[] {
    return sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  }

  function part(ord: number, name: string): HTMLElement | null {
    return document.querySelector<HTMLElement>(`[data-testid="sae-split-${ord}-convert-${name}"]`);
  }

  function open(ord: number): HTMLElement {
    document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="convert"]`)!.click();
    return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-menu`)!;
  }

  async function mounted(quick: Record<string, unknown> = QUICK, toolbar: ToolbarButton[] = TOOLBAR as ToolbarButton[]): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.wav"] }, { ord: 2, files: ["c.wav"] }], toolbar, quick } as unknown as MountData);
    return runtime;
  }

  it("Folder asks Python to show the file and leaves the toolbar usable", async () => {
    await mounted();
    expect(titleOf(button(0, "show-file"))).toBe("Show the current audio file in its folder");
    button(0, "show-file").click();
    expect(commands()).toEqual([{ cmd: "reveal", note: "n1", ord: 0, file: 0 }]);
    expect(button(0, "convert").disabled).toBe(false);
  });

  it("Settings asks Python for its window and leaves the toolbar usable (F-TB-20)", async () => {
    await mounted();
    expect([button(0, "settings").textContent, titleOf(button(0, "settings"))]).toEqual(["Settings", "Open Snappy Audio Editor settings"]);
    expect(button(0, "settings").closest(".sae-split")).toBeNull();
    button(0, "settings").click();
    expect(commands()).toEqual([{ cmd: "settings", note: "n1", ord: 0 }]);
    expect(button(0, "convert").disabled).toBe(false);
  });

  it("Convert names the field's format, converts to it and locks the toolbar until Python answers", async () => {
    const runtime = await mounted();
    expect(titleOf(button(0, "convert"))).toBe("Create a new MP3 file");
    button(0, "convert").click();
    expect(commands()).toEqual([{ cmd: "convert", note: "n1", ord: 0, file: 0, format: "mp3" }]);
    expect(status(0).textContent).toBe("Converting to MP3...");
    expect(button(2, "convert").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Already in MP3 format." });
    expect(button(2, "convert").disabled).toBe(false);
    expect(status(0).textContent).toBe("Already in MP3 format.");
  });

  it("the popover picks the field's own format; other fields and the default stay (F-SPL-01)", async () => {
    await mounted();
    const menu = open(0);
    expect(menu.textContent).toContain("Converts to a different format.");
    const options = Array.from(menu.querySelectorAll<HTMLElement>("[data-sae-choice]"));
    expect(options.map((node) => node.textContent)).toEqual(["MP3", "M4A", "WAV", "FLAC"]);
    expect(options.map((node) => node.getAttribute("aria-checked"))).toEqual(["true", "false", "false", "false"]);
    expect(part(0, "preset-flac")!.title).toBe("Lossless and smaller than WAV. Good for archiving, but less portable than MP3.");
    part(0, "preset-flac")!.click();
    expect(part(0, "preset-flac")!.getAttribute("aria-checked")).toBe("true");
    expect(titleOf(button(0, "convert"))).toBe("Create a new FLAC file");
    expect(titleOf(button(2, "convert"))).toBe("Create a new MP3 file");
    button(0, "convert").click();
    expect(document.querySelector(".sae-menu")).toBeNull();
    expect(commands()).toEqual([{ cmd: "convert", note: "n1", ord: 0, file: 0, format: "flac" }]);
  });

  it("a new default is checked at once in the open popover of a field without its own format", async () => {
    const runtime = await mounted();
    open(0);
    runtime.receive({ type: "defaults", note: "n1", ord: 2, quick: { ...QUICK, output_format: "flac" }, play: { repeat: true, pause: 0 } });
    expect(part(0, "preset-flac")!.getAttribute("aria-checked")).toBe("true");
    expect(part(0, "preset-mp3")!.getAttribute("aria-checked")).toBe("false");
  });

  it("Promote saves the field's format; untouched fields follow it (F-SPL-04, F-SPL-06)", async () => {
    const runtime = await mounted();
    open(0);
    part(0, "preset-wav")!.click();
    part(0, "save-default")!.click();
    expect(commands()).toEqual([{ cmd: "defaults", note: "n1", ord: 0, values: { output_format: "wav" } }]);
    runtime.receive({ type: "defaults", note: "n1", ord: 0, quick: { ...QUICK, output_format: "wav" }, play: { repeat: true, pause: 0 } });
    expect(titleOf(button(2, "convert"))).toBe("Create a new WAV file");
  });

  it("a default of Same as source checks no format and says so in the tooltip, like the original", async () => {
    await mounted({ ...QUICK, output_format: "source" });
    expect(titleOf(button(0, "convert"))).toBe("Create a new file in another format: choose it in the menu beside this button");
    const menu = open(0);
    expect(Array.from(menu.querySelectorAll("[data-sae-choice]")).every((node) => node.getAttribute("aria-checked") === "false")).toBe(true);
  });

  it("the popover's Run converts to the field's format and closes it, like the original", async () => {
    await mounted();
    open(0);
    part(0, "preset-wav")!.click();
    const run = part(0, "run-convert")!;
    expect([run.textContent, run.title]).toEqual(["Run", "Create a new WAV file"]);
    run.click();
    expect(document.querySelector(".sae-menu")).toBeNull();
    expect(commands()).toEqual([{ cmd: "convert", note: "n1", ord: 0, file: 0, format: "wav" }]);
  });

  it("a field's format stays with its position on the next note, and a kept toolbar shows it", async () => {
    const runtime = await mounted();
    open(0);
    part(0, "preset-m4a")!.click();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["d.wav"] }], toolbar: TOOLBAR, quick: QUICK } as MountData);
    expect(titleOf(button(0, "convert"))).toBe("Create a new M4A file");
    runtime.mount({ note: "n3", fields: [{ ord: 0, files: ["d.wav"] }], toolbar: [{ command: "convert", mode: "icon" }], quick: QUICK } as MountData);
    expect(titleOf(button(0, "convert"))).toBe("Create a new M4A file");
    expect(button(0, "convert").getAttribute("aria-label")).toBe("Convert");
  });

  it("a file the page cannot play offers Convert to MP3 for that file (F-PLY-05)", async () => {
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
    vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", () => Promise.resolve({ status: 200 }));
    try {
      const runtime = await mounted();
      button(0, "play").click();
      const audio = document.querySelector<HTMLAudioElement>('.sae-controls[data-sae-ord="0"] audio')!;
      Object.defineProperty(audio, "error", { value: { code: 4 }, configurable: true });
      audio.dispatchEvent(new Event("error"));
      const action = await vi.waitFor(() => {
        const node = document.querySelector<HTMLButtonElement>('[data-testid="sae-convert-to-mp3-0"]');
        expect(node).not.toBeNull();
        return node!;
      });
      expect(action.textContent).toBe("Convert to MP3");
      expect(status(0).textContent).toContain("AQE-PLAYBACK-002");
      action.click();
      expect(commands()).toEqual([{ cmd: "convert", note: "n1", ord: 0, file: 0, format: "mp3", source: "a.wav" }]);
      expect(status(0).textContent).toBe("Converting to MP3...");
      expect(document.querySelector('[data-testid="sae-convert-to-mp3-0"]')).toBeNull();
      runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "The audio changed before conversion." });
      expect(button(0, "convert").disabled).toBe(false);
    } finally {
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    }
  });
});

describe("Share (F-TB-09)", () => {
  const TOOLBAR = ["play", "share", "undo"].map((command) => ({ command, mode: "text" }));
  const QUICK = { speed_step: 1.5, volume_step_db: 15, output_format: "source", share_target: "litterbox" };

  function commands(): Record<string, unknown>[] {
    return sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  }

  function part(ord: number, name: string): HTMLElement | null {
    return document.querySelector<HTMLElement>(`[data-testid="sae-split-${ord}-share-${name}"]`);
  }

  function open(ord: number): HTMLElement {
    document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="share"]`)!.click();
    return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-menu`)!;
  }

  async function mounted(quick: Record<string, unknown> = QUICK): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({
      note: "n1",
      fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }],
      toolbar: TOOLBAR,
      quick,
    } as unknown as MountData);
    return runtime;
  }

  it("uploads to the field's target and locks the toolbar until Python answers", async () => {
    const runtime = await mounted();
    expect(titleOf(button(0, "share"))).toBe("Share this file online and copy the link to the clipboard");
    button(0, "share").click();
    expect(commands()).toEqual([{ cmd: "share", note: "n1", ord: 0, file: 0, target: "litterbox" }]);
    expect(status(0).textContent).toBe("Sharing to Litterbox...");
    expect(button(1, "share").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Copied Litterbox link for a.mp3: https://x" });
    expect(button(1, "share").disabled).toBe(false);
  });

  it("the popover offers Catbox and Litterbox with the original's texts; the choice is the field's own", async () => {
    await mounted();
    const menu = open(0);
    expect(menu.textContent).toContain("Share this file online. The link will be copied to the clipboard.");
    const options = Array.from(menu.querySelectorAll<HTMLElement>("[data-sae-choice]"));
    expect(options.map((node) => [node.textContent, node.getAttribute("aria-checked")])).toEqual([
      ["Catbox", "false"],
      ["Litterbox (3 days)", "true"],
    ]);
    expect(part(0, "preset-catbox")!.title).toBe(
      "Permanent public upload while the Catbox service keeps it available.\nUse this when you want a link that should last.",
    );
    part(0, "preset-catbox")!.click();
    const run = part(0, "run-share")!;
    expect([run.textContent, run.title]).toEqual(["Upload and copy link", "Share this file online and copy the link to the clipboard"]);
    run.click();
    button(1, "share").click(); // still locked: nothing sent
    expect(commands()).toEqual([{ cmd: "share", note: "n1", ord: 0, file: 0, target: "catbox" }]);
    expect(status(0).textContent).toBe("Sharing to Catbox...");
  });

  it("Promote saves the target as the default (F-SPL-04)", async () => {
    await mounted();
    open(1);
    part(1, "preset-catbox")!.click();
    part(1, "save-default")!.click();
    expect(commands()).toEqual([{ cmd: "defaults", note: "n1", ord: 1, values: { share_target: "catbox" } }]);
  });
});

describe("Compress Audio (F-TB-12)", () => {
  const TOOLBAR = ["play", "reduce-size", "undo"].map((command) => ({ command, mode: "text" }));

  function commands(): Record<string, unknown>[] {
    return sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  }

  function part<T extends HTMLElement = HTMLElement>(ord: number, name: string): T {
    const node = document.querySelector<T>(`[data-testid="sae-split-${ord}-reduce-size-${name}"]`);
    expect(node, name).not.toBeNull();
    return node!;
  }

  function open(ord: number): HTMLElement {
    document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="reduce-size"]`)!.click();
    return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-menu`)!;
  }

  function openAdvanced(ord: number): HTMLDetailsElement {
    const details = part<HTMLDetailsElement>(ord, "size-reduction-advanced-params");
    details.open = true;
    details.dispatchEvent(new Event("toggle"));
    return details;
  }

  async function mounted(quick: Record<string, unknown> = {}): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({
      note: "n1",
      fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }],
      toolbar: TOOLBAR,
      quick,
    } as unknown as MountData);
    return runtime;
  }

  it("compresses with the field's level and caps, and names the level", async () => {
    const runtime = await mounted();
    expect(titleOf(button(0, "reduce-size"))).toBe("Compress audio with Normal compression");
    button(0, "reduce-size").click();
    expect(commands()).toEqual([
      { cmd: "compress", note: "n1", ord: 0, file: 0, mode: "normal", bitrate_kbps: 64, sample_rate_hz: 32000, channels: 1 },
    ]);
    expect(status(0).textContent).toBe("Compressing audio with Normal compression...");
    expect(button(1, "reduce-size").disabled).toBe(true);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "idle", text: "" });
    expect(button(1, "reduce-size").disabled).toBe(false);
  });

  it("the popover offers the three levels; a level resets the caps to its own (F-OPS-18)", async () => {
    await mounted();
    const menu = open(0);
    expect(menu.textContent).toContain("Compresses to MP3 by reducing bitrate, sample rate, or channels when that is safe.");
    const levels = () =>
      Array.from(menu.querySelectorAll<HTMLElement>("[data-sae-choice]")).map((node) => [node.textContent, node.getAttribute("aria-checked")]);
    expect(levels()).toEqual([
      ["Gentle", "false"],
      ["Normal", "true"],
      ["Aggressive", "false"],
    ]);
    expect(part(0, "preset-gentle").title).toBe("Keeps stereo and normal sample rates when possible.\nBest when you only need modest savings.");
    expect(part<HTMLInputElement>(0, "size-reduction-bitrate-kbps").value).toBe("64");
    part(0, "preset-aggressive").click();
    expect(levels()[2]).toEqual(["Aggressive", "true"]);
    expect(titleOf(button(0, "reduce-size"))).toBe("Compress audio with Aggressive compression");
    expect(part<HTMLInputElement>(0, "size-reduction-bitrate-kbps").value).toBe("40");
    expect(part<HTMLSelectElement>(0, "size-reduction-sample-rate-hz").value).toBe("22050");
    expect(part<HTMLSelectElement>(0, "size-reduction-channels").value).toBe("1");
    expect(titleOf(button(1, "reduce-size"))).toBe("Compress audio with Normal compression");
  });

  it("Advanced Params caps are the field's own, clamped, and the run button uses them", async () => {
    await mounted();
    open(0);
    const bitrate = part<HTMLInputElement>(0, "size-reduction-bitrate-kbps");
    expect([bitrate.min, bitrate.max]).toEqual(["16", "320"]);
    bitrate.value = "999";
    bitrate.dispatchEvent(new Event("change", { bubbles: true }));
    expect(bitrate.value).toBe("320");
    const rate = part<HTMLSelectElement>(0, "size-reduction-sample-rate-hz");
    expect(Array.from(rate.options).map((option) => option.value)).toEqual(
      ["8000", "11025", "12000", "16000", "22050", "24000", "32000", "44100", "48000"],
    );
    rate.value = "44100";
    rate.dispatchEvent(new Event("change", { bubbles: true }));
    const channels = part<HTMLSelectElement>(0, "size-reduction-channels");
    expect(Array.from(channels.options).map((option) => [option.value, option.textContent])).toEqual([["1", "Mono"], ["2", "Stereo"]]);
    channels.value = "2";
    channels.dispatchEvent(new Event("change", { bubbles: true }));
    const run = part(0, "run-reduce-size");
    expect([run.textContent, run.title]).toEqual(["Run", "Compress audio with Normal compression"]);
    run.click();
    expect(commands()).toEqual([
      { cmd: "compress", note: "n1", ord: 0, file: 0, mode: "normal", bitrate_kbps: 320, sample_rate_hz: 44100, channels: 2 },
    ]);
  });

  it("opening Advanced Params asks Python for the source info once per file", async () => {
    const runtime = await mounted();
    open(0);
    openAdvanced(0);
    expect(commands()).toEqual([{ cmd: "source-info", note: "n1", ord: 0, file: 0 }]);
    expect(part(0, "size-reduction-source-metadata-loading").textContent).toBe("Loading source info...");
    const text = "Current: 320 kbps, 44100 Hz, channels 2, size 1.2 MB (1,234,567 bytes)";
    runtime.receive({ type: "source-info", note: "n1", ord: 0, file: 0, text, error: false });
    expect(part(0, "size-reduction-source-metadata").textContent).toBe(text);
    open(0); // closes
    open(0);
    openAdvanced(0);
    expect(part(0, "size-reduction-source-metadata").textContent).toBe(text);
    expect(commands()).toHaveLength(1);
    open(1);
    openAdvanced(1);
    runtime.receive({ type: "source-info", note: "n1", ord: 1, file: 0, text: "Could not inspect source info.", error: true });
    expect(part(1, "size-reduction-source-metadata-error").textContent).toBe("Could not inspect source info.");
  });

  it("Promote saves the level and all three caps at once (F-SPL-04)", async () => {
    await mounted();
    open(1);
    part(1, "preset-gentle").click();
    part(1, "save-default").click();
    expect(commands()).toEqual([
      {
        cmd: "defaults",
        note: "n1",
        ord: 1,
        values: {
          size_reduction_mode: "gentle",
          size_reduction_bitrate_kbps: 96,
          size_reduction_sample_rate_hz: 44100,
          size_reduction_channels: 2,
        },
      },
    ]);
  });

  it("fields the user has not touched follow new defaults", async () => {
    const runtime = await mounted();
    open(0);
    part(0, "preset-aggressive").click();
    open(0);
    const quick = {
      speed_step: 1.5, volume_step_db: 15, output_format: "source", share_target: "litterbox",
      size_reduction_mode: "gentle", size_reduction_bitrate_kbps: 96, size_reduction_sample_rate_hz: 44100, size_reduction_channels: 2,
    };
    runtime.receive({ type: "defaults", note: "n1", ord: 1, quick, play: { repeat: true, pause: 0 } });
    expect(titleOf(button(0, "reduce-size"))).toBe("Compress audio with Aggressive compression");
    expect(titleOf(button(1, "reduce-size"))).toBe("Compress audio with Gentle compression");
  });
});

describe("menus load on first use (P12, SPEC §5.3)", () => {
  const lazyScripts = () => Array.from(document.head.querySelectorAll<HTMLScriptElement>("script")).filter((node) => node.src.endsWith("editor-lazy.js"));
  const toggle = (ord: number, kind: string) => document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-menu="${kind}"]`)!;

  it("mounts without the menus, fetches them once at the first toggle and opens that menu when they arrive", async () => {
    const runtime = await loadRuntime(false);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    expect(lazyScripts()).toHaveLength(0);
    toggle(0, "speed").click();
    toggle(0, "speed").click();
    expect(lazyScripts()).toHaveLength(1);
    expect(document.querySelector(".sae-menu")).toBeNull();
    await import("../src/editor/lazy");
    lazyScripts()[0].dispatchEvent(new Event("load"));
    expect(document.querySelector('[data-testid="sae-split-0-speed-value"]')).not.toBeNull();
    expect(toggle(0, "speed").getAttribute("aria-expanded")).toBe("true");
  });

  it("drops a menu asked for on a note that is gone by the time the menus arrive", async () => {
    const runtime = await loadRuntime(false);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    toggle(0, "play").click();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["b.mp3"] }] });
    await import("../src/editor/lazy");
    lazyScripts()[0].dispatchEvent(new Event("load"));
    expect(document.querySelector(".sae-menu")).toBeNull();
    toggle(0, "play").click();
    expect(document.querySelector(".sae-menu")).not.toBeNull();
    expect(lazyScripts()).toHaveLength(1);
  });

  it("starts fetching the menus when the pointer reaches a toolbar, so the click finds them loaded", async () => {
    const runtime = await loadRuntime(false);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    document.querySelector(".field")!.dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect(lazyScripts()).toHaveLength(0);
    button(0, "faster").dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect(lazyScripts()).toHaveLength(1);
  });

  it("a click on Help before they arrived opens it when they do", async () => {
    const runtime = await loadRuntime(false);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }] });
    document.querySelector<HTMLElement>(".sae-help")!.click();
    await import("../src/editor/lazy");
    lazyScripts()[0].dispatchEvent(new Event("load"));
    expect(document.querySelector(".sae-help-body")).not.toBeNull();
  });
});

describe("Tooltips and Help (F-STA-02, F-STA-03)", () => {
  const bubble = () => document.querySelector<HTMLElement>(".sae-tooltip:not([hidden])")?.textContent ?? null;
  const reach = (node: Element) => node.dispatchEvent(new Event("pointerover", { bubbles: true }));

  async function mounted(): Promise<Runtime> {
    document.querySelectorAll(".sae-tooltip").forEach((node) => node.remove());
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }] });
    reach(controls()[0]);
    return runtime;
  }

  it("a button's tooltip names it and says what it does, at once; its title is back when the pointer leaves", async () => {
    await mounted();
    const folder = button(0, "show-file");
    reach(folder);
    expect(bubble()).toBe("Folder\nShow the current audio file in its folder");
    expect(folder.hasAttribute("title")).toBe(false); // else the browser shows its own too
    reach(document.body);
    expect(bubble()).toBeNull();
    expect(folder.title).toBe("Show the current audio file in its folder");
  });

  it("a disabled button says why: nothing to undo, or an edit is running", async () => {
    const runtime = await mounted();
    reach(button(0, "undo"));
    expect(bubble()).toBe("Undo\nUndo the last action and restore the previous file\n\nNothing to undo yet");
    button(1, "faster").click();
    reach(button(0, "slower"));
    expect(bubble()).toBe("Slower\nCreate a new file with slower audio\n\nWait for the current audio operation to finish.");
    runtime.receive({ type: "status", note: "n1", ord: 1, kind: "info", text: "" });
    await vi.waitFor(() => expect(bubble()).toBe("Slower\nCreate a new file with slower audio")); // under the resting pointer
  });

  it("the focus that comes back after an edit shows none", async () => {
    const runtime = await mounted();
    button(0, "slower").focus();
    expect(bubble()).not.toBeNull(); // as by Tab
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    button(0, "slower").click();
    button(0, "slower").blur(); // as a browser does with a disabled button
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "" });
    expect(document.activeElement).toBe(button(0, "slower"));
    expect(bubble()).toBeNull();
    reach(button(0, "slower"));
    expect(bubble()).not.toBeNull();
  });

  it("a click or a key hides it until the pointer comes back", async () => {
    await mounted();
    reach(button(0, "slower"));
    document.body.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    expect(bubble()).toBeNull();
    reach(document.body);
    reach(button(0, "slower"));
    expect(bubble()).not.toBeNull();
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true }));
    expect(bubble()).toBeNull();
  });

  it("an option in a popover has one too, and a menu toggle has none", async () => {
    await mounted();
    const toggle = document.querySelector<HTMLElement>('[data-sae-menu="share"]')!;
    reach(toggle);
    expect(bubble()).toBeNull();
    toggle.click();
    reach(document.querySelector('[data-testid="sae-split-0-share-preset-catbox"]')!);
    expect(bubble()).toMatch(/^Catbox\nPermanent public upload/);
  });

  it("Help opens under the buttons, also while an edit runs, and is closed again on the next note", async () => {
    const runtime = await mounted();
    const help = () => document.querySelector<HTMLButtonElement>('.sae-controls[data-sae-ord="0"] .sae-help')!;
    button(0, "faster").click();
    expect(help().disabled).toBe(false);
    help().click();
    const body = help().nextElementSibling!;
    expect(help().getAttribute("aria-expanded")).toBe("true");
    expect(Array.from(body.querySelectorAll("h4"), (node) => node.textContent)).toEqual(["Graph and regions", "Buttons", "Your own voice", "Good to know", "Resources"]);
    expect(Array.from(body.querySelectorAll(".sae-help-item > .sae-help-command"), (node) => node.textContent)).toEqual([
      "Play", "Graph", "Folder", "Share", "Copy to field", "Convert", "Compress Audio", "Shorten Pauses", "Pitch Hum", "Denoise", "Slower", "Faster", "Volume -", "Volume +", "Same Loudness", "Undo", "Redo", "Preset", "Markers", "Record", "Play yours", "Share yours", "Show yours", "Settings", "Copy Region", "Delete Region / Delete the rest",
    ]);
    expect(body.querySelector("a")!.href).toBe("https://ganqqwerty.github.io/anki-audio-tools/go/video-play/");
    help().click();
    expect(document.querySelector(".sae-help-body")).toBeNull();
    help().click();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["b.mp3"] }] });
    expect(document.querySelector(".sae-help-body")).toBeNull();
    expect(help().getAttribute("aria-expanded")).toBe("false");
  });
});

describe("Several files in one field (SPEC C8)", () => {
  function commands(): Record<string, unknown>[] {
    return sent.map((message) => JSON.parse(message.slice("snappy:".length)));
  }

  function chip(ord = 0): HTMLButtonElement | null {
    // Every toolbar has the chip; a field with one file keeps it hidden (P1).
    return document.querySelector<HTMLButtonElement>(
      `.sae-controls[data-sae-ord="${ord}"] [data-sae-split="file"]:not([hidden]) > [data-sae-menu="file"]`,
    );
  }

  function painted(): Promise<void> {
    return new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
  }

  function choices(ord = 0): HTMLButtonElement[] {
    return Array.from(document.querySelectorAll<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-file]`));
  }

  function pick(index: number, ord = 0): void {
    chip(ord)!.click();
    choices(ord)[index].click();
  }

  function fakeAudio(): string[] {
    const calls: string[] = [];
    const proto = window.HTMLMediaElement.prototype;
    let paused = true;
    vi.spyOn(proto, "play").mockImplementation(function (this: HTMLMediaElement) {
      calls.push(`play ${this.getAttribute("src")}`);
      paused = false;
      return Promise.resolve();
    });
    vi.spyOn(proto, "pause").mockImplementation(() => {
      calls.push("pause");
      paused = true;
    });
    vi.spyOn(proto, "paused", "get").mockImplementation(() => paused);
    return calls;
  }

  async function mounted(files = ["a.mp3", "b.ogg"]): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files }, { ord: 1, files: ["c.mp3"] }] });
    return runtime;
  }

  it("a field with one file has no picker", async () => {
    await mounted();
    expect(controls()).toHaveLength(2);
    expect(chip(1)).toBeNull();
  });

  it("a field with several files gets one toolbar whose chip, first in it, starts on the first file", async () => {
    await mounted();
    const root = controls()[0];
    expect(root.dataset.saeSource).toBe("a.mp3");
    expect(chip()!.textContent).toBe("1/2 a.mp3 ▾");
    expect(chip()!.title).toBe("a.mp3");
    expect(chip()!.getAttribute("aria-haspopup")).toBe("menu");
    expect(root.firstElementChild!.contains(chip())).toBe(true);
  });

  it("a long name is cut in the middle; the tooltip has it whole", async () => {
    const long = "a_very_long_sentence_recording_name_from_the_deck__aqe_20261220.mp3";
    await mounted([long, "b.ogg"]);
    const text = chip()!.textContent!;
    expect(text.startsWith("1/2 a_very_long")).toBe(true);
    expect(text.endsWith("20261220.mp3 ▾")).toBe(true);
    expect(text).toContain("…");
    expect(text.length).toBeLessThan(40);
    expect(chip()!.title).toBe(long);
  });

  it("a name that just fits is shown whole", async () => {
    await mounted(["recording_of_a_sentence1.mp3", "b.ogg"]);
    expect(chip()!.textContent).toBe("1/2 recording_of_a_sentence1.mp3 ▾");
  });

  it("the menu lists the files with the current one checked; picking one moves every command to it", async () => {
    await mounted();
    chip()!.click();
    expect(choices().map((node) => [node.textContent, node.getAttribute("role"), node.getAttribute("aria-checked")])).toEqual([
      ["1 a.mp3", "menuitemradio", "true"],
      ["2 b.ogg", "menuitemradio", "false"],
    ]);
    choices()[1].click();
    expect(choices()).toEqual([]);
    expect(chip()!.textContent).toBe("2/2 b.ogg ▾");
    expect(controls()[0].dataset.saeSource).toBe("b.ogg");
    button(0, "show-file").click();
    expect(commands()).toEqual([{ cmd: "reveal", note: "n1", ord: 0, file: 1 }]);
    sent = [];
    button(0, "faster").click();
    expect(commands()).toEqual([{ cmd: "edit", note: "n1", ord: 0, file: 1, op: "faster", value: 1.5 }]);
  });

  it("each file has its own history; the buttons show the picked file's", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 1, undo: ["Increased speed to x1.5."], redo: [] });
    expect(button(0, "undo").disabled).toBe(true);
    pick(1);
    expect(button(0, "undo").disabled).toBe(false);
    button(0, "undo").click();
    expect(commands()).toEqual([{ cmd: "history", note: "n1", ord: 0, file: 1, direction: "undo", steps: 1 }]);
  });

  it("an edit's result goes to its own file, and the chip names the new file", async () => {
    const runtime = await mounted();
    pick(1);
    button(0, "faster").click();
    expect(chip()!.disabled).toBe(true);
    runtime.receive({
      type: "field",
      note: "n1",
      ord: 0,
      file: 1,
      filename: "b2.mp3",
      html: "[sound:a.mp3] [sound:b2.mp3]",
      text: "Increased speed to x1.5.",
    });
    expect(chip()!.disabled).toBe(false);
    expect(chip()!.textContent).toBe("2/2 b2.mp3 ▾");
    expect(controls()[0].dataset.saeSource).toBe("b2.mp3");
    pick(0);
    expect(chip()!.textContent).toBe("1/2 a.mp3 ▾");
  });

  it("picking another file stops playback, and Play then plays that file", async () => {
    const calls = fakeAudio();
    await mounted();
    button(0, "play").click();
    pick(1);
    expect(calls).toEqual(["play a.mp3", "pause"]);
    expect(button(0, "play").textContent).toBe("Play");
    button(0, "play").click();
    expect(calls[calls.length - 1]).toBe("play b.ogg");
  });

  it("the chip is locked while any field's edit runs", async () => {
    const runtime = await mounted();
    button(1, "faster").click();
    expect(chip()!.disabled).toBe(true);
    chip()!.click();
    expect(choices()).toEqual([]);
    runtime.receive({ type: "status", note: "n1", ord: 1, kind: "error", text: "x" });
    expect(chip()!.disabled).toBe(false);
  });

  it("a hand edit keeps the picked file where it moved, else file 1; one file left drops the chip", async () => {
    const runtime = await mounted();
    pick(1);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["new.wav", "a.mp3", "b.ogg"] });
    expect(chip()!.textContent).toBe("3/3 b.ogg ▾");
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["new.wav", "a.mp3"] });
    expect(chip()!.textContent).toBe("1/2 new.wav ▾");
    expect(controls()[0].dataset.saeSource).toBe("new.wav");
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["a.mp3"] });
    expect(chip()).toBeNull();
    expect(controls()[0].dataset.saeSource).toBe("a.mp3");
    runtime.receive({ type: "source", note: "n1", ord: 1, files: ["c.mp3", "d.mp3"] });
    expect(chip(1)!.textContent).toBe("1/2 c.mp3 ▾");
  });

  it("a hand edit clears the histories until Python sends each file's again", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["x"], redo: [] });
    expect(button(0, "undo").disabled).toBe(false);
    runtime.receive({ type: "source", note: "n1", ord: 0, files: ["b.ogg", "a.mp3"] });
    expect(chip()!.textContent).toBe("2/2 a.mp3 ▾");
    expect(button(0, "undo").disabled).toBe(true);
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 1, undo: ["x"], redo: [] });
    expect(button(0, "undo").disabled).toBe(false);
  });

  it("keeps a second file's history that arrives before the field, for when it is picked", async () => {
    document.body.innerHTML = "";
    window.__snappyQ = [{ note: "n1", fields: [{ ord: 0, files: ["a.mp3", "b.ogg"] }] }];
    (window as unknown as { __snappyE: unknown[] }).__snappyE = [
      { type: "history", note: "n1", ord: 0, file: 1, undo: ["Increased speed to x1.5."], redo: [] },
    ];
    await loadRuntime();
    fieldsPage(1);
    await Promise.resolve();
    expect(button(0, "undo").disabled).toBe(true);
    pick(1);
    expect(button(0, "undo").disabled).toBe(false);
  });

  it("the next note starts on its first file, also in a kept toolbar", async () => {
    const runtime = await mounted();
    pick(1);
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["a.mp3", "b.ogg"] }, { ord: 1, files: ["c.mp3"] }] });
    expect(chip()!.textContent).toBe("1/2 a.mp3 ▾");
    expect(document.querySelectorAll('.sae-controls[data-sae-ord="0"] [data-sae-menu="file"]')).toHaveLength(1);
    runtime.mount({ note: "n3", fields: [{ ord: 0, files: ["z.mp3"] }, { ord: 1, files: ["c.mp3"] }] });
    expect(controls()[0].dataset.saeSource).toBe("z.mp3");
    await painted();
    expect(chip()).toBeNull();
  });

  it("a kept toolbar shows or hides the chip with the new note, not a frame later", async () => {
    const runtime = await mounted();
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["c.mp3", "d.mp3"] }] });
    expect(chip()).toBeNull();
    expect(chip(1)!.textContent).toBe("1/2 c.mp3 ▾");
  });

  it("the chip opens the menus even before editor-lazy.js has loaded", async () => {
    const runtime = await loadRuntime(false);
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3", "b.ogg"] }] });
    chip()!.click();
    expect(document.head.querySelector("script")).not.toBeNull();
  });
});

describe("while the audio engine is still being downloaded (SPEC §7)", () => {
  const NOTE = "Downloading audio engine… 42%";
  const mounted = async (files = ["a.mp3"]) => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files }] });
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Faster"], redo: [] });
    return runtime;
  };
  const menu = (kind: string) => document.querySelector<HTMLButtonElement>(`[data-sae-menu="${kind}"]`)!;

  it("each field says so, and only what works without the engine can be pressed", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "engine", text: NOTE });
    expect(message(0)).toBe(NOTE);
    for (const command of ["faster", "denoise", "graph", "preset", "convert", "record-voice"]) expect(button(0, command).disabled, command).toBe(true);
    expect(menu("denoise").disabled).toBe(true);
    for (const command of ["play", "undo", "share", "show-file", "settings"]) expect(button(0, command).disabled, command).toBe(false);
    expect(menu("play").disabled).toBe(false);
  });

  it("a disabled button's tooltip says it", async () => {
    document.querySelectorAll(".sae-tooltip").forEach((node) => node.remove());
    const runtime = await mounted();
    runtime.receive({ type: "engine", text: NOTE });
    for (const node of [controls()[0], button(0, "faster")]) node.dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect(document.querySelector(".sae-tooltip:not([hidden])")?.textContent).toBe(`Faster\nCreate a new file with faster audio\n\n${NOTE}`);
  });

  it("the next note says it too, and all comes back once the engine is there", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "engine", text: NOTE });
    runtime.mount({ note: "n2", fields: [{ ord: 0, files: ["b.mp3"] }, { ord: 1, files: ["c.mp3"] }] });
    expect([message(0), message(1), button(1, "faster").disabled]).toEqual([NOTE, NOTE, true]);
    runtime.mount({ note: "n3", fields: [{ ord: 0, files: ["b.mp3"] }] });
    runtime.receive({ type: "engine", text: "" });
    runtime.mount({ note: "n4", fields: [{ ord: 0, files: ["b.mp3"] }, { ord: 1, files: ["c.mp3"] }] });
    for (const ord of [0, 1]) expect([message(ord), button(ord, "faster").disabled, button(ord, "undo").disabled]).toEqual(["", false, true]);
  });

  it("an undo meanwhile unlocks no more than it should, and keeps its own message", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "engine", text: NOTE });
    button(0, "undo").click();
    runtime.receive({ type: "status", note: "n1", ord: 0, file: 0, kind: "success", text: "Undid: Faster" });
    expect(button(0, "faster").disabled).toBe(true);
    runtime.receive({ type: "engine", text: "Downloading audio engine… 43%" });
    expect(message(0)).toBe("Undid: Faster");
  });

  it("graphs that show by themselves are drawn once the engine is there", async () => {
    const runtime = await loadRuntime();
    runtime.receive({ type: "engine", text: NOTE });
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }], graph: true } as MountData);
    const asked = () => sent.filter((each) => each.includes('"analyze"')).length;
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(asked()).toBe(0);
    runtime.receive({ type: "engine", text: "" });
    expect(asked()).toBe(1);
  });
});

describe("Copy to field and Same Loudness (SPEC C17, C18)", () => {
  const items = () => Array.from(document.querySelectorAll<HTMLElement>(".sae-menu [role^=menuitem]"));
  const mounted = async (...names: string[]) => {
    (window as { __snappyC?: object }).__snappyC = { names };
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }], test: true });
    sent.length = 0;
    return runtime;
  };
  const commands = () => sent.map((message) => JSON.parse(message.slice("snappy:".length)) as Record<string, unknown>);

  it("copies the file into the field picked in the button's list, which then has a toolbar", async () => {
    const runtime = await mounted("Front", "Back", "Extra");
    button(0, "copy-file").click();
    expect(items().map((node) => node.textContent)).toEqual(["Back", "Extra"]);
    items()[0].click();
    expect(commands()).toEqual([{ cmd: "copy-file", note: "n1", ord: 0, file: 0, to: 1 }]);
    expect(controls()[0].dataset.busy).toBe("true");
    runtime.receive({ type: "source", note: "n1", ord: 1, files: ["a.mp3"], html: "[sound:a.mp3]" });
    runtime.receive({ type: "history", note: "n1", ord: 1, file: 0, undo: ["Faster"], redo: [] });
    expect(controls().map((node) => [node.dataset.saeOrd, node.dataset.saeSource, node.previousElementSibling?.getAttribute("data-index")])).toEqual([
      ["0", "a.mp3", "0"],
      ["1", "a.mp3", "1"],
    ]);
    expect(button(1, "undo").disabled).toBe(true); // locked like the others until the copy is done
    const copied = { ord: 1, name: "a.mp3" };
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Copied a.mp3 into Back.", copied });
    expect(controls().map((node) => node.dataset.busy)).toEqual([undefined, undefined]);
    expect(button(1, "undo").disabled).toBe(false);
    expect(message(0)).toBe("Copied a.mp3 into Back.");
    const remove = status(0).querySelector("button")!;
    expect(remove.textContent).toBe("Remove again");
    remove.click();
    expect(commands()[1]).toEqual({ cmd: "remove-copy", note: "n1", ord: 0, copied });
    expect(controls()[0].dataset.busy).toBe("true");
    runtime.receive({ type: "source", note: "n1", ord: 1, files: [], html: "" });
    expect(controls().map((node) => node.dataset.saeOrd)).toEqual(["0"]); // as before the copy
  });

  it("says so when the note has no other field", async () => {
    await mounted("Front");
    button(0, "copy-file").click();
    expect(items()).toEqual([]);
    expect(document.querySelector(".sae-menu")!.textContent).toBe("This note has no other field.");
  });

  it("asks for the same loudness, and locks the toolbar until Python answers", async () => {
    await mounted("Front");
    button(0, "loudness").click();
    expect(message(0)).toBe("Measuring loudness...");
    expect(commands()).toEqual([{ cmd: "loudness", note: "n1", ord: 0, file: 0 }]);
    expect(controls()[0].dataset.busy).toBe("true");
  });
});

describe("Stop (SPEC C32)", () => {
  const stop = () => controls()[0].querySelector<HTMLButtonElement>('[data-testid="sae-stop-0"]');
  const commands = (cmd: string) => sent.map((message) => JSON.parse(message.slice("snappy:".length)) as Record<string, unknown>).filter((command) => command.cmd === cmd);
  const mounted = async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }], test: true } as MountData);
    button(0, "faster").dispatchEvent(new Event("pointerover", { bubbles: true })); // brings the menus
    sent.length = 0;
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    return runtime;
  };
  afterEach(() => void vi.useRealTimers());

  it("comes to an edit that takes long, stays when its status changes, and goes with it", async () => {
    const runtime = await mounted();
    button(0, "faster").click();
    expect(stop()).toBeNull();
    vi.advanceTimersByTime(1000);
    expect(stop()!.textContent).toBe("Stop");
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "processing", text: "ffmpeg ..." });
    stop()!.click();
    expect(commands("stop")).toEqual([{ cmd: "stop", note: "n1", ord: 0 }]);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Stopped. The note is as it was." });
    expect([stop(), button(0, "faster").disabled]).toEqual([null, false]);
    button(0, "faster").click();
    vi.advanceTimersByTime(500);
    expect(stop()).toBeNull(); // the wait begins anew
  });

  it("comes also while another field's graph is drawn by itself (F-GRA-09)", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }], test: true } as MountData);
    button(0, "faster").dispatchEvent(new Event("pointerover", { bubbles: true }));
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const other = (kind: string, text: string) => runtime.receive({ type: "status", note: "n1", ord: 1, kind, text } as Parameters<typeof runtime.receive>[0]);
    other("processing", "Analyzing...");
    button(0, "faster").click();
    vi.advanceTimersByTime(500);
    other("processing", "Still analyzing...");
    vi.advanceTimersByTime(500);
    expect(stop()).not.toBeNull();
  });

  it("a word on something beside the work ends no lock", async () => {
    const runtime = await mounted();
    const aside = { type: "status", note: "n1", ord: 0, kind: "info", text: "Closed settings.", aside: true } as const;
    runtime.receive(aside);
    expect(controls()[0].querySelector(".sae-status")!.textContent).toBe("Closed settings.");
    button(0, "faster").click();
    const working = controls()[0].querySelector(".sae-status")!.textContent;
    runtime.receive(aside);
    expect(button(0, "faster").disabled).toBe(true);
    expect(controls()[0].querySelector(".sae-status")!.textContent).toBe(working);
  });

  it("is not there for an upload, which cannot be taken back, but for the edit after it", async () => {
    const runtime = await mounted();
    button(0, "share").click();
    vi.advanceTimersByTime(5000);
    expect(stop()).toBeNull();
    runtime.key("stop");
    expect(commands("stop")).toEqual([]);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Shared." });
    button(0, "faster").click();
    vi.advanceTimersByTime(1000);
    expect(stop()).not.toBeNull();
    runtime.key("stop");
    expect(commands("stop")).toHaveLength(1);
  });
});

describe("Keyboard shortcuts (SPEC C20)", () => {
  const mounted = async (toolbar?: ToolbarButton[]) => {
    (window as { __snappyC?: object }).__snappyC = { names: ["Front", "Back"], keys: { play: "Ctrl+Shift+Space", undo: "Ctrl+Shift+Z" } };
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, files: ["a.mp3"] }, { ord: 1, files: ["b.mp3"] }], test: true, ...(toolbar && { toolbar }) } as MountData);
    sent.length = 0;
    return runtime;
  };
  const commands = () => sent.map((message) => JSON.parse(message.slice("snappy:".length)) as Record<string, unknown>);

  it("run the button of the field being typed in, else of the first one with audio", async () => {
    const runtime = await mounted();
    runtime.key("faster");
    expect(commands()).toEqual([expect.objectContaining({ cmd: "edit", op: "faster", ord: 0 })]);
    runtime.key("slower"); // locked while the first one runs
    expect(sent.length).toBe(1);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "Done." });
    const typing = document.querySelectorAll<HTMLElement>(".field-container")[1];
    typing.tabIndex = 0;
    typing.focus();
    runtime.key("slower");
    expect(commands()[1]).toMatchObject({ cmd: "edit", op: "slower", ord: 1 });
  });

  it("work for a hidden button too, unless it could not do anything", async () => {
    const runtime = await mounted([{ command: "play", mode: "icon" }] as ToolbarButton[]);
    const before = controls()[0].innerHTML;
    runtime.key("undo"); // nothing to undo
    runtime.key("delete-selection"); // nothing is selected
    expect(sent).toEqual([]);
    runtime.receive({ type: "history", note: "n1", ord: 0, file: 0, undo: ["Faster"], redo: [] });
    runtime.key("undo");
    expect(commands()).toEqual([expect.objectContaining({ cmd: "history", direction: "undo", steps: 1, ord: 0 })]);
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "info", text: "" });
    runtime.key("copy-file");
    const list = document.querySelector<HTMLElement>(".sae-menu")!;
    expect(list.textContent).toContain("Back");
    list.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(controls()[0].querySelectorAll("[data-sae-command]").length).toBe(before.split("data-sae-command").length - 1);
  });

  it("show in the tooltip of their button", async () => {
    document.querySelectorAll(".sae-tooltip").forEach((node) => node.remove());
    await mounted();
    controls()[0].dispatchEvent(new Event("pointerover", { bubbles: true }));
    button(0, "play").dispatchEvent(new Event("pointerover", { bubbles: true }));
    expect(document.querySelector(".sae-tooltip")!.textContent).toContain("(Ctrl+Shift+Space)");
  });
});
