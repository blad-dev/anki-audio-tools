// The toolbar's buttons in toolbar order: label, tooltip and icon (the original's texts and icons, F-TB-01).
import type { ToolbarCommand } from "../shared/contracts";
import type { IconName } from "./icons";
import { HUM_TITLE, PAUSES_TITLE, type RegionOp, SHARE_TITLE, compressTitle, convertTitle, denoiseTitle } from "./shared";
import { t } from "../shared/t";

export type RowCommand = Exclude<ToolbarCommand, RegionOp>;
export const BUTTONS: Readonly<Record<RowCommand, readonly [string, string, IconName]>> = {
  play: [t`Play`, t`Play or pause the current audio`, "play"],
  graph: [t`Graph`, t`Draw a pitch/intensity graph`, "chart-line"],
  "show-file": [t`Folder`, t`Show the current audio file in its folder`, "folder-open"],
  share: [t`Share`, SHARE_TITLE, "share"],
  preset: [t`Preset`, "", "refresh-cw"], // its title says which one (see syncTitles)
  denoise: [t`Denoise`, denoiseTitle("standard"), "sparkles"],
  "remove-pauses": [t`Shorten Pauses`, PAUSES_TITLE, "timer-reset"],
  slower: [t`Slower`, t`Create a new file with slower audio`, "snail"],
  faster: [t`Faster`, t`Create a new file with faster audio`, "hare"],
  "volume-down": [t`Volume -`, t`Create a new file with quieter audio`, "volume-1"],
  "volume-up": [t`Volume +`, t`Create a new file with louder audio`, "volume-2"],
  "chorusing-back": [t`Back`, t`Move the selection start to the previous marker.`, "skip-back"],
  "chorusing-forward": [t`Forward`, t`Move the selection start to the next marker.`, "skip-forward"],
  "record-voice": [t`Record`, t`Record your voice for this graph`, "circle"],
  "play-recording": [t`Play yours`, t`Play your latest recording`, "play"],
  "share-recording": [t`Share yours`, t`Share your latest recording and copy the link to the clipboard`, "share"],
  "show-recording-file": [t`Show yours`, t`Show your latest recording in its folder`, "folder-open"],
  "pitch-hum": [t`Pitch Hum`, HUM_TITLE, "waves"],
  convert: [t`Convert`, convertTitle("source"), "file-audio"],
  "reduce-size": [t`Compress Audio`, compressTitle("normal"), "minimize-2"],
  undo: [t`Undo`, t`Undo the last action and restore the previous file`, "undo-2"],
  redo: [t`Redo`, t`Redo the last undone action and restore the next file`, "redo-2"],
  settings: [t`Settings`, t`Open Snappy Audio Editor settings`, "settings"],
};
