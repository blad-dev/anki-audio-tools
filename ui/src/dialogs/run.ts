// What Batch and Export share: the window's frame around their form, and a run with its progress and log (F-BAT-06).
// The look and the texts are the original's (settings_ui/src/batch).
import type { BatchWarningEvent, DialogCommand, DialogEvent } from "../shared/contracts";
import { svgIcon } from "../editor/icons";
import { VIDEOS } from "../editor/links";
import { FIELD_STYLE, OPTION_STYLE, button, h, link } from "../editor/popover";
import { RESOURCES } from "../editor/resources";
import { coded } from "./form";
import { t } from "../shared/t";

export interface RunTexts {
  title: string;
  description?: string;
  instructions: string;
  start: string;
  canceling: string;
  progress: (processed: number, total: number, failures: number) => string;
}

export interface RunForm {
  node: HTMLElement;
  total: number; // before the run says how many
  /** Why it can't start yet, or "". */
  missing(): string;
  request(): DialogCommand;
  starting(): string;
  destination?(path: string): void;
}

const RUNNING = t`Disabled while the batch is running.`;
const FINISHED = t`This batch is already finished.`;
const [PAGES, ...ASK] = RESOURCES;
const LINKS = [PAGES, [t`See video`, VIDEOS.batch, PAGES[2]] as const, ...ASK];

export class RunDialog {
  private state: "ready" | "running" | "finished" = "ready";
  private status = h("p", { role: "status", "data-testid": "run-status" });
  private count = h("span");
  private meta = h("span", { class: "sae-meta-text", "data-testid": "batch-progress-status" });
  private cancel = button({ class: "sae-button sae-cancel", "data-testid": "batch-cancel" }, t`Cancel`);
  private bar = h("progress");
  private log = h("pre", { "aria-label": t`Batch log` });
  private close = button({ class: "sae-button" }, t`Close`);
  private start: HTMLButtonElement;
  private warning: HTMLElement | undefined;

  constructor(
    root: HTMLElement,
    private texts: RunTexts,
    private form: RunForm,
    private send: (command: DialogCommand) => void,
  ) {
    this.start = button({ class: "sae-button sae-primary", "data-testid": "batch-start", title: texts.start }, texts.start);
    const copy = button({ class: "sae-button" }, t`Copy Log`);
    this.status.append(texts.instructions);
    root.replaceChildren(
      h(
        "div",
        { class: "sae-controls sae-run" },
        h(
          "header",
          {},
          h("h1", {}, texts.title),
          texts.description ? h("p", { class: "sae-description" }, texts.description) : null,
          this.status,
          h("nav", { class: "sae-links", "aria-label": t`Batch resources` }, ...LINKS.map(([text, url, shapes]) => iconLink(text, url, shapes))),
        ),
        form.node,
        h("section", { class: "sae-progress", "aria-live": "polite" }, h("div", { class: "sae-meta" }, this.count, this.meta, this.cancel), this.bar),
        this.log,
        h("footer", {}, copy, h("div", { class: "sae-actions" }, this.close, this.start)),
      ),
    );
    this.start.addEventListener("click", () => this.run());
    this.cancel.addEventListener("click", () => {
      if (this.status.textContent === texts.canceling) return;
      this.status.textContent = texts.canceling;
      this.write(texts.canceling);
      this.send({ cmd: "cancel" });
    });
    this.close.addEventListener("click", () => this.send({ cmd: "close" }));
    copy.addEventListener("click", () => this.send({ cmd: "copy-log" }));
    for (const type of ["input", "change"]) {
      form.node.addEventListener(type, () => {
        this.warning?.remove(); // it was about another choice
        this.update();
      });
    }
    this.progress(0, form.total, 0);
    this.update();
  }

  /** What the tooltips say beside a control's own title (F-STA-02): why it is disabled. */
  reason(node: HTMLElement): string {
    if (node === this.start) return { ready: this.waits(), running: RUNNING, finished: FINISHED }[this.state];
    return this.state === "running" && this.form.node.contains(node) ? RUNNING : "";
  }

