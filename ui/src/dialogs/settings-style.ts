// The Settings window's look: the original's (settings_ui/src/settings/styles.css and its components).
import { ACCENT_DARK } from "./run";
import { STYLE } from "../editor/toolbar";

const DARK = ":is(html.night-mode,body.nightMode,[data-bs-theme=dark])";
const FILL_DARK = "{--accent-fill:#8ab4ff;--accent-fill-text:#06111f}";
const LINE = "color-mix(in srgb,var(--border,currentColor) 78%,transparent)";
const FAINT = "color-mix(in srgb,var(--border,ButtonBorder) 86%,transparent)";
const SUBTLE = "color:var(--sae-subtle,currentColor)";

export const SETTINGS_STYLE =
  ".sae-settings{--accent-bg:color-mix(in srgb,#1d4ed8 12%,transparent);--accent-strong:color-mix(in srgb,#1d4ed8 20%,transparent);--accent-border:color-mix(in srgb,#1d4ed8 76%,var(--border,ButtonBorder));" +
  "--accent-focus:color-mix(in srgb,#1d4ed8 34%,transparent);--accent-text:color-mix(in srgb,#123a8c 86%,var(--fg,CanvasText));--accent-fill:#1d4ed8;--accent-fill-text:#fff;" +
  "background:var(--canvas,Canvas);box-sizing:border-box;color:var(--fg,CanvasText);font-family:inherit;font-size:12px;min-height:100vh;padding:28px 28px 120px}" +
  `${DARK} .sae-settings${ACCENT_DARK}${DARK} .sae-settings${FILL_DARK}` +
  ".sae-settings [hidden]{display:none!important}.sae-hero,.sae-tabs,.sae-tab-panel{margin:0 auto;max-width:920px}" +
  // the head and the tabs; as in the original, Anki's own style rounds the tabs and the choices
  ".sae-hero{align-items:flex-start;display:flex;gap:16px;justify-content:space-between;margin-bottom:24px}.sae-settings h1{font-size:2rem;line-height:1.1;margin:0}" +
  `.sae-eyebrow{${SUBTLE};font-size:.78rem;letter-spacing:.12em;margin:0 0 6px;text-transform:uppercase}.sae-summary{${SUBTLE};max-width:38rem}` +
  ".sae-hero-meta{align-items:flex-end;display:grid;gap:10px;justify-items:end}.sae-version{border:1px solid color-mix(in srgb,var(--border,currentColor) 76%,transparent);border-radius:7px;font-weight:600;padding:4px 8px}" +
  ".sae-tabs{display:flex;gap:8px;margin-bottom:20px}.sae-settings :is(.sae-tab,.sae-button){appearance:none;box-sizing:border-box;background:transparent;border:1px solid var(--border,ButtonBorder);color:inherit;cursor:pointer;font:inherit;font-size:12px;font-weight:400;margin:0;min-height:30px;padding:4px 10px}.sae-settings .sae-button{border-radius:7px}" +
  ".sae-settings :is(.sae-tab,.sae-button):hover{text-decoration:underline}" +
  ".sae-settings :is(.sae-tab[aria-selected=true],.sae-primary){background:var(--accent-bg);border-color:var(--accent-border);box-shadow:inset 0 0 0 1px var(--accent-border);color:var(--accent-text);font-weight:700}" +
  ".sae-settings :is(.sae-tab,.sae-button,.sae-choice,select,input:not([type=checkbox])):focus-visible{border-color:var(--accent-border);outline:2px solid var(--accent-focus);outline-offset:2px}" +
  ".sae-settings .sae-error{color:var(--accent-danger,#b42318);margin:0}" +
  // the footer
  `.sae-settings footer{background:var(--canvas,Canvas);bottom:0;margin:20px 0 0;padding:0 0 12px;position:sticky;z-index:10}.sae-settings footer>div{align-items:center;border-top:1px solid ${LINE};box-sizing:border-box;` +
  "display:flex;flex-wrap:wrap;gap:16px;justify-content:space-between;margin:0 auto;max-width:920px;padding:14px 0 0}" +
  ".sae-settings footer .sae-button:disabled{cursor:default;opacity:.45;text-decoration:none}" +
  // sections and cards
  `.sae-stack{display:grid;gap:16px}.sae-settings :is(h2,h3,h4){margin:0}.sae-settings h3{font-size:1rem}.sae-section{display:grid;gap:12px;margin-top:2px}.sae-section-header{display:grid;gap:4px}.sae-section-header p{${SUBTLE};margin:0}` +
  ".sae-card{align-content:start;border-top:1px solid var(--border,rgba(0,0,0,.12));display:grid;gap:12px 16px;grid-template-columns:minmax(130px,190px) minmax(0,1fr);padding:16px 0 18px}" +
  ".sae-card header{align-content:start;display:grid;gap:8px;min-height:27px}.sae-card-title{align-items:flex-start;display:flex;gap:8px;min-width:0}.sae-card-title>div{display:grid;gap:3px;min-width:0}" +
  `.sae-card h4{font-size:.9rem}.sae-card-title p{${SUBTLE};font-size:.8rem;line-height:1.35;margin:0}.sae-card-title .sae-drawn,.sae-row-name .sae-drawn{color:var(--fg,currentColor)}` +
  ".sae-drawn{align-items:center;display:inline-flex;flex:0 0 auto}.sae-card-controls{align-items:start;display:flex;flex-wrap:wrap;gap:8px}" +
  ".sae-card-body{align-content:start;display:grid;gap:14px;grid-column:2;min-height:27px}" +
  // nothing more to set: one line
  ".sae-card.sae-bare{grid-template-columns:1fr;padding:8px 0}.sae-bare header{align-items:center;gap:8px 16px;grid-template-columns:minmax(0,1fr) auto}.sae-bare .sae-card-title>div{align-items:baseline;display:flex;flex-wrap:wrap;gap:0 10px}" +
  // the toolbar's preview: the editor's own look, twice the class against this window's buttons
  STYLE.replaceAll(".sae-controls", ".sae-preview-bar.sae-preview-bar") +
  `.sae-preview{background:var(--canvas,Canvas);border-bottom:1px solid ${LINE};min-height:44px;padding:4px 0;position:sticky;top:0;z-index:5}.sae-preview .sae-preview-bar.sae-preview-bar{margin:0}` +
  // the shortcuts
  `.sae-intro{${SUBTLE};margin:0;max-width:44rem}.sae-shortcuts{column-gap:32px;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr))}` +
  `.sae-shortcut{align-content:center;align-items:center;border-top:1px solid ${LINE};display:grid;gap:4px 6px;grid-template-columns:minmax(0,1fr) 150px auto auto;min-height:40px;padding:4px 0}` +
  ".sae-shortcut-name{align-items:center;display:flex;gap:8px;min-width:0}.sae-shortcut-name svg{flex:0 0 18px}.sae-shortcut .sae-button{align-items:center;display:inline-flex;height:30px;justify-content:center;min-width:30px;padding:0}" +
  ".sae-shortcut input{background:var(--canvas-elevated,Field);border:1px solid var(--border,ButtonBorder);border-radius:5px;box-sizing:border-box;color:var(--fg,FieldText);cursor:pointer;font:inherit;height:30px;padding:4px 8px;width:100%}" +
  `.sae-shortcut input::placeholder{${SUBTLE};opacity:1}` +
  ".sae-shortcut .sae-note{color:var(--accent-danger,#b42318);grid-column:1/-1;justify-self:end}.sae-shortcut .sae-note:empty{display:none}" +
  ".sae-size{align-items:center;display:flex;gap:10px;min-height:30px}.sae-size>input{accent-color:var(--accent-fill);flex:1;margin:0;min-width:0}" +
  ".sae-settings .sae-looks{grid-template-columns:repeat(auto-fit,minmax(200px,260px))}" +
  // a group's buttons
  ".sae-panel-rows{align-content:start;background:var(--canvas-inset,rgba(0,0,0,.03));border:1px solid var(--border,rgba(0,0,0,.12));border-radius:6px;box-shadow:inset 3px 0 0 var(--accent-border);display:grid;grid-column:2;min-width:0;padding:4px 10px}" +
  ".sae-panel-row{align-items:center;display:grid;gap:10px;grid-template-columns:minmax(0,1fr) auto;min-height:38px;padding:6px 0}.sae-panel-row+.sae-panel-row{border-top:1px solid var(--border,rgba(0,0,0,.12))}" +
  `.sae-row-copy{display:grid;gap:3px;min-width:0}.sae-row-name{align-items:center;display:flex;font-size:.86rem;gap:8px}.sae-row-about{${SUBTLE};font-size:.78rem;line-height:1.35}.sae-panel-row .sae-card-controls{align-items:center;justify-content:end}` +
  // the fields
  ".sae-settings .sae-field{align-content:start;display:grid;font-weight:700;gap:6px}.sae-settings .sae-toggle{align-items:center;display:inline-flex;gap:6px;justify-self:start;min-height:27px}.sae-card-controls .sae-toggle{cursor:pointer}" +
  `.sae-iconed{align-items:center;display:inline-flex;gap:8px;min-width:0}.sae-iconed .sae-drawn{${SUBTLE}}.sae-note{${SUBTLE};font-size:11px;font-weight:500;line-height:1.35}` +
  ".sae-cells{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}" +
  `.sae-settings .sae-choices{display:flex;flex-wrap:wrap;gap:6px}.sae-settings .sae-choice{align-items:center;appearance:none;box-sizing:border-box;background:color-mix(in srgb,var(--canvas-elevated,ButtonFace) 88%,transparent);border:1px solid ${FAINT};` +
  "border-radius:var(--border-radius-large,7px);color:inherit;cursor:pointer;display:inline-flex;font:inherit;font-size:11px;font-weight:400;gap:5px;margin:0;min-height:30px;padding:3px 9px}.sae-settings .sae-choice:hover{background:var(--accent-bg);border-color:var(--accent-border)}" +
  ".sae-settings .sae-choice[aria-checked=true]{background:var(--accent-strong);border-color:var(--accent-border);box-shadow:inset 0 0 0 1px var(--accent-border),0 0 0 1px color-mix(in srgb,var(--accent-border) 24%,transparent);color:var(--accent-text);font-weight:700}" +
  `.sae-settings .sae-number{align-items:center;display:inline-flex;gap:4px;min-width:0}.sae-settings .sae-unit{${SUBTLE};font-size:11px;font-weight:700;line-height:1}.sae-field .sae-number input{width:5.5em}` +
  // the advanced settings
  ".sae-settings .sae-advanced label{align-content:end;display:grid;gap:6px}.sae-settings .sae-advanced .sae-check{align-items:center;align-self:end;display:flex;gap:8px;min-height:30px}.sae-settings .sae-advanced .sae-number{display:flex;width:100%}" +
  `.sae-settings .sae-advanced .sae-name>span{${SUBTLE}}.sae-settings select{background:var(--canvas-elevated,Field);border:1px solid var(--border,ButtonBorder);border-radius:6px;box-sizing:border-box;color:var(--fg,FieldText);font:inherit;min-height:30px;padding:4px 8px;width:100%}` +
  // the Presets and Triggers tabs
  ".sae-preset-layout{display:grid;gap:18px;grid-template-columns:minmax(0,240px) minmax(0,1fr)}:is(.sae-preset-list,.sae-preset-editor,.sae-preset-steps,.sae-preset-part){display:grid;gap:12px}.sae-preset-list{align-content:start;min-width:0}" +
  ".sae-preset-item{appearance:none;background:transparent;border:1px solid var(--border,ButtonBorder);border-radius:var(--border-radius-large,7px);box-sizing:border-box;color:inherit;cursor:pointer;display:grid;gap:2px;margin:0;min-height:44px;min-width:0;padding:7px 8px;text-align:left;width:100%}" +
  `.sae-preset-item>*{min-width:0;overflow-wrap:anywhere}.sae-preset-item[aria-current]{border-color:var(--accent-border);box-shadow:inset 0 0 0 1px var(--accent-border);font-weight:700}.sae-preset-item small{${SUBTLE};font-size:11px;font-weight:400}` +
  ".sae-preset-actions{align-items:end;display:flex;flex-wrap:wrap;gap:8px}.sae-preset-part{border-top:1px solid color-mix(in srgb,var(--border-subtle,var(--border,currentColor)) 80%,transparent);padding-top:14px}" +
  `.sae-preset-heading{display:grid;gap:3px}.sae-preset-heading span{${SUBTLE}}.sae-preset-step{border:1px solid color-mix(in srgb,var(--border,currentColor) 70%,transparent);border-radius:7px;display:grid;gap:12px;padding:12px}` +
  ".sae-preset-step header{align-items:center;display:flex;flex-wrap:wrap;gap:8px;justify-content:space-between}.sae-preset-step header strong{flex:1}" +
  ".sae-settings .sae-grip{align-items:center;background:none;border:0;border-radius:5px;box-shadow:none;color:inherit;cursor:grab;display:flex;margin:0;opacity:.6;padding:4px 1px;touch-action:none}.sae-settings .sae-grip:is(:hover,:focus-visible):enabled{opacity:1}" +
  ".sae-settings .sae-grip:focus-visible{outline:2px solid var(--accent-focus)}.sae-settings .sae-grip:disabled{cursor:default;opacity:.25}.sae-dragging{user-select:none}.sae-dragging .sae-preset-step:not(.sae-dragged){transition:transform .15s}" +
  ".sae-preset-step.sae-dragged{background:var(--canvas,Canvas);border-color:var(--accent-border);box-shadow:0 6px 18px rgb(0 0 0/25%);position:relative;z-index:1}.sae-dragged .sae-grip{cursor:grabbing}" +
  ".sae-preset-empty{display:grid;gap:10px;justify-items:start}.sae-settings :is(.sae-preset-empty,.sae-error) p{margin:0}" +
  ".sae-preset-layout input:not([type=checkbox]){appearance:none}.sae-preset-layout :is(select,input:not([type=checkbox])){background:var(--canvas-elevated,Field);border:1px solid var(--border,ButtonBorder);border-radius:5px;box-sizing:border-box;color:var(--fg,FieldText);font:inherit;font-size:11px;min-height:30px;padding:4px 8px;width:100%}" +
  // as in the original: Anki's own style rounds these buttons and greys them out
  ".sae-preset-tab .sae-section{margin-top:0}.sae-preset-tab h3{font-size:1.17em;margin:1em 0}.sae-preset-layout .sae-button{border-radius:var(--border-radius-large,7px)}" +
  ".sae-preset-layout .sae-button:disabled{background:var(--button-gradient-end,transparent);color:var(--fg-disabled,GrayText);cursor:not-allowed}" +
  ".sae-preset-layout .sae-cells .sae-toggle{align-self:end;font-weight:700;min-height:30px}" +
  ".sae-settings .sae-preset-layout select{border-radius:6px}.sae-preset-layout input[type=number]{width:66px}" +
  // the Diagnostics tab
  ".sae-stack.sae-diagnostics{gap:14px}.sae-diagnostics .sae-section{margin-top:0}.sae-diagnostics .sae-section+.sae-section{border-top:1px solid color-mix(in srgb,var(--border-subtle,var(--border,currentColor)) 80%,transparent);padding-top:18px}.sae-settings .sae-diagnostics .sae-button{border-radius:var(--border-radius-large,7px)}.sae-diagnostics-log,.sae-diagnostics .sae-actions{align-items:center;display:flex;flex-wrap:wrap;gap:12px}.sae-diagnostics .sae-actions{gap:10px}" +
  ".sae-facts{display:grid;margin:0}.sae-facts>div{border-top:1px solid color-mix(in srgb,var(--border-subtle,var(--border,currentColor)) 80%,transparent);column-gap:18px;display:grid;grid-template-columns:minmax(150px,220px) minmax(0,1fr);padding:10px 0}" +
  `.sae-facts>div:first-child{border-top:0;padding-top:0}.sae-facts dt{${SUBTLE};font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase}.sae-facts dd{margin:0;word-break:break-word}` +
  `.sae-diagnostics-status{display:grid;gap:6px}.sae-diagnostics-status p{${SUBTLE};margin:0}.sae-report{background:var(--canvas,Canvas);border:1px solid ${LINE};margin:0;overflow:auto;padding:12px}` +
  ".sae-resources{display:grid;gap:8px;justify-items:end;max-width:380px;text-align:right}.sae-resources h2{font-size:.82rem}.sae-resources div{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end}" +
  ".sae-resource{align-items:center;border:1px solid var(--border,ButtonBorder);border-radius:7px;color:inherit;display:inline-flex;flex-wrap:wrap;gap:6px;min-height:27px;padding:4px 8px;text-decoration:none}.sae-resource:hover{text-decoration:underline}" +
  `.sae-resources p{${SUBTLE};line-height:1.35;margin:0}` +
  // the check boxes
  ".sae-settings input[type=checkbox]{appearance:none;background:var(--canvas-elevated,#fff);border:1px solid color-mix(in srgb,ButtonBorder 82%,transparent);border-radius:3px;box-sizing:border-box;color:HighlightText;cursor:inherit;display:inline-grid;flex:0 0 13px;height:13px;margin:0;place-content:center;width:13px}" +
  '.sae-settings input[type=checkbox]::before{border:solid currentColor;border-width:0 0 2px 2px;content:"";height:4px;transform:rotate(-45deg) scale(0);width:7px}' +
  ".sae-settings input[type=checkbox]:checked{background:var(--accent-fill);border-color:var(--accent-fill);color:var(--accent-fill-text)}.sae-settings input[type=checkbox]:checked::before{transform:rotate(-45deg) scale(1)}" +
  ".sae-settings input[type=checkbox]:focus-visible{outline:2px solid var(--accent-focus);outline-offset:2px}" +
  // the warning that the Settings button is hidden
  ".sae-warning{align-items:center;background:color-mix(in srgb,#f59e0b 10%,var(--canvas,Canvas));border:1px solid color-mix(in srgb,#d97706 38%,var(--border,ButtonBorder));border-left:4px solid #d97706;border-radius:7px;display:grid;gap:12px;grid-template-columns:minmax(0,1fr) 96px;padding:10px 12px}" +
  ".sae-warning>div{display:grid;gap:4px;min-width:0}.sae-warning strong{font-size:.9rem}.sae-warning .sae-thumbnail{appearance:none;background:transparent;border:0;border-radius:6px;cursor:pointer;display:block;justify-self:end;line-height:0;padding:0}" +
  `.sae-warning .sae-thumbnail:focus{outline:2px solid color-mix(in srgb,#d97706 45%,transparent);outline-offset:2px}.sae-warning img{border:1px solid ${FAINT};border-radius:6px;display:block}` +
  ".sae-thumbnail img{aspect-ratio:801/530;object-fit:cover;width:96px}.sae-warning .sae-warning-picture{grid-column:1/-1;max-width:min(100%,520px);width:100%}" +
  // the warning before Batch replaces a field's content; its buttons end the box
  ".sae-warning.sae-replaces{gap:6px;grid-template-columns:minmax(0,1fr)}.sae-replaces p{color:inherit;overflow-wrap:anywhere}.sae-replaces .sae-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px}.sae-replaces [data-testid=batch-warning-off]{margin-right:auto}" +
  // a setting that the window points at
  ".sae-settings .sae-pointed{border-radius:4px;outline:2px solid var(--accent-border);outline-offset:4px;background:var(--accent-bg)}@media (prefers-reduced-motion:no-preference){.sae-settings .sae-pointed{animation:sae-pointed .6s ease-in-out 2 alternate}}@keyframes sae-pointed{from{background:transparent;outline-color:transparent}}" +
  // a tooltip with a moving picture
  `.sae-tooltip:has(video){max-width:min(360px,calc(100vw - 24px));padding:8px;white-space:normal}.sae-tooltip video{border:1px solid ${FAINT};border-radius:6px;display:block;height:auto;margin-top:8px;max-width:100%;width:min(320px,calc(100vw - 48px))}` +
  "@media (max-width:720px){.sae-settings{padding:20px}.sae-hero{align-items:stretch;flex-direction:column}.sae-hero-meta{justify-items:start}.sae-resources{justify-items:start;max-width:none;text-align:left}.sae-resources div{justify-content:flex-start}.sae-facts>div{grid-template-columns:1fr;row-gap:4px}.sae-tabs{flex-wrap:wrap}.sae-card{grid-template-columns:1fr}:is(.sae-card-body,.sae-panel-rows){grid-column:1}:is(.sae-cells,.sae-preset-layout){grid-template-columns:1fr}}";
