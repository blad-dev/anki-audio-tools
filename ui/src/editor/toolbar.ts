// The toolbar's buttons and look (F-TB): what core.ts clones for every field, and Settings shows as a preview.
import type { EditOp, HistoryDirection, ToolbarButton } from "../shared/contracts";
import { BUTTONS, type RowCommand } from "./buttons";
import { icon } from "./icons";
import { type MenuKind, QUICK_OF, type TakeCommand, TITLES, isEdit } from "./shared";
import { t } from "../shared/t";

export type RowButton = ToolbarButton & { command: RowCommand };

export const BACK = "chorusing-back";
export const FORWARD = "chorusing-forward";
export const RECORD = "record-voice";
export const COPY = "copy-file";

// The buttons that are disabled for reasons of their own, not only by the lock.
export const isStep = (command: string | undefined): command is typeof BACK | typeof FORWARD => command === BACK || command === FORWARD;
export const isTake = (command: string | undefined): command is TakeCommand => command !== undefined && command.includes("record");
export const isHistory = (command: string | undefined): command is HistoryDirection => command === "undo" || command === "redo";
export const isOwn = (command: string | undefined): boolean => isHistory(command) || isStep(command) || (isTake(command) && command !== RECORD);

// Every element is cloned and laid out on each note switch (P1), so a button holds just its text, or just its
// icon with the label as its accessible name.
function commandButton({ command, mode }: RowButton): string {
  const [label, iconName] = BUTTONS[command];
  const disabled = isOwn(command) ? " disabled" : "";
  // aria-label before disabled, as a kept toolbar's reset writes them (see reset).
  const named = mode === "icon" ? ` aria-label="${label}"` : "";
  const look = mode === "icon" ? "sae-button sae-icon" : "sae-button";
  return `<button type="button" class="${look}" data-sae-command="${command}"${command === COPY ? ` data-sae-menu="${COPY}" aria-haspopup="menu" aria-expanded="false"` : ""}${named}${disabled}>${mode === "icon" ? icon(iconName) : label}</button>`;
}

function toggleButton(kind: MenuKind, popup: "menu" | "dialog", ariaLabel: string): string {
  return (
    `<button type="button" class="sae-button sae-split-toggle" data-sae-menu="${kind}" aria-haspopup="${popup}" aria-expanded="false" ` +
    `aria-label="${ariaLabel}">${icon("chevron-down")}</button>`
  );
}

function split(name: string, buttons: string, toggle: string): string {
  return `<span class="sae-split" data-sae-split="${name}">${buttons}${toggle}</span>`;
}

function panel(label: string, body: string): string {
  return `<span class="sae-panel" role="group" aria-label="${label}"><span aria-hidden="true">${label}</span>${body}</span>`;
}

// One template per toolbar configuration; every mount clones it (P1). The file picker (SPEC C8) is in every
// toolbar, first and hidden until a field has two files: showing it costs a third of inserting it (P1). Slower+Faster and Volume -/+ share a
// popover (F-TB-16, F-TB-17); Play, Undo and Redo are split buttons of their own (F-TB-06, F-TB-19).
export function createTemplate(toolbar: readonly RowButton[]): HTMLTemplateElement {
  let html = "";
  let paired = false;
  for (let index = 0; index < toolbar.length; index += 1) {
    const item = toolbar[index];
    const command = item.command;
    if (isEdit(command)) {
      const kind = QUICK_OF[command];
      let group = commandButton(item);
      while (index + 1 < toolbar.length && isEdit(toolbar[index + 1].command) && QUICK_OF[toolbar[index + 1].command as EditOp] === kind) {
        index += 1;
        group += commandButton(toolbar[index]);
      }
      html += split(kind, group, toggleButton(kind, "dialog", t`${TITLES[kind]} quick settings`));
    } else if (command === BACK && toolbar[index + 1]?.command === FORWARD) {
      // The Markers panel (F-CHO-03): both buttons or, as single buttons, one.
      const both = commandButton(item) + commandButton(toolbar[(index += 1)]);
      html += panel(t`Markers`, both);
    } else if (command === RECORD) {
      // Python shows the recording panel's four buttons or none (F-TB-21..24).
      const four = toolbar.slice(index, index + 4).map(commandButton).join("");
      index += 3;
      html += panel(t`Record / Play yours`, split(RECORD, four, toggleButton(RECORD, "dialog", t`Record quick settings`)));
    } else if (command === "show-file" || command === COPY || command === "loudness" || command === "settings" || isStep(command)) {
      html += commandButton(item);
    } else {
      const history = isHistory(command);
      const pair = command === "undo" && toolbar[index + 1]?.command === "redo"; // they wrap together
      const name = BUTTONS[command][0];
      const label = history ? t`${name} history` : t`${name} quick settings`;
      if (pair) html += '<span class="sae-pair">';
      html += split(command, commandButton(item), toggleButton(command as MenuKind, history ? "menu" : "dialog", label));
      if (paired) html += "</span>";
      paired = pair;
    }
  }
  const template = document.createElement("template");
  const picker =
    '<span class="sae-split" data-sae-split="file" hidden>' +
    '<button type="button" class="sae-button" data-sae-menu="file" aria-haspopup="menu" aria-expanded="false"></button></span>';
  const help = `<button type="button" class="sae-help" aria-expanded="false">${icon("circle-help")}${t`Help`}</button>`;
  template.innerHTML = `<div class="sae-controls" role="toolbar">${picker}${html}${help}<span class="sae-status" role="status" aria-live="polite"></span></div>`;
  return template;
}

