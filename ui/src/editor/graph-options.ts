// The graph's texts, icons, settings and styles.
import type {
  GraphRecordingCondition,
  GraphSmoothness,
  GraphVoiceLock,
  GraphVoiceRange,
  QuickKey,
} from "../shared/contracts";
import { GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE } from "../shared/contracts";
import { t } from "../shared/t";
import { FLAG_HEIGHT, FLAG_WIDTH } from "./graph-model";

export const GRAPH_TEXT = {
  aria: t`Audio graph`,
  imageAria: t`Audio pitch and intensity visualization`,
  play: t`Play`,
  description:
    t`To draw an accurate graph, we need to know some details about the speaker and surroundings.`,
  connect: t`Connect holes in graph`,
  connectNote:
    t`Bridges tiny missing gaps when the pitch line disappears for a moment.`,
  draw: t`Draw`,
  drawTitle: t`Draw a pitch/intensity graph`,
  zoomGroup: t`Graph zoom`,
  zoomIn: t`Zoom in`,
  zoomOut: t`Zoom out`,
  zoomSelection: t`Zoom to selection`,
  zoomFit: t`Fit whole clip`,
  resizeStart: t`Resize selection start`,
  resizeEnd: t`Resize selection end`,
  repeating: (seconds: number) => t`Repeating in ${seconds}s`,
  noSelection: t`Select part of the graph before zooming to a selection.`,
};

// The zoom buttons' icons, as the original drew them (Lucide); here, not in icons.ts, so they stay out of the core bundle.
export const CIRCLE = '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>';
export const ZOOM_ICONS = {
  in: `${CIRCLE}<path d="M11 8v6"/><path d="M8 11h6"/>`,
  out: `${CIRCLE}<path d="M8 11h6"/>`,
  selection:
    '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/>' +
    '<path d="M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="12" r="3"/><path d="m16 16-1.9-1.9"/>',
  fit: '<path d="M15 3h6v6"/><path d="m21 3-7 7"/><path d="m3 21 7-7"/><path d="M9 21H3v-6"/>',
} as const;

export function zoomIcon(name: keyof typeof ZOOM_ICONS): string {
  return (
    '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    `stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ZOOM_ICONS[name]}</svg>`
  );
}

export type Option<T extends string> = readonly [T, string, string]; // value, label, tooltip

export interface GraphChoice {
  key: Extract<
    QuickKey,
    | "graph_voice_range"
    | "graph_recording_condition"
    | "graph_voice_lock"
    | "graph_smoothness"
  >;
  slug: string;
  title: string;
  note: string;
  options: ReadonlyArray<Option<string>>;
}

export const VOICES: ReadonlyArray<Option<GraphVoiceRange>> = [
  [
    "bass",
    t`Bass voice`,
    t`Lowest adult voices.\nExample: deep male narration or a bass singer.`,
  ],
  ["low", t`Low voice`, t`Lower voices.\nExample: most adult male speech.`],
  [
    "general",
    t`Normal voice`,
    t`Middle-range voices.\nExample: mixed speakers or any clip where you are not sure yet.`,
  ],
  ["high", t`High voice`, t`Higher voices.\nExample: many adult female voices.`],
  [
    "child",
    t`Child/falcetto`,
    t`Highest voices.\nExample: children, teens, or strong falsetto.`,
  ],
];
export const CONDITIONS: ReadonlyArray<Option<GraphRecordingCondition>> = [
  ["auto", t`Auto`, t`Lets the analyzer guess the best setting for this clip.`],
  [
    "very_noisy",
    t`Very noisy`,
    t`For heavy background noise.\nExample: street traffic, train noise, cafe chatter, or strong fan hiss.`,
  ],
  [
    "noisy",
    t`Noisy`,
    t`For noticeable noise.\nExample: classroom recordings, office hum, or distant chatter.`,
  ],
  [
    "normal",
    t`Normal¦recording`,
    t`For everyday recordings.\nExample: phone speech in a mostly quiet room.`,
  ],
  [
    "clean",
    t`Clean`,
    t`For clean close-mic audio.\nExample: headset speech or a quiet study room.`,
  ],
  [
    "studio",
    t`Studio`,
    t`For very clean recordings.\nExample: treated room audio or a studio microphone.`,
  ],
];
export const LOCKS: ReadonlyArray<Option<GraphVoiceLock>> = [
  [
    "loose",
    t`Loose`,
    t`Follows quick jumps more easily.\nUse this when you want more detail, even if the line looks jumpy.`,
  ],
  [
    "balanced",
    t`Balanced`,
    t`Keeps natural changes but filters some sudden jumps.\nGood default for most speech.`,
  ],
  [
    "stable",
    t`Stable`,
    t`Ignores more sudden jumps and keeps the line steadier.\nUse this when the graph keeps hopping between harmonics.`,
  ],
];
export const SMOOTHNESS: ReadonlyArray<Option<GraphSmoothness>> = [
  [
    "raw",
    t`Raw`,
    t`Least smoothed graph.\nShows the most detail, but the pitch line can have many sharp angles.`,
  ],
  [
    "balanced",
    t`Balanced`,
    t`Good default for most speech.\nKeeps visible detail while reducing small jagged changes.`,
  ],
  [
    "smooth",
    t`Smooth`,
    t`Cleaner graph for reading overall intonation.\nHides more tiny bends and angles.`,
  ],
  [
    "very_smooth",
    t`Very smooth`,
    t`Smoothest graph.\nBest when you only need the broad pitch movement, not every small corner.`,
  ],
];

