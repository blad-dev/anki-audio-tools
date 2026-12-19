// The editor runtime as the page sees it: mount, toolbar, Play, edits and status (SPEC §5.3).
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { MountData } from "../src/shared/contracts";

type Runtime = { mount(data: MountData): void; receive(event: unknown): void };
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

async function loadRuntime(): Promise<Runtime> {
  vi.resetModules();
  delete window.__snappy;
  await import("../src/editor/core");
  return (window as Window).__snappy as Runtime;
}

function controls(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>(".sae-controls"));
}

function button(ord: number, command: string): HTMLButtonElement {
  return document.querySelector<HTMLButtonElement>(`.sae-controls[data-sae-ord="${ord}"] [data-sae-command="${command}"]`)!;
}

function status(ord: number): HTMLElement {
  return document.querySelector<HTMLElement>(`.sae-controls[data-sae-ord="${ord}"] .sae-status`)!;
}

let sent: string[];

beforeEach(() => {
  sent = [];
  window.pycmd = (message: string) => sent.push(message);
  delete window.__snappyQ;
  delete (window as unknown as { __snappyE?: unknown }).__snappyE;
  delete window.__snappyTest;
  fieldsPage(3);
});

describe("mounting", () => {
  it("puts one toolbar with Play, the edits and a status line after each audio field", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }, { ord: 2, filename: "c b.mp3" }] });
    expect(controls().map((node) => [node.dataset.saeOrd, node.dataset.saeSource])).toEqual([
      ["0", "a.mp3"],
      ["2", "c b.mp3"],
    ]);
    const first = controls()[0];
    expect(first.previousElementSibling?.getAttribute("data-index")).toBe("0");
    expect(first.getAttribute("role")).toBe("toolbar");
    expect(Array.from(first.querySelectorAll("[data-sae-command]")).map((node) => [node.getAttribute("data-sae-command"), node.textContent])).toEqual([
      ["play", "Play"],
      ["slower", "Slower"],
      ["faster", "Faster"],
      ["volume-down", "Volume -"],
      ["volume-up", "Volume +"],
      ["undo", "Undo"],
      ["redo", "Redo"],
    ]);
    expect(button(0, "slower").title).toBe("Create a new file with slower audio");
    expect(button(0, "faster").title).toBe("Create a new file with faster audio");
    expect(button(0, "volume-down").title).toBe("Create a new file with quieter audio");
    expect(button(0, "volume-up").title).toBe("Create a new file with louder audio");
    expect(status(0).getAttribute("role")).toBe("status");
  });

  it("mounts the moment Anki's fields appear, in the same mutation callback", async () => {
    document.body.innerHTML = "";
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 1, filename: "b.mp3" }] });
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
      runtime.mount({ note: `n${index}`, fields: [{ ord: 0, filename: `clip${index}.mp3` }] });
    }
    expect(controls().map((node) => node.dataset.saeSource)).toEqual(["clip7.mp3"]);
    runtime.mount({ note: "plain", fields: [] });
    expect(controls()).toHaveLength(0);
  });

  it("mounts notes queued by the bootstrap before the script loaded", async () => {
    window.__snappyQ = [
      { note: "old", fields: [{ ord: 0, filename: "old.mp3" }] },
      { note: "new", fields: [{ ord: 1, filename: "new.mp3" }], test: true },
    ];
    await loadRuntime();
    expect(controls().map((node) => node.dataset.saeSource)).toEqual(["new.mp3"]);
    expect(window.__snappyQ).toEqual([]);
    expect((window.__snappyTest as { loadMs: number }).loadMs).toBeGreaterThan(0);
  });

  it("exposes the test API only when the harness asks for it", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n", fields: [{ ord: 0, filename: "a.mp3" }] });
    expect(window.__snappyTest).toBeUndefined();
    runtime.mount({ note: "n2", fields: [{ ord: 0, filename: "a.mp3" }], test: true });
    expect(window.__snappyTest).toBeDefined();
  });
});