  receive(event: DialogEvent): void {
    if (event.type === "destination") {
      this.form.destination?.(event.path);
      return this.update();
    }
    if (event.type === "progress") {
      this.write(...event.lines);
      this.progress(event.processed, event.total, event.failures);
      if (event.text) this.status.textContent = event.text;
      return;
    }
    if (event.type === "batch-warning") return this.warn(event);
    if (event.type !== "end") return;
    this.state = event.again ? "ready" : "finished";
    this.write(event.text);
    this.say(event.text, event.code);
    this.update();
  }

  // The run would replace what a field holds (SPEC C53). It waits, and the form can be changed.
  private warn({ field, notes, total, example, on }: BatchWarningEvent): void {
    this.state = "ready";
    this.status.textContent = this.texts.instructions;
    const act = (name: string, id: string, does: () => void, look = ""): HTMLButtonElement => {
      const node = button({ class: `sae-button${look}`, "data-testid": `batch-warning-${id}` }, name);
      node.addEventListener("click", does);
      return node;
    };
    const cancel = act(t`Cancel`, "cancel", () => {
      this.warning?.remove();
      this.update();
      this.start.focus();
    });
    this.warning?.remove();
    this.warning = h(
      "aside",
      { class: "sae-warning sae-replaces", role: "alert", "data-testid": "batch-warning" },
      h("strong", {}, t`The batch replaces everything in “${field}”.`),
      h("p", {}, t`Notes with content there: ${notes} of ${total}`),
      h("p", {}, t`Example: ${example}`),
      h(
        "div",
        { class: "sae-actions" },
        on ? act(t`Turn this warning off`, "off", () => this.send({ cmd: "batch-warning-off" })) : null,
        cancel,
        act(t`Replace and Start`, "replace", () => this.run(true), " sae-primary"),
      ),
    );
    this.form.node.after(this.warning);
    this.update();
    this.warning.scrollIntoView?.({ block: "nearest" });
    cancel.focus({ preventScroll: true });
  }

  private run(replace = false): void {
    if (this.state !== "ready" || this.form.missing()) return;
    this.warning?.remove();
    this.state = "running";
    this.log.replaceChildren();
    this.status.textContent = this.form.starting();
    this.progress(0, this.form.total, 0);
    this.update();
    this.send({ ...this.form.request(), ...(replace && { replace }) } as DialogCommand);
  }

  private write(...lines: string[]): void {
    this.log.append((this.log.hasChildNodes() ? "\n" : "") + lines.join("\n"));
  }

  private say(text: string, code?: string): void {
    this.status.replaceChildren(...(code ? coded(code, text) : [text]));
  }

  private progress(processed: number, total: number, failures: number): void {
    this.count.textContent = `${processed}/${total}`;
    this.meta.textContent = this.texts.progress(processed, total, failures);
    this.meta.dataset.failures = String(failures);
    this.bar.max = Math.max(total, 1);
    this.bar.value = processed;
  }

  /** The form may have new controls, so all of them are set again. */
  /** Why Start does nothing now: something is to choose, or the warning is to answer. */
  private waits(): string {
    return this.form.missing() || (this.warning?.isConnected && this.warning.firstElementChild!.textContent) || "";
  }

  update(): void {
    const running = this.state === "running";
    for (const node of this.form.node.querySelectorAll<HTMLButtonElement>("button,input,select")) node.disabled = running;
    this.cancel.hidden = !running;
    this.close.hidden = this.state !== "finished";
    this.start.disabled = this.state !== "ready" || this.waits() !== "";
  }
}

function iconLink(text: string, url: string, shapes: string): HTMLElement {
  const node = link(url, "", "");
  node.innerHTML = svgIcon("link", shapes);
  node.append(h("span", {}, text));
  return node;
}

