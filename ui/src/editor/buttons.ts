// The toolbar's buttons in toolbar order: label and icon (the original's texts and icons, F-TB-01). Their tooltips are in
// titles.ts.
import type { ToolbarCommand } from "../shared/contracts";
import type { IconName } from "./icons";
import type { RegionOp } from "./shared";
import { t } from "../shared/t";

export type RowCommand = Exclude<ToolbarCommand, RegionOp>;
export const BUTTONS: Readonly<Record<RowCommand, readonly [string, IconName]>> = {
  play: [t`Play`, "play"],
  graph: [t`Graph`, "chart-line"],
  "show-file": [t`Folder`, "folder-open"],
  share: [t`Share`, "share"],
  "copy-file": [t`Copy to field`, "copy"],
  preset: [t`Preset`, "refresh-cw"],
  denoise: [t`Denoise`, "sparkles"],
  "remove-pauses": [t`Shorten Pauses`, "timer-reset"],
  slower: [t`Slower`, "snail"],
  faster: [t`Faster`, "hare"],
  "volume-down": [t`Volume -`, "volume-1"],
  "volume-up": [t`Volume +`, "volume-2"],
  loudness: [t`Same Loudness`, "audio-lines"],
  "chorusing-back": [t`Back`, "skip-back"],
  "chorusing-forward": [t`Forward`, "skip-forward"],
  "record-voice": [t`Record`, "circle"],
  "play-recording": [t`Play yours`, "play"],
  "share-recording": [t`Share yours`, "share"],
  "show-recording-file": [t`Show yours`, "folder-open"],
  "pitch-hum": [t`Pitch Hum`, "waves"],
  convert: [t`Convert`, "file-audio"],
  "reduce-size": [t`Compress Audio`, "minimize-2"],
  undo: [t`Undo`, "undo-2"],
  redo: [t`Redo`, "redo-2"],
  settings: [t`Settings`, "settings"],
};
