// editor-test.js: window.__snappyTest, what the e2e and UI tests read of the page. Python sends it only in test mode,
// before the first mount, so none of it counts towards or runs in the editor's own bundles (P12).
import type { GraphSettings } from "../shared/contracts";
import type { MountTiming } from "./core";
import { type FieldControls, type GraphState, mediaUrl, type Menus, type PlayState } from "./shared";

// The parts of the runtime in editor-core.js that the tests look into.
interface Inside {
  loadMs: number;
  timings: MountTiming[];
  fields: Map<number, FieldControls>;
  menus: Menus | null;
  graphSettings(ord: number): GraphSettings;
}

export interface TestApi {
  loadMs: number;
  timings: MountTiming[];
  playing(ord: number): boolean;
  audio(ord: number): HTMLAudioElement | null;
  playback(ord: number): { state: PlayState; repeat: boolean; pause: number; label: string; src: string | null } | null;
  // The <audio> element's load state, as the original's htmlAudioReadinessState.
  readiness(ord: number): { state: "none" | "loading_metadata" | "ready" | "failed"; reason: "audio_error" | null };
  // The graph as the original's e2e read it from its SVG (F-GRA-01): the runtime's part and what was drawn.
  graph(ord: number): (GraphCore & GraphState) | null;
  setCursor(ord: number, ms: number): number | null;
  setViewport(ord: number, startMs: number, endMs: number): void;
  setCursorAtClientX(ord: number, clientX: number): { cursorMs: number; cursorX: number } | null;
}

interface GraphCore {
  active: boolean;
  analyses: number;
  graphButtonLabel: string;
  graphButtonState: string;
  allButtonsDisabled: boolean;
  status: string;
  statusKind: string;
  settings: GraphSettings;
  passes: number; // done since the last move (F-CHO-04)
}

const NO_GRAPH: GraphState = {
  hidden: true,
  hasTrack: false,
  durationMs: 0,
  targetDurationMs: 0,
  take: null,
  sourceFilename: null,
  decoder: null,
  pitchPaths: 0,
  pitchPoints: 0,
  pitchLine: [],
  intensityPoints: 0,
  cursorVisible: false,
  cursorMs: 0,
  anchorMs: 0,
  cursorX: 0,
  progressMs: 0,
  flag: "",
  xAxisLabels: [],
  yAxisLabels: [],
  selection: null,
  markersMs: [],
  draft: null,
  startHandleVisible: false,
  endHandleVisible: false,
  viewportStartMs: 0,
  viewportEndMs: 0,
  colors: { cursor: "", pitch: "", intensity: "" },
  plot: { left: 0, width: 0, redrawnAt: 0 },
  frames: { paintedAt: 0, drawMs: 0, cursorMs: 0, selectionMs: 0, zoomMs: 0, paints: 0 },
};

function createTestApi(runtime: Inside): TestApi {
  const inside = runtime;
  const fields = inside.fields;
  return {
    get loadMs() {
      return runtime.loadMs;
    },
    timings: runtime.timings,
    playing: (ord) => {
      const audio = fields.get(ord)?.audio;
      return !!audio && !audio.paused;
    },
    audio: (ord) => fields.get(ord)?.audio ?? null,
    playback: (ord) => {
      const field = fields.get(ord);
      if (!field) return null;
      const label = field.root.querySelector('[data-sae-command="play"]')?.textContent ?? "";
      // The file it plays, also when it plays the file's copy.
      const own = field.audio?.getAttribute("src") ?? null;
      const src = own?.startsWith("blob:") && field.filename !== null ? mediaUrl(field.filename) : own;
      return { state: field.state, repeat: field.repeat, pause: field.pause, label, src };
    },
    readiness: (ord) => {
      const audio = fields.get(ord)?.audio;
      if (!audio) return { state: "none", reason: null };
      if (audio.error) return { state: "failed", reason: "audio_error" };
      return { state: audio.readyState >= HTMLMediaElement.HAVE_METADATA ? "ready" : "loading_metadata", reason: null };
    },
    graph: (ord) => {
      const field = fields.get(ord);
      if (!field) return null;
      const button = field.root.querySelector<HTMLButtonElement>('[data-sae-command="graph"]');
      const buttons = Array.from(field.root.querySelectorAll<HTMLButtonElement>(".sae-button"));
      return {
        ...(inside.menus?.graphState(field) ?? NO_GRAPH),
        active: field.graph,
        analyses: field.analyses,
        graphButtonLabel: button?.getAttribute("aria-label") ?? button?.textContent ?? "",
        graphButtonState: button?.dataset.saeGraph ?? "graph",
        allButtonsDisabled: buttons.every((node) => node.disabled),
        status: field.status.firstChild?.textContent ?? "",
        statusKind: field.status.dataset.kind ?? "",
        settings: inside.graphSettings(ord),
        passes: field.passes?.done ?? 0,
      };
    },
    setCursor: (ord, ms) => {
      const field = fields.get(ord);
      if (!field) return null;
      inside.menus?.setCursor(field, ms);
      return ms;
    },
    setViewport: (ord, startMs, endMs) => {
      const field = fields.get(ord);
      if (field) inside.menus?.setViewport(field, startMs, endMs);
    },
    setCursorAtClientX: (ord, clientX) => {
      const field = fields.get(ord);
      return field ? (inside.menus?.setCursorAtClientX(field, clientX) ?? null) : null;
    },
  };
}

(window as unknown as { __snappyTestApi: typeof createTestApi }).__snappyTestApi = createTestApi;