// The Graph popover's groups, in the original's order (F-GRA-11).
export const GRAPH_CHOICES: readonly GraphChoice[] = [
  {
    key: "graph_voice_range",
    slug: "voice-range",
    title: t`Speaker's voice`,
    note: t`Who is speaking on the recording? How low or high is the voice you hear?`,
    options: VOICES,
  },
  {
    key: "graph_recording_condition",
    slug: "recording-condition",
    title: t`Recording condition`,
    note: t`How noisy or echoey is the recording around the speaker?`,
    options: CONDITIONS,
  },
  {
    key: "graph_voice_lock",
    slug: "voice-lock",
    title: t`Voice lock`,
    note: t`How much should the pitch line ignore quick jumps and stay on the same voice?`,
    options: LOCKS,
  },
  {
    key: "graph_smoothness",
    slug: "smoothness",
    title: t`Smoothness`,
    note: "",
    options: SMOOTHNESS,
  },
];
export const DROPOUTS: {
  key: "graph_connect_short_dropouts_ms";
  min: number;
  max: number;
  step: number;
} = {
  key: "graph_connect_short_dropouts_ms",
  min: GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE[0],
  max: GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE[1],
  step: 30,
};

export function clampDropouts(raw: number): number {
  return Math.min(DROPOUTS.max, Math.max(DROPOUTS.min, Math.round(raw)));
}