export const STYLE =
  // Anki's theme, not the desktop's, also where Anki's page does not say so (the reviewer).
  ".sae-controls{color-scheme:light}.night-mode .sae-controls{color-scheme:dark}" +
  ".sae-controls{--sae-border:var(--border,rgba(128,128,128,.55));--sae-subtle:color-mix(in srgb,var(--fg-subtle,GrayText) 75%,var(--fg,CanvasText));position:relative;zoom:var(--sae-size,1);display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin:4px 0 10px;padding:6px 8px;" +
  'border:1px solid var(--sae-border);border-radius:10px;font:12px/1.2 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}' +
  // Room for the file chip on the top border, only where there is one (SPEC C8: one file looks as before).
  ".sae-controls[data-files]{margin-top:14px}" +
  '.sae-controls[data-busy="true"]{border-style:dashed}' +
  // Under .sae-controls, so that Anki's own style of every button does not win.
  ".sae-controls .sae-button{font:inherit;box-sizing:border-box;height:27px;margin:0;padding:4px 8px;border-radius:7px;cursor:pointer;" +
  "border:1px solid var(--sae-border);background:transparent;color:inherit}" +
  ".sae-controls .sae-button.sae-icon{min-width:30px;padding:4px 6px}" +
  // Anki greys a disabled button's text itself: with the fading it would be hardly visible.
  ".sae-controls :is(.sae-button,.sae-graph-zoom button):disabled{opacity:.45;cursor:not-allowed;color:inherit!important;background:transparent!important;" +
  "border-bottom-color:var(--sae-border)!important}" +
  // Help has its row: the triangle before it turns when the panel is open (F-STA-03).
  ".sae-controls .sae-help{display:flex;flex:1 0 100%;align-items:center;gap:5px;margin:0;padding:0;border:0;background:transparent;color:inherit;font:inherit;font-weight:700;cursor:pointer}" +
  'button.sae-help::before{content:"";border:solid transparent;border-width:4px 0 4px 6px;border-left-color:currentColor;transform-origin:35% 50%;transition:transform .12s}' +
  ".sae-status{flex:1 0 100%;white-space:pre-wrap}" +
  '.sae-status[data-kind="error"]{font-weight:700}' +
  ".sae-status :is(a,button){margin:0 0 0 6px;padding:0;border:0;background:none;color:inherit;font:inherit;text-decoration:underline;text-underline-offset:2px;cursor:pointer}" +
  ".sae-button>svg{display:block}" +
  ".sae-split,.sae-pair{display:inline-flex}.sae-pair{gap:5px}.sae-split[hidden]{display:none}" +
  ".sae-panel{display:inline-flex;align-items:center;gap:3px;padding:3px;border-radius:9px;background:color-mix(in srgb,Canvas 94%,var(--sae-border))}" +
  ".night-mode .sae-panel{background:color-mix(in srgb,Canvas 90%,var(--sae-border))}.sae-panel>span:first-child{font-size:11px;padding:0 5px;white-space:nowrap}" +
  ".sae-controls .sae-panel .sae-button{background:color-mix(in srgb,Canvas 90%,transparent)!important}" +
  // The file chip sits on the top border, out of the flow: showing it moves no button, and a one-file field looks as before.
  '.sae-split[data-sae-split="file"]{position:absolute;top:-13px;right:10px;background:var(--canvas,Canvas)}' +
  '.sae-controls [data-sae-split="file"]>.sae-button{height:auto;padding:1px 6px;font-size:11px;line-height:13px;border-radius:4px}' +
  ".sae-controls .sae-split>.sae-button:not(:last-of-type){border-right-width:0;border-top-right-radius:0;border-bottom-right-radius:0;padding:4px 6px}" +
  ".sae-controls .sae-split>.sae-button:not(:first-of-type){border-top-left-radius:0;border-bottom-left-radius:0}" +
  ".sae-controls .sae-split>.sae-split-toggle{width:16px;padding:0 1px}.sae-split-toggle>svg{width:12px;height:12px}" +
  ".sae-spin::before{content:'';display:inline-block;width:9px;height:9px;margin-right:6px;vertical-align:-1px;" +
  "border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:sae-spin .8s linear infinite}" +
  "@keyframes sae-spin{to{transform:rotate(360deg)}}";
