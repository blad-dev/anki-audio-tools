// The Help panel under the toolbar's buttons (F-STA-03), with the original's texts and what it left out (SPEC C52).
import { VIDEOS } from "./links";
import { icon, svgIcon, type IconName } from "./icons";
import { h, link } from "./popover";
import { REGION_BUTTONS } from "./region-buttons";
import { RESOURCES } from "./resources";
import { BUTTON_TITLES } from "./titles";
import { t } from "../shared/t";

const LISTS = [
  t`Shift-drag on the graph to select a region.`,
  t`Play uses the selected region when one is active; Repeat loops the selected region, or the full graph otherwise.`,
  t`Delete Region removes the selected region; Delete the rest keeps only the selected region. Backspace deletes the selected region when the graph is focused.`,
  t`Right-click the selected region for a menu of what you can do with it.`,
  t`In the editor, Space plays and pauses after a click on the graph.`,
  t`In the graph, grey is loudness and lines are pitch of the voice.`,
  t`If the pitch line has holes or jumps, say in the menu beside Graph who speaks and how noisy the recording is.`,
  t`The menu beside Play slows the playback down or speeds it up; the file stays as it is.`,
];
const VOICE = [
  t`Compare plays the speaker and then you: with its button under the graph, or by itself after each recording.`,
  t`The numbers under the graph are your last ten attempts. Choose one to hear, copy or remove it.`,
  t`The percentage says how close the ups and downs of your melody are to the speaker's.`,
  t`The line of your own recording can be dragged sideways.`,
];
const MORE = [
  t`The small arrow beside a button opens its choices.`,
  t`Every button can have a shortcut: Settings → Shortcuts.`,
  t`An edit that takes long can be stopped with Stop; the note then stays as it is.`,
  t`To change or export the audio of many notes at once, select them in the Browser and open its Cards menu.`,
  t`Triggers run a step or a preset by themselves when a note is added or edited. Those for edits leave alone what you change with the toolbar.`,
  t`The toolbar can also be shown while reviewing: Settings → General.`,
  t`Every edit creates a new media file and updates the field to point at it. The original file remains in your media collection.`,
  t`Files that no note uses any more stay on the disk until you delete them with Tools → Check Media.`,
];
const BUTTONS: ReadonlyArray<readonly [IconName, string, string, string?]> = [
  ["play", t`Play`, t`Start or pause audio.`, VIDEOS.play],
  ["chart-line", t`Graph`, t`Show pitch and loudness.`, VIDEOS.graph],
  ["folder-open", t`Folder`, t`Show the current audio file in its folder.`],
  ["share", t`Share`, t`Share this file online. The link will be copied to the clipboard.`, VIDEOS.share],
  ["copy", t`Copy to field`, BUTTON_TITLES["copy-file"]],
  ["file-audio", t`Convert`, t`Creates a new file in a different format.`, VIDEOS.convert],
  ["minimize-2", t`Compress Audio`, t`Creates a compressed MP3 by lowering safe audio parameters.`],
  ["timer-reset", t`Shorten Pauses`, t`Creates a new file with shorter pauses between sentences.`, VIDEOS.pauses],
  ["waves", t`Pitch Hum`, t`Creates a new pitch-preserving hum file for intonation practice.`, VIDEOS.hum],
  ["sparkles", t`Denoise`, t`Creates a new file with noise or music reduced.`, VIDEOS.denoise],
  ["snail", t`Slower`, t`Creates a new file with slower audio.`, VIDEOS.speed],
  ["hare", t`Faster`, t`Creates a new file with faster audio.`, VIDEOS.speed],
  ["volume-1", t`Volume -`, t`Creates a new file with quieter audio.`, VIDEOS.volume],
  ["volume-2", t`Volume +`, t`Creates a new file with louder audio.`, VIDEOS.volume],
  ["audio-lines", t`Same Loudness`, BUTTON_TITLES.loudness],
  ["undo-2", t`Undo`, t`Restore the previous edit.`],
  ["redo-2", t`Redo`, t`Restore the undone edit.`],
  ["refresh-cw", t`Preset`, t`Run several saved steps with one click.`],
  ["skip-forward", t`Markers`, t`Move the selection from marker to marker, to repeat a sentence piece by piece.`],
  ["circle", t`Record`, t`Record your voice and see its line over the speaker's. A second click stops the recording.`],
  ["play", t`Play yours`, BUTTON_TITLES["play-recording"]],
  ["share", t`Share yours`, BUTTON_TITLES["share-recording"]],
  ["folder-open", t`Show yours`, BUTTON_TITLES["show-recording-file"]],
  ["settings", t`Settings`, t`Choose buttons, shortcuts, presets and triggers.`],
];
export const TRASH = svgIcon("trash-2", '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>');

function drawn(markup: string): HTMLElement {
  const node = h("span", { class: "sae-help-icon" });
  node.innerHTML = markup;
  return node;
}

export function helpBody(ord: number): HTMLElement {
  const list = (texts: readonly string[]) => h("ul", {}, ...texts.map((text) => h("li", {}, text)));
  const section = (title: string, body: HTMLElement) => h("section", {}, h("h4", {}, title), body);
  const item = (drawing: string, label: string, text: string, video?: string) =>
    h(
      "div",
      { class: "sae-help-item" },
      h("span", { class: "sae-help-command" }, drawn(drawing), h("span", {}, label)),
      h("span", {}, /[.。]$/.test(text) ? text : text + (/[\u3040-\u9fff]$/.test(text) ? "。" : "."), ...(video ? [" ", link(video, t`See video`, "sae-help-video")] : [])),
    );
  const items = BUTTONS.map(([name, ...rest]) => item(icon(name), ...rest));
  const [copyRegion, , copyDrawing] = REGION_BUTTONS["copy-selection"];
  items.push(item(copyDrawing, copyRegion, t`Adds the selected region as a new file, beside the clip or in another field.`));
  items.push(item(TRASH, t`Delete Region / Delete the rest`, t`Creates a new file that removes the selected region or keeps only that region.`));
  const resources = RESOURCES.map(([label, url, shapes]) => {
    const node = link(url, "", "sae-help-command");
    node.append(drawn(svgIcon(label, shapes)), label);
    return node;
  });
  return h(
    "div",
    { class: "sae-help-body", "data-testid": `sae-help-body-${ord}` },
    section(t`Graph and regions`, list(LISTS)),
    section(t`Buttons`, h("div", { class: "sae-help-grid" }, ...items)),
    section(t`Your own voice`, list(VOICE)),
    section(t`Good to know`, list(MORE)),
    section(t`Resources`, h("div", { class: "sae-help-links" }, ...resources)),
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
  ".sae-help-video{margin-left:4px;color:inherit;text-decoration:underline;text-underline-offset:2px}.sae-help-video:hover{color:LinkText}";
