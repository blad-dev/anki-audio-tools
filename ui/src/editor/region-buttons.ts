// The selection toolbar's buttons: label, tooltip and icon.
import { svgIcon } from "./icons";
import type { RegionOp } from "./shared";
import { t } from "../shared/t";

// Copy-plus and scissors: Lucide 1.3.0 (ISC). The other one is the original's own drawing: the two outer thirds hatched.
const HATCH = (x: number): string =>
  `<path d="M${x} 7l4-4M${x} 12l6-6M${x} 17l6-6M${x} 21l6-5" stroke-width="1.2"/>` +
  `<rect x="${x}" y="3" width="6" height="18" fill="currentColor" fill-opacity=".2" stroke="none"/>`;
export const REGION_BUTTONS: Readonly<Record<RegionOp, readonly [string, string, string]>> = {
  "copy-selection": [
    t`Copy Region`,
    t`Add the selected region to the field as a second file, and leave this one as it is`,
    svgIcon("copy-plus", '<path d="M15 12v6"/><path d="M12 15h6"/><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>'),
  ],
  "delete-selection": [
    t`Delete Region`,
    t`Create a new file without the selected region`,
    svgIcon("scissors", '<circle cx="6" cy="6" r="3"/><path d="M8.12 8.12 12 12"/><path d="M20 4 8.12 15.88"/><circle cx="6" cy="18" r="3"/><path d="M14.8 14.8 20 20"/>'),
  ],
  "delete-rest": [
    t`Delete the rest`,
    t`Create a new file that keeps only the selected region`,
    svgIcon("selection-remove-outside", `${HATCH(3)}${HATCH(15)}<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/><path d="M15 3v18"/>`),
  ],
};
