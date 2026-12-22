// The Help panel under the toolbar's buttons (F-STA-03), with the original's texts. It lists what this version can do.
import { VIDEOS, REPOSITORY, SITE } from "./links";
import { icon, svgIcon, type IconName } from "./icons";
import { h, link } from "./popover";

const LISTS = [
  "Shift-drag on the graph to select a region.",
  "Play uses the selected region when one is active; Repeat loops the selected region, or the full graph otherwise.",
  "Delete Region removes the selected region; Delete the rest keeps only the selected region. Backspace deletes the selected region when the graph is focused.",
  "In the graph, grey is loudness and lines are pitch of the voice.",
];
const BUTTONS: ReadonlyArray<readonly [IconName, string, string, string?]> = [
  ["play", "Play", "Start or pause audio.", VIDEOS.play],
  ["chart-line", "Graph", "Show pitch and loudness.", VIDEOS.graph],
  ["folder-open", "Folder", "Open the current audio file."],
  ["share", "Share", "Share this file online. The link will be copied to the clipboard.", VIDEOS.share],
  ["file-audio", "Convert", "Creates a new file in a different format.", VIDEOS.convert],
  ["minimize-2", "Compress Audio", "Creates a compressed MP3 by lowering safe audio parameters."],
  ["timer-reset", "Shorten Pauses", "Creates a new file with shorter pauses between sentences.", VIDEOS.pauses],
  ["waves", "Pitch Hum", "Creates a new pitch-preserving hum file for intonation practice.", VIDEOS.hum],
  ["sparkles", "Denoise", "Creates a new file with noise or music reduced.", VIDEOS.denoise],
  ["snail", "Slower", "Creates a new file with slower audio.", VIDEOS.speed],
  ["hare", "Faster", "Creates a new file with faster audio.", VIDEOS.speed],
  ["volume-1", "Volume -", "Creates a new file with quieter audio.", VIDEOS.volume],
  ["volume-2", "Volume +", "Creates a new file with louder audio.", VIDEOS.volume],
  ["undo-2", "Undo", "Restore the previous edit."],
  ["redo-2", "Redo", "Restore the undone edit."],
];
const TRASH = '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>';
const NOTE = "Every edit creates a new media file and updates the field to point at it. The original file remains in your media collection.";
const RESOURCES: ReadonlyArray<readonly [string, string, string]> = [
  ["GitHub Pages", SITE, '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'],
  [
    "Report a bug",
    `${REPOSITORY}/issues`,
    '<path d="M12 20v-9"/><path d="M14 7a4 4 0 0 1 4 4v3a6 6 0 0 1-12 0v-3a4 4 0 0 1 4-4z"/><path d="M14.12 3.88 16 2"/><path d="M21 21a4 4 0 0 0-3.81-4"/>' +
      '<path d="M21 5a4 4 0 0 1-3.55 3.97"/><path d="M22 13h-4"/><path d="M3 21a4 4 0 0 1 3.81-4"/><path d="M3 5a4 4 0 0 0 3.55 3.97"/><path d="M6 13H2"/>' +
      '<path d="m8 2 1.88 1.88"/><path d="M9 7.13V6a3 3 0 1 1 6 0v1.13"/>',
  ],
  [
    "Request an idea",
    `${REPOSITORY}/discussions`,
    '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
  ],
];

function drawn(markup: string): HTMLElement {
  const node = h("span", { class: "sae-help-icon" });
  node.innerHTML = markup;
  return node;
}

export function helpBody(ord: number): HTMLElement {
  const section = (title: string, body: HTMLElement) => h("section", {}, h("h4", {}, title), body);
  const item = (drawing: string, label: string, text: string, video?: string) =>
    h(
      "div",
      { class: "sae-help-item" },
      h("span", { class: "sae-help-command" }, drawn(drawing), h("span", {}, label)),
      h("span", {}, text, ...(video ? [" ", link(video, "See video", "sae-help-video")] : [])),
    );
  const items = BUTTONS.map(([name, ...rest]) => item(icon(name), ...rest));
  items.push(item(svgIcon("trash-2", TRASH), "Delete Region / Delete the rest", "Creates a new file that removes the selected region or keeps only that region."));
  const resources = RESOURCES.map(([label, url, shapes]) => {
    const node = link(url, "", "sae-help-command");
    node.append(drawn(svgIcon(label, shapes)), label);
    return node;
  });
  return h(
    "div",
    { class: "sae-help-body", "data-testid": `sae-help-body-${ord}` },
    section("Graph and regions", h("ul", {}, ...LISTS.map((text) => h("li", {}, text)))),
    section("Buttons", h("div", { class: "sae-help-grid" }, ...items)),
    section("Resources", h("div", { class: "sae-help-links" }, ...resources)),
    h("p", { class: "sae-help-note" }, NOTE),
  );
}

export const HELP_STYLE =
  '.sae-help[aria-expanded="true"]::before{transform:rotate(90deg)}' +
  ".sae-help-body{flex:1 0 100%;display:grid;gap:10px;padding-top:6px;border-top:1px solid var(--sae-border)}.sae-help-body :is(p,ul,h4){margin:0}" +
  ".sae-help-body section{display:grid;gap:5px}.sae-help-body h4{font-size:12px;font-weight:700}.sae-help-body ul{display:grid;gap:3px;padding-left:18px}" +
  ".sae-help-grid{display:grid;gap:7px 14px;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr))}" +
  ".sae-help-item{display:grid;align-items:start;gap:5px;grid-template-columns:minmax(0,142px) minmax(0,1fr);line-height:1.35}" +
  ".sae-help-command{display:inline-flex;align-items:center;gap:5px;min-width:0;min-height:24px;padding:2px 6px;border:1px solid var(--sae-border);border-radius:7px;" +
  "color:inherit;line-height:1.2;text-decoration:none;overflow-wrap:anywhere}a.sae-help-command:hover{text-decoration:underline}" +
  ".sae-help-icon{display:inline-flex;flex:0 0 auto}.sae-help-links{display:flex;flex-wrap:wrap;gap:8px 12px}.sae-help-links>a{gap:6px}" +
  ".sae-help-video{margin-left:4px;color:inherit;text-decoration:underline;text-underline-offset:2px}.sae-help-video:hover{color:LinkText}" +
  ".sae-help-note{padding-left:8px;border-left:3px solid var(--sae-border)}";
