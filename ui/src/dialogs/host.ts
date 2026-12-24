// dialogs.js: the page of the pre-warmed window (D12). Python hands it a view to show, then that view's events.
// In test mode the perf harness reads __snappyDialogFrame: when the first frame after the page
// became visible was rendered (requestAnimationFrame, then the next task), as epoch milliseconds.
import type { DialogCommand, DialogEvent, DialogView } from "../shared/contracts";
import { NAMED_STYLE, h } from "../editor/popover";
import { TOOLTIP_STYLE, Tooltips } from "../editor/tooltip";
import { BATCH_TEXTS, BatchForm } from "./batch";
import { EXPORT_STYLE, EXPORT_TEXTS, ExportForm } from "./export";
import { demo } from "./assets";
import { coded } from "./form";
import { RUN_STYLE, RunDialog } from "./run";
import { SettingsDialog } from "./settings";
import { SETTINGS_STYLE } from "./settings-style";
import { t } from "../shared/t";

const host = window as Window & {
  __snappyDialogReady?: number;
  __snappyDialogFrame?: number | null;
  __snappyDialogClosed?: () => void;
  __snappyDialogSave?: () => void;
  __snappyDialog?: (message: DialogView | DialogEvent) => void;
  pycmd?: (message: string) => void;
};
let dialog: RunDialog | SettingsDialog | null = null;
let tooltips: Tooltips;

const send = (command: DialogCommand): void => host.pycmd?.(JSON.stringify(command));

// What nothing caught: the user sees that something went wrong, the log what it was (F-RUN-02).
function failed(error: unknown, text = String(error)): void {
  send({ cmd: "page-error", text, stack: (error instanceof Error && error.stack) || "" });
  const root = document.getElementById("sae-dialog")!;
  if (!dialog || root.querySelector("[data-testid=frontend-runtime-error]")) return;
  const line = h("p", { class: "sae-error", role: "alert", "data-testid": "frontend-runtime-error" }, ...coded("AQE-FRONTEND-999", t`The interface hit an unexpected error.`));
  (root.querySelector("header") ?? root).after(line);
}
window.addEventListener("error", (event) => failed(event.error, event.message));
window.addEventListener("unhandledrejection", (event) => failed(event.reason));

host.__snappyDialog = (message) => {
  if (!("view" in message)) return dialog?.receive(message);
  const root = document.getElementById("sae-dialog")!;
  if (message.view === "batch") dialog = new RunDialog(root, BATCH_TEXTS, new BatchForm(message), send);
  else if (message.view === "export") dialog = new RunDialog(root, EXPORT_TEXTS, new ExportForm(message, send), send);
  else {
    const open = dialog instanceof SettingsDialog && root.querySelector(".sae-settings") ? dialog : null;
    dialog = new SettingsDialog(root, message, send, open?.changes());
  }
  void root.offsetHeight; // lays the view out now, while the window is still on its way to the screen (P10)
};

host.__snappyDialogSave = () => {
  if (dialog instanceof SettingsDialog) dialog.save();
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
  style.textContent = RUN_STYLE + EXPORT_STYLE + SETTINGS_STYLE + NAMED_STYLE + TOOLTIP_STYLE;
  document.head.append(style);
  tooltips = new Tooltips((node, title) => [title, dialog?.reason(node) ?? "", node.dataset.saeDemo ? demo(node.dataset.saeDemo) : undefined]);
  host.__snappyDialogReady = performance.now();
  document.body.dataset.saeDialog = "ready";
  if (document.visibilityState === "visible") frame();
}

// The window is kept for the session: closing it clears the view. A minimized one is hidden too, and keeps it.
host.__snappyDialogClosed = () => {
  dialog = null;
  tooltips?.hide();
  document.getElementById("sae-dialog")?.replaceChildren();
};
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    frame();
  } else {
    host.__snappyDialogFrame = null;
    tooltips?.hide();
  }
});
if (document.body) ready();
else document.addEventListener("DOMContentLoaded", ready);
