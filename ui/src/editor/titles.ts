// What each toolbar button does, as its tooltip says it. Part of editor-lazy.js and of the Settings window: a tooltip is
// shown by code from there, so the core carries none of these texts (P12).
import type { ConvertFormat, DenoiseAlgorithm, SizeReductionMode, ToolbarCommand } from "../shared/contracts";
import { DENOISE_NAMES, type FieldControls, type MenuHost, type RegionOp, formatLabel, levelLabel, presetTitle } from "./shared";
import { t } from "../shared/t";

export const PAUSES_TITLE = t`Create a new file with shorter pauses`;
export const HUM_TITLE = t`Create a new file that turns speech into a pitch-preserving hum`;
export const SHARE_TITLE = t`Share this file online and copy the link to the clipboard`;

export function convertTitle(format: ConvertFormat): string {
  return format === "source" ? t`Create a new file in another format: choose it in the menu beside this button` : t`Create a new ${formatLabel(format)} file`;
}

export function denoiseTitle(algorithm: DenoiseAlgorithm): string {
  return t`Create a new file cleaned with ${DENOISE_NAMES[algorithm]}`;
}

export function compressTitle(mode: SizeReductionMode): string {
  return t`Compress audio with ${levelLabel(mode)} compression`;
}

export const BUTTON_TITLES: Readonly<Record<Exclude<ToolbarCommand, RegionOp>, string>> = {
  play: t`Play or pause the current audio`,
  graph: t`Draw a pitch/intensity graph`,
  "show-file": t`Show the current audio file in its folder`,
  share: SHARE_TITLE,
  "copy-file": t`Add the current audio file to another field of this note`,
  preset: "", // it says which one (see syncTitles)
  denoise: denoiseTitle("standard"),
  "remove-pauses": PAUSES_TITLE,
  slower: t`Create a new file with slower audio`,
  faster: t`Create a new file with faster audio`,
  "volume-down": t`Create a new file with quieter audio`,
  "volume-up": t`Create a new file with louder audio`,
  loudness: t`Create a new file that is as loud as every other one you do this with`,
  "chorusing-back": t`Move the selection start to the previous marker.`,
  "chorusing-forward": t`Move the selection start to the next marker.`,
  "record-voice": t`Record your voice for this graph`,
  "play-recording": t`Play your latest recording`,
  "share-recording": t`Share your latest recording and copy the link to the clipboard`,
  "show-recording-file": t`Show your latest recording in its folder`,
  "pitch-hum": HUM_TITLE,
  convert: convertTitle("source"),
  "reduce-size": compressTitle("normal"),
  undo: t`Undo the last action and restore the previous file`,
  redo: t`Redo the last undone action and restore the next file`,
  settings: t`Open Snappy Audio Editor settings`,
};

const PANELS: Readonly<Record<string, string>> = {
  "chorusing-back": t`Move the selected region between practice markers.`,
  "record-voice": t`Record your voice for the current graph, then play, share, or show your latest recording.`,
};

/** Gives a toolbar, or the template of one, its tooltips. */
export function addTitles(root: ParentNode): void {
  const button = (command: string) => root.querySelector<HTMLElement>(`[data-sae-command="${command}"]`);
  for (const [command, title] of Object.entries(BUTTON_TITLES)) button(command)?.setAttribute("title", title);
  for (const [command, title] of Object.entries(PANELS)) button(command)?.closest(".sae-panel")?.firstElementChild?.setAttribute("title", title);
  root.querySelector(".sae-help")?.setAttribute("title", t`Show editor help`);
}

/** Convert, Compress, Denoise and Preset name the field's choice (F-TB-11, F-TB-12), Graph what it does by now; written
 * only when changed (P1). */
export function syncTitles(host: MenuHost, field: FieldControls): void {
  const titles: Partial<Record<ToolbarCommand, string>> = {
    convert: convertTitle(host.quickValue(field.ord, "output_format")),
    "reduce-size": compressTitle(host.quickValue(field.ord, "size_reduction_mode")),
    denoise: denoiseTitle(host.quickValue(field.ord, "denoise_algorithm")),
    preset: presetTitle(host.presets[field.preset]?.name ?? ""),
    graph: field.graph ? t`Redraw the pitch graph` : BUTTON_TITLES.graph,
  };
  for (const [command, title] of Object.entries(titles)) {
    const button = field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${command}"]`);
    if (button && button.title !== title) button.title = title;
  }
}
