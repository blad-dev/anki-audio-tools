// dialogs.js: the page of the pre-warmed window (D12). Python hands it a view to show, then that view's events.
// In test mode the perf harness reads __snappyDialogFrame: when the first frame after the page
// became visible was rendered (requestAnimationFrame, then the next task), as epoch milliseconds.
import type { DialogCommand, DialogEvent, DialogView } from "../shared/contracts";
import { TOOLTIP_STYLE, Tooltips } from "../editor/tooltip";
import { BATCH_TEXTS, BatchForm } from "./batch";
import { RUN_STYLE, RunDialog } from "./run";

const host = window as Window & {
  __snappyDialogReady?: number;
  __snappyDialogFrame?: number | null;
  __snappyDialog?: (message: DialogView | DialogEvent) => void;
  pycmd?: (message: string) => void;
};
let dialog: RunDialog | null = null;
let tooltips: Tooltips;

const send = (command: DialogCommand): void => host.pycmd?.(JSON.stringify(command));

host.__snappyDialog = (message) => {
  if (!("view" in message)) return dialog?.receive(message);
  dialog = new RunDialog(document.getElementById("sae-dialog")!, BATCH_TEXTS, new BatchForm(message), send);
};

function frame(): void {
  requestAnimationFrame(() => {
    setTimeout(() => {
      host.__snappyDialogFrame = performance.timeOrigin + performance.now();
    }, 0);
  });
}

function ready(): void {
  const style = document.createElement("style");
  style.textContent = RUN_STYLE + TOOLTIP_STYLE;
  document.head.append(style);
  tooltips = new Tooltips((node, title) => [title, dialog?.reason(node) ?? ""]);
  host.__snappyDialogReady = performance.now();
  document.body.dataset.saeDialog = "ready";
  if (document.visibilityState === "visible") frame();
}

// The window is kept for the session: hiding it (closing the dialog) clears the view.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    frame();
  } else {
    host.__snappyDialogFrame = null;
    dialog = null;
    tooltips?.hide();
    document.getElementById("sae-dialog")?.replaceChildren();
  }
});
if (document.body) ready();
else document.addEventListener("DOMContentLoaded", ready);