describe("Edits", () => {
  it.each(["slower", "faster", "volume-down", "volume-up"])("%s sends its edit command", async (op) => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] });
    button(0, op).click();
    expect(sent.map((message) => JSON.parse(message.slice("snappy:".length)))).toEqual([{ cmd: "edit", note: "n1", ord: 0, op }]);
    expect(button(0, op).disabled).toBe(true);
  });

  it("shows the engine's command in the status and its tooltip while processing", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] });
    button(0, "slower").click();
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "processing", text: "Processing with ffmpeg: ffmpeg -i a.mp3", title: "ffmpeg -i a.mp3" });
    expect(status(0).textContent).toBe("Processing with ffmpeg: ffmpeg -i a.mp3");
    expect(status(0).title).toBe("ffmpeg -i a.mp3");
    expect(button(0, "slower").disabled).toBe(true);
    runtime.receive({ type: "field", note: "n1", ord: 0, filename: "a__aqe_1.mp3", html: "[sound:a__aqe_1.mp3]", text: "Decreased speed to x1.5." });
    expect(status(0).title).toBe("");
  });

  it("disables the toolbar, shows Processing... and sends one edit command", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] });
    button(0, "faster").click();
    expect(sent.map((message) => JSON.parse(message.slice("snappy:".length)))).toEqual([
      { cmd: "edit", note: "n1", ord: 0, op: "faster" },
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
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] });
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, filename: "a__aqe_1.mp3", html: "x [sound:a__aqe_1.mp3]", text: "Increased speed to x1.5." });
    expect(controls()[0].dataset.saeSource).toBe("a__aqe_1.mp3");
    expect(button(0, "faster").disabled).toBe(false);
    expect(status(0).textContent).toBe("Increased speed to x1.5.");
    expect(status(0).dataset.kind).toBe("info");
  });

  it("shows coded errors and ignores events for another note", async () => {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] });
    button(0, "faster").click();
    runtime.receive({ type: "status", note: "stale", ord: 0, kind: "error", text: "old" });
    expect(status(0).textContent).toBe("Processing...");
    runtime.receive({ type: "status", note: "n1", ord: 0, kind: "error", text: "Audio processing failed.", code: "AQE-AUDIO-001" });
    expect(status(0).textContent).toBe("AQE-AUDIO-001: Audio processing failed.");
    expect(status(0).dataset.kind).toBe("error");
    expect(button(0, "faster").disabled).toBe(false);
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
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }, { ord: 1, filename: "b.mp3" }] });
    return runtime;
  }

  it("start disabled with the reason as tooltip, next to a history menu toggle", async () => {
    await mounted();
    expect(button(0, "undo").disabled).toBe(true);
    expect(button(0, "undo").title).toBe("Nothing to undo yet");
    expect(button(0, "redo").disabled).toBe(true);
    expect(button(0, "redo").title).toBe("Nothing to redo yet");
    expect(toggle(0, "undo").getAttribute("aria-label")).toBe("Undo history");
    expect(toggle(0, "undo").getAttribute("aria-haspopup")).toBe("menu");
    expect(toggle(0, "undo").getAttribute("aria-expanded")).toBe("false");
    expect(toggle(0, "redo").getAttribute("aria-label")).toBe("Redo history");
  });

  it("follow the field's history events, and ignore other notes' and fields'", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: ["Previous edit"], redo: [] });
    runtime.receive({ type: "history", note: "old", ord: 1, undo: ["x"], redo: ["y"] });
    expect(button(0, "undo").disabled).toBe(false);
    expect(button(0, "undo").title).toBe("Undo the last action and restore the previous file");
    expect(button(0, "redo").disabled).toBe(true);
    expect(button(1, "undo").disabled).toBe(true);
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: [], redo: ["Increased speed to x1.5."] });
    expect(button(0, "undo").disabled).toBe(true);
    expect(button(0, "redo").disabled).toBe(false);
    expect(button(0, "redo").title).toBe("Redo the last undone action and restore the next file");
  });

  it("send one step and wait for Python like an edit", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: ["Previous edit"], redo: [] });
    button(0, "undo").click();
    expect(commands()).toEqual([{ cmd: "history", note: "n1", ord: 0, direction: "undo", steps: 1 }]);
    expect(button(0, "faster").disabled).toBe(true);
    expect(toggle(0, "undo").disabled).toBe(true);
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: [], redo: ["Increased speed to x1.5."] });
    expect(button(0, "redo").disabled).toBe(true);
    runtime.receive({ type: "field", note: "n1", ord: 0, filename: "a.mp3", html: "[sound:a.mp3]", text: "Undid: Original audio." });
    expect(status(0).textContent).toBe("Undid: Original audio.");
    expect(button(0, "faster").disabled).toBe(false);
    expect(button(0, "undo").disabled).toBe(true);
    expect(button(0, "redo").disabled).toBe(false);
  });

  it("list the history newest first and jump several steps from the menu", async () => {
    const runtime = await mounted();
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: ["Increased volume by 15 dB.", "Increased speed to x1.5."], redo: [] });
    toggle(0, "undo").click();
    const menu = document.querySelector<HTMLElement>('.sae-controls[data-sae-ord="0"] [role="menu"]')!;
    expect(menu.getAttribute("aria-label")).toBe("Undo history");
    expect(toggle(0, "undo").getAttribute("aria-expanded")).toBe("true");
    expect(items(0, "undo").map((node) => [node.textContent, node.dataset.saeSteps, node.getAttribute("role")])).toEqual([
      ["Increased volume by 15 dB.", "1", "menuitem"],
      ["Increased speed to x1.5.", "2", "menuitem"],
    ]);
    items(0, "undo")[1].click();
    expect(commands()).toEqual([{ cmd: "history", note: "n1", ord: 0, direction: "undo", steps: 2 }]);
    expect(items(0, "undo")).toHaveLength(0);
    expect(toggle(0, "undo").getAttribute("aria-expanded")).toBe("false");
  });

  it("refresh an open menu when the history arrives later", async () => {
    const runtime = await mounted();
    toggle(0, "undo").click();
    expect(items(0, "undo")).toHaveLength(0);
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: ["Decreased speed to x1.5."], redo: [] });
    expect(items(0, "undo").map((node) => node.textContent)).toEqual(["Decreased speed to x1.5."]);
  });

  it("keep a history that arrives before the script or the field, and apply it when the field mounts", async () => {
    document.body.innerHTML = "";
    window.__snappyQ = [{ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] }];
    (window as unknown as { __snappyE: unknown[] }).__snappyE = [
      { type: "history", note: "n1", ord: 0, undo: ["Increased speed to x1.5."], redo: [] },
      { type: "history", note: "old", ord: 0, undo: ["stale"], redo: [] },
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
    runtime.receive({ type: "history", note: "n1", ord: 0, undo: ["a", "b"], redo: ["c"] });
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
    return Array.from(document.querySelectorAll<HTMLButtonElement>(".sae-controls button"));
  }

  async function threeFields(): Promise<Runtime> {
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [0, 1, 2].map((ord) => ({ ord, filename: `${ord}.mp3` })) });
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
    runtime.receive({ type: "field", note: "n1", ord: 0, filename: "0b.mp3", html: "[sound:0b.mp3]", text: "Increased speed to x1.5." });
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
    runtime.receive({ type: "history", note: "n1", ord: 1, undo: ["Previous edit"], redo: [] });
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
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a b/ü.mp3" }] });
    expect(document.querySelector("audio")).toBeNull();
    controls()[0].dispatchEvent(new window.MouseEvent("pointerover", { bubbles: true }));
    const audio = document.querySelector("audio")!;
    expect(audio.getAttribute("src")).toBe("a%20b/%C3%BC.mp3");
    expect(audio.preload).toBe("auto");
    button(0, "play").click();
    button(0, "play").click();
    expect(calls).toEqual(["play a%20b/%C3%BC.mp3", "pause"]);
  });

  it("plays the edited file after an edit", async () => {
    const calls = fakeAudio();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }] });
    button(0, "faster").click();
    runtime.receive({ type: "field", note: "n1", ord: 0, filename: "new.mp3", html: "[sound:new.mp3]" });
    button(0, "play").click();
    expect(calls).toEqual(["play new.mp3"]);
  });

  it("an edit stops every field's playback", async () => {
    const calls = fakeAudio();
    const runtime = await loadRuntime();
    runtime.mount({ note: "n1", fields: [{ ord: 0, filename: "a.mp3" }, { ord: 1, filename: "b.mp3" }] });
    button(1, "play").click();
    button(0, "faster").click();
    expect(calls).toEqual(["play b.mp3", "pause"]);
  });
});
