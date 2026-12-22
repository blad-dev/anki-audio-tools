// The toolbar's buttons in toolbar order: label, tooltip and icon (the original's texts and icons, F-TB-01).
import type { ToolbarCommand } from "../shared/contracts";
import type { IconName } from "./icons";
import { HUM_TITLE, PAUSES_TITLE, type RegionOp, SHARE_TITLE, compressTitle, convertTitle, denoiseTitle } from "./shared";

export type RowCommand = Exclude<ToolbarCommand, RegionOp>;
export const BUTTONS: Readonly<Record<RowCommand, readonly [string, string, IconName]>> = {
  play: ["Play", "Play or pause the current audio", "play"],
  graph: ["Graph", "Draw a pitch/intensity graph", "chart-line"],
  "show-file": ["Folder", "Show the current audio file in its folder", "folder-open"],
  share: ["Share", SHARE_TITLE, "share"],
  preset: ["Preset", "", "refresh-cw"], // its title says which one (see syncTitles)
  denoise: ["Denoise", denoiseTitle("standard"), "sparkles"],
  "remove-pauses": ["Shorten Pauses", PAUSES_TITLE, "timer-reset"],
  slower: ["Slower", "Create a new file with slower audio", "snail"],
  faster: ["Faster", "Create a new file with faster audio", "hare"],
  "volume-down": ["Volume -", "Create a new file with quieter audio", "volume-1"],
  "volume-up": ["Volume +", "Create a new file with louder audio", "volume-2"],
  "chorusing-back": ["Back", "Move the selection start to the previous marker.", "skip-back"],
  "chorusing-forward": ["Forward", "Move the selection start to the next marker.", "skip-forward"],
  "record-voice": ["Record", "Record your voice for this graph", "circle"],
  "play-recording": ["Play yours", "Play your latest recording", "play"],
  "share-recording": ["Share yours", "Share your latest recording and copy the link to the clipboard", "share"],
  "show-recording-file": ["Show yours", "Show your latest recording in its folder", "folder-open"],
  "pitch-hum": ["Pitch Hum", HUM_TITLE, "waves"],
  convert: ["Convert", convertTitle("source"), "file-audio"],
  "reduce-size": ["Compress Audio", compressTitle("normal"), "minimize-2"],
  undo: ["Undo", "Undo the last action and restore the previous file", "undo-2"],
  redo: ["Redo", "Redo the last undone action and restore the next file", "redo-2"],
  settings: ["Settings", "Open Snappy Audio Editor settings", "settings"],
};
