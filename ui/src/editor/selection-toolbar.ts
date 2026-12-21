// The small toolbar at the end of the graph's selection (F-TB-18, F-GRA-06): Play, and for a part of the clip Delete
// Region and Delete the rest. The runtime's click handler runs its commands, as those of the main toolbar.
import { icon, svgIcon } from "./icons";
import type { FieldControls, MenuHost, RegionOp } from "./shared";

// Room the original kept between the toolbar's right edge and the selection's end.
const RIGHT = 6;
const HEIGHT = 34;

// Scissors: Lucide 1.3.0 (ISC). The other one is the original's own drawing: the two outer thirds hatched.
const HATCH = (x: number): string =>
  `<path d="M${x} 7l4-4M${x} 12l6-6M${x} 17l6-6M${x} 21l6-5" stroke-width="1.2"/>` +
  `<rect x="${x}" y="3" width="6" height="18" fill="currentColor" fill-opacity=".2" stroke="none"/>`;
const BUTTONS: Readonly<Record<RegionOp, readonly [string, string, string]>> = {
  "delete-selection": [
    "Delete Region",
    "Create a new file without the selected region",
    svgIcon("scissors", '<circle cx="6" cy="6" r="3"/><path d="M8.12 8.12 12 12"/><path d="M20 4 8.12 15.88"/><circle cx="6" cy="18" r="3"/><path d="M14.8 14.8 20 20"/>'),
  ],
  "delete-rest": [
    "Delete the rest",
    "Create a new file that keeps only the selected region",
    svgIcon("selection-remove-outside", `${HATCH(3)}${HATCH(15)}<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/><path d="M15 3v18"/>`),
  ],
};

export const SELECTION_TOOLBAR_STYLE =
  ".sae-graph{--sae-cut:rgb(225 29 72/42%);--sae-cut-rest:rgb(225 29 72/48%);--sae-cut-border:rgb(255 182 193/45%);--sae-cut-text:rgb(159 18 57)}" +
  ":is(html.night-mode,body.nightMode,[data-bs-theme=dark]) .sae-graph{--sae-cut:rgb(251 113 133/34%);--sae-cut-rest:rgb(251 113 133/42%);--sae-cut-border:rgb(251 113 133/55%);--sae-cut-text:rgb(254 205 211)}" +
  ".sae-selection-toolbar{position:absolute;left:0;top:0;z-index:4;display:flex;align-items:center;gap:2px;box-sizing:border-box;min-height:30px;padding:2px;width:max-content;" +
  "border:1px solid var(--sae-border);border-radius:8px;background:var(--canvas,Canvas);box-shadow:0 3px 10px rgb(0 0 0/20%)}" +
  // Gone while an operation runs, as in the original.
  '.sae-selection-toolbar[hidden],.sae-controls[data-busy="true"] .sae-selection-toolbar{display:none}' +
  ".sae-graph .sae-selection-toolbar button{display:inline-flex;align-items:center;justify-content:center;gap:4px;box-sizing:border-box;width:26px;height:26px;margin:0;padding:0;" +
  "border:1px solid var(--sae-border);border-radius:6px;background:transparent;color:inherit;font-size:11px;white-space:nowrap;cursor:pointer}" +
  ".sae-graph .sae-selection-toolbar button[hidden]{display:none}.sae-graph .sae-selection-toolbar button.sae-text{width:auto;padding:0 8px}" +
  ".sae-graph .sae-selection-toolbar button:focus-visible{outline:2px solid #2563eb;outline-offset:2px}" +
  ".sae-graph .sae-selection-toolbar .sae-cut{border-color:var(--sae-cut-border);color:var(--sae-cut-text)}" +
  ".sae-graph .sae-selection-toolbar .sae-cut:is(:hover,:focus-visible){background:var(--sae-cut)}" +
  "[data-preview=region]>.sae-graph-selection{background:var(--sae-cut);border-color:var(--sae-cut);opacity:1}[data-preview=rest]>.sae-graph-shade{background:linear-gradient(rgb(0 0 0/18%),rgb(0 0 0/18%)),var(--sae-cut-rest)}";

export class SelectionToolbar {
  readonly node = document.createElement("div");
  private readonly cuts: HTMLButtonElement[];
  private widths: [number, number] = [0, 0]; // measured once each: without and with the delete buttons

  constructor(field: FieldControls, host: MenuHost, private readonly plot: HTMLElement) {
    const node = this.node;
    node.className = "sae-selection-toolbar";
    node.dataset.testid = `sae-selection-toolbar-${field.ord}`;
    node.setAttribute("role", "toolbar");
    node.setAttribute("aria-label", "Selection actions");
    node.hidden = true;
    node.addEventListener("pointerdown", (event) => event.stopPropagation()); // no drag on the plot below
    const playing = field.state === "playing";
    const play = this.button("play", playing ? "Pause" : "Play", "Play selection", icon(playing ? "pause" : "play"));
    this.cuts = host.regionButtons.map(({ command, mode }) => {
      const [label, title, drawing] = BUTTONS[command];
      const button = this.button(command, label, title, drawing);
      button.classList.add("sae-cut");
      if (mode === "text") {
        button.classList.add("sae-text");
        button.append(label);
      }
      const preview = command === "delete-rest" ? "rest" : "region";
      for (const type of ["mouseenter", "focus"]) button.addEventListener(type, () => (plot.dataset.preview = preview));
      for (const type of ["mouseleave", "blur", "click"]) button.addEventListener(type, () => this.clearPreview());
      return button;
    });
    node.append(play, ...this.cuts);
    plot.append(node);
  }

  private button(command: string, label: string, title: string, drawing: string): HTMLButtonElement {
    const node = document.createElement("button");
    node.type = "button";
    node.dataset.saeCommand = command;
    node.title = title;
    node.setAttribute("aria-label", label);
    node.innerHTML = drawing;
    return node;
  }

  private clearPreview(): void {
    delete this.plot.dataset.preview;
  }

  /** Under the plot's ``bottom`` edge with its right end at ``x``, the selection's end; ``part``: not the whole clip. */
  place(x: number, bottom: number, plotHeight: number, part: boolean): void {
    const node = this.node;
    for (const cut of this.cuts) if (cut.hidden === part) cut.hidden = !part;
    if (node.hidden) node.hidden = false;
    const width = (this.widths[part ? 1 : 0] ||= node.offsetWidth);
    const left = Math.max(0, x + RIGHT - width);
    node.style.transform = `translate3d(${left}px,${Math.min(bottom, plotHeight - HEIGHT) + 4}px,0)`;
  }

  hide(): void {
    if (this.node.hidden) return;
    this.node.hidden = true;
    this.clearPreview();
  }
}