export const ACCENT_DARK =
  "{--accent-bg:rgb(56 105 255/24%);--accent-strong:rgb(83 133 255/34%);--accent-border:rgb(145 181 255/82%);--accent-focus:rgb(145 181 255/48%);--accent-text:rgb(225 236 255)}";
export const RUN_STYLE =
  OPTION_STYLE +
  FIELD_STYLE +
  "body{--sae-subtle:color-mix(in srgb,var(--fg-subtle,GrayText) 75%,var(--fg,CanvasText));background:var(--canvas,Canvas);color:var(--fg,CanvasText);color-scheme:light;font-family:inherit;margin:0}html.night-mode body{color-scheme:dark}" +
  ".sae-run{--accent-bg:color-mix(in srgb,#1d4ed8 12%,transparent);--accent-strong:color-mix(in srgb,#1d4ed8 20%,transparent);--accent-border:color-mix(in srgb,#1d4ed8 76%,var(--border,ButtonBorder));" +
  "--accent-focus:color-mix(in srgb,#1d4ed8 34%,transparent);--accent-text:color-mix(in srgb,#123a8c 86%,var(--fg,CanvasText));" +
  "background:var(--canvas,Canvas);box-sizing:border-box;color:var(--fg,CanvasText);display:grid;align-content:start;gap:18px;font-family:inherit;font-size:12px;min-height:100vh;padding:22px}" +
  `:is(html.night-mode,body.nightMode,[data-bs-theme=dark]) .sae-run${ACCENT_DARK}` +
  ".sae-run [hidden]{display:none!important}.sae-run header{display:grid;gap:6px}.sae-run :is(h1,p){margin:0}.sae-run h1{font-size:1.8rem;line-height:1.15}.sae-run p{color:var(--sae-subtle,currentColor)}" +
  // the links
  ".sae-links{display:flex;flex-wrap:wrap;font-size:11px;gap:8px 12px}.sae-links a{align-items:center;border:1px solid var(--border,ButtonBorder);border-radius:7px;color:inherit;display:inline-flex;gap:5px;min-height:24px;padding:2px 6px;text-decoration:none}" +
  ".sae-links a:hover{background:var(--accent-bg);border-color:var(--accent-border);text-decoration:underline}.sae-links svg{flex:0 0 auto;width:14px;height:14px}" +
  // the form
  ".sae-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}.sae-run :is(label,.sae-field){display:grid;gap:6px;align-content:start}.sae-grid>.sae-field{grid-column:1/-1}.sae-run .sae-grid>label{align-content:end}" +
  ".sae-grid span:not(.sae-block,.sae-number){color:var(--sae-subtle,currentColor);font-size:11px;font-weight:700}.sae-grid span.sae-help{font-weight:500;line-height:1.35}.sae-grid .sae-block{display:block;width:100%;min-width:0}" +
  ".sae-run select{background:var(--canvas-elevated,Field);border:1px solid var(--border,ButtonBorder);border-radius:6px;box-sizing:border-box;color:var(--fg,FieldText);font:inherit;font-size:11px;font-weight:400;min-height:30px;padding:4px 8px;width:100%}" +
  ".sae-run select:disabled{opacity:.7}.sae-choices{display:flex;flex-wrap:wrap;gap:6px;min-width:0}" +
  ".sae-run .sae-choice{background:color-mix(in srgb,var(--canvas-elevated,ButtonFace) 88%,transparent);border:1px solid color-mix(in srgb,var(--border,ButtonBorder) 86%,transparent)}" +
  ".sae-run .sae-choice{align-items:center;appearance:none;box-sizing:border-box;border-radius:var(--border-radius-large,7px);color:var(--fg,ButtonText);cursor:pointer;display:inline-flex;font:inherit;font-size:11px;font-weight:400;margin:0;min-height:30px;padding:3px 9px}.sae-run .sae-choice:disabled{cursor:not-allowed;opacity:.7}" +
  ".sae-run .sae-choice:hover:not(:disabled){background:var(--accent-bg);border-color:var(--accent-border)}" +
  ".sae-run .sae-choice[aria-checked=true]{background:var(--accent-strong);border-color:var(--accent-border);box-shadow:inset 0 0 0 1px var(--accent-border),0 0 0 1px color-mix(in srgb,var(--accent-border) 24%,transparent);color:var(--accent-text);font-weight:700}" +
  ".sae-run .sae-choice:focus-visible{border-color:var(--accent-border);outline:2px solid var(--accent-focus);outline-offset:2px}" +
  ".sae-grid .sae-number{align-items:center;display:flex;gap:4px;width:100%;min-width:0}.sae-number input{background:var(--canvas-elevated,Field);border:1px solid var(--border,ButtonBorder);border-radius:6px;box-sizing:border-box;" +
  "color:var(--fg,FieldText);font:inherit;font-size:11px;min-height:30px;min-width:0;padding:4px 8px;width:100%}.sae-grid .sae-unit{flex:0 0 auto;line-height:1;white-space:nowrap}" +
  // the advanced settings
  ".sae-advanced{grid-column:1/-1}.sae-advanced summary{color:var(--sae-subtle,currentColor);cursor:pointer;font-size:.85rem;font-weight:700}" +
  ".sae-advanced>div{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));margin-top:10px}.sae-name{align-items:center;display:flex;gap:6px}.sae-advanced span:not(.sae-unit,.sae-block,.sae-number){font-size:.85rem;font-weight:600}" +
  ".sae-advanced :is(select,.sae-number input){font-size:inherit}.sae-run .sae-advanced label{align-content:end}.sae-mark{display:inline-flex;cursor:help;margin:0 4px;position:relative;top:-2px}.sae-mark svg{width:14px;height:14px}" +
  ".sae-run .sae-check{align-items:center;align-self:end;display:flex;gap:8px;min-height:30px}.sae-check>span{display:inline-flex}" +
  // the run
  ".sae-progress{display:grid;gap:8px}.sae-meta{align-items:center;color:var(--sae-subtle,currentColor);display:flex;flex-wrap:wrap;font-size:11px;gap:10px;justify-content:space-between}.sae-meta-text{flex:1 1 auto;text-align:right}" +
  ".sae-run progress{height:12px;width:100%}.sae-run .sae-cancel:hover{text-decoration:underline}" +
  ".sae-run pre{background:var(--canvas-inset,Canvas);border:1px solid var(--border,ButtonBorder);border-radius:6px;box-sizing:border-box;color:var(--fg,CanvasText);font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace;" +
  "font-size:.86rem;margin:0;min-height:96px;overflow:auto;padding:10px;white-space:pre-wrap}" +
  ".sae-run footer{align-items:center;border-top:1px solid color-mix(in srgb,var(--border,currentColor) 78%,transparent);display:flex;flex-wrap:wrap;gap:16px;justify-content:space-between;padding-top:12px}.sae-actions{display:flex;gap:10px}" +
  ".sae-run .sae-button{appearance:none;box-sizing:border-box;background:transparent;border:1px solid var(--border,ButtonBorder);border-radius:7px;color:inherit;cursor:pointer;font:inherit;font-size:11px;font-weight:400;line-height:1.2;margin:0;min-height:30px;padding:4px 10px}" +
  ".sae-run .sae-button:disabled{cursor:default;opacity:.55}" +
  ".sae-run .sae-primary{background:var(--accent-bg);border-color:var(--accent-border);box-shadow:inset 0 0 0 1px var(--accent-border);color:var(--accent-text);font-weight:700}" +
  ".sae-run .sae-primary:disabled{background:ButtonFace;border-color:var(--border,ButtonBorder);box-shadow:none;color:GrayText;font-weight:400;opacity:1}";