export const GRAPH_STYLE =
  ".sae-graph{flex:1 0 100%;display:grid;grid-template-columns:auto minmax(0,1fr) auto;grid-template-areas:'actions graph zoom' '. scroll zoom' '. settings zoom';" +
  "gap:0 10px;align-items:start;color:var(--fg,inherit);--sae-accent:#1d4ed8;--sae-progress:#7a1600;--sae-voice:#0f766edb}" +
  ":is(html.night-mode,body.nightMode,[data-bs-theme=dark]) .sae-graph{--sae-accent:#8ab4ff;--sae-progress:#ff8a80;--sae-voice:#facc15f0}" +
  "@media (max-width:680px){.sae-graph{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:'actions zoom' 'graph graph' 'scroll scroll' 'settings settings'}" +
  ".sae-graph .sae-graph-zoom{flex-direction:row;justify-self:end}.sae-graph .sae-graph-actions{min-width:0;padding-bottom:0}.sae-graph .sae-graph-settings>label{flex:1 1 180px}}" +
  ".sae-graph-actions{grid-area:actions;align-self:stretch;display:grid;place-content:center;min-width:58px;padding-bottom:10px}.sae-graph-plot{grid-area:graph;position:relative;min-width:0}" +
  ".sae-graph-plot>canvas{display:block;width:100%}" +
  ".sae-graph-plot:focus{outline:none}.sae-graph-plot:focus-visible:not(.sae-clicked){outline:2px solid #2563eb;outline-offset:1px}" +
  ".sae-graph-zoom{grid-area:zoom;align-self:start;display:flex;flex-direction:column;gap:4px}.sae-graph-zoom[hidden]{display:flex;visibility:hidden}" +
  ".sae-graph .sae-graph-zoom button{width:26px;height:27px;display:grid;place-items:center;margin:0;padding:0;border:1px solid var(--sae-border);border-radius:7px;" +
  "background:transparent;color:inherit;cursor:pointer}" +
  ".sae-graph .sae-graph-zoom button:is(:disabled,[aria-disabled=true]){opacity:.45;cursor:not-allowed}" +
  ".sae-time-scrollbar{grid-area:scroll;min-width:0;margin-top:6px}.sae-time-scrollbar[hidden]{display:none}" +
  ".sae-time-scrollbar-scroll{height:14px;max-width:100%;overflow-x:auto;overflow-y:hidden;scrollbar-width:thin}" +
  ".sae-time-scrollbar-spacer{height:1px}" +
  // Under .sae-graph, so that Anki's own style of every button does not win.
  ".sae-graph .sae-on-voice{cursor:ew-resize}" +
  ".sae-graph .sae-graph-play{width:58px;height:58px;display:grid;place-items:center;border:1px solid #2563eb;border-radius:8px;background:transparent;color:#2563eb;cursor:pointer}" +
  ".sae-graph .sae-graph-play:is(:hover,:focus-visible):not(:disabled){background:#1d4ed8;border-color:#1d4ed8;color:#fff}" +
  ".sae-graph-play:disabled{opacity:.45;cursor:not-allowed}.sae-graph-play>svg{width:34px;height:34px}" +
  ".sae-graph-selection,.sae-graph-shade,.sae-selection-handle{position:absolute;left:0;box-sizing:border-box}.sae-graph-selection[hidden],.sae-graph-shade[hidden],.sae-graph .sae-selection-handle[hidden]{display:none}" +
  ".sae-graph-selection{border:1px solid;border-color:var(--sae-accent) currentColor;opacity:.65;pointer-events:none}.sae-graph-selection.draft{opacity:1;border-color:currentColor;border-style:dashed}" +
  // As dark as the original's two layers of 18 %, without the blur of the upper one.
  ".sae-graph-shade{background:rgb(0 0 0/33%);pointer-events:none}" +
  ".sae-graph .sae-selection-handle{display:flex;padding:0;flex-direction:column;align-items:center;justify-content:center;gap:9px;background:var(--button-bg,ButtonFace);color:var(--fg,ButtonText);" +
  "border:1px solid var(--border-subtle,var(--sae-border));border-radius:5px;cursor:col-resize;touch-action:none}.sae-selection-handle>span{display:block;width:6px;border-top:1px solid currentColor}" +
  ".sae-graph .sae-selection-handle:is(:hover,.dragging){box-shadow:0 0 5px currentColor}" +
  ".sae-graph-cursor{position:absolute;left:0;top:0;z-index:9;width:1.5px;opacity:.95;background:var(--sae-progress);pointer-events:none;will-change:transform}" +
  `.sae-graph-flag{position:absolute;left:0;top:0;z-index:9;width:${FLAG_WIDTH}px;height:${FLAG_HEIGHT}px;box-sizing:border-box;font-size:10px;font-weight:700;` +
  "line-height:18px;text-align:center;white-space:nowrap;border:1px solid var(--sae-progress);color:var(--sae-progress);border-radius:4px;pointer-events:none;" +
  "background:var(--canvas,Canvas)}.sae-graph-flag>span{font-weight:600;opacity:.62}" +
  // Two backgrounds: Chromium before 111 has no color-mix() and keeps the first.
  ".sae-graph-countdown{position:absolute;inset:0;z-index:3;display:grid;place-items:center;box-sizing:border-box;pointer-events:none;border:1px solid var(--sae-border);border-radius:8px;font-size:72px;font-weight:700;" +
  "line-height:1;background:rgb(128 128 128/25%);background:color-mix(in srgb,var(--canvas,Canvas) 84%,transparent)}" +
  ".sae-graph-settings{grid-area:settings;display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0;padding-top:10px}" +
  ".sae-graph-settings>label{display:inline-flex;align-items:center;gap:6px;box-sizing:border-box;min-height:32px;padding:3px 8px;border:1px solid var(--sae-border);border-radius:7px;" +
  "font-weight:700;white-space:nowrap;color:var(--sae-subtle,GrayText)}" +
  "@supports (color:color-mix(in srgb,red,blue)){.sae-graph-settings>label{border-color:color-mix(in srgb,var(--sae-border) 70%,transparent);" +
  "background:color-mix(in srgb,var(--canvas,Canvas) 92%,var(--sae-border))}}" +
  // Under .sae-graph for the same reason.
  ".sae-graph .sae-graph-settings :is(select,input){box-sizing:border-box;min-height:24px;margin:0;padding:0;border:0;background:transparent;color:var(--fg,CanvasText);font:inherit;font-size:13px;font-weight:400}" +
  ".sae-graph .sae-graph-settings select{min-width:8em;padding-right:18px}" +
  ".sae-graph .sae-graph-settings input{width:61px;padding:2px 5px;border:1px solid var(--sae-border);border-radius:5px;background:var(--canvas-elevated,Canvas);font-size:11px}.sae-graph-settings small{font-size:11px}";

