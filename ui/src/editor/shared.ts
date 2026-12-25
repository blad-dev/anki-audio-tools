// What editor-core.js and editor-lazy.js both use (SPEC §5.3). Each bundle carries its own copy of the small
// helpers below; everything else crosses between them only through MenuHost and Menus.
import type {
  BridgeCommand,
  ConvertFormat,
  Copied,
  EditOp,
  GraphEvent,
  GraphSettings,
  HistoryDirection,
  QuickKey,
  PresetOption,
  QuickSettings,
  RecordingEvent,
  StatusKind,
  TakeEvent,
  DenoiseAlgorithm,
  SizeReductionMode,
  SourceInfoEvent,
  ToolbarButton,
  KeyCommand,
  ToolbarCommand,
} from "../shared/contracts";

import type { Commands } from "./commands";
import type { Range } from "./region";
import { t } from "../shared/t";

export type { Range };
export type QuickKind = "speed" | "volume";
export type ChoiceKind = "convert" | "share" | "reduce-size" | "denoise" | "remove-pauses" | "pitch-hum";
export type MenuKind = HistoryDirection | "play" | "file" | "graph" | "record-voice" | "preset" | "copy-file" | "copy-selection" | "copy-recording" | "region" | QuickKind | ChoiceKind;
export type TakeCommand = Extract<ToolbarCommand, "record-voice" | "play-recording" | "share-recording" | "show-recording-file">;
export type PlayState = "stopped" | "playing" | "paused";

// What the user placed on a file's graph (F-GRA-05, F-GRA-06): kept by file name, so each file of a field has its own.
export interface Mark {
  cursorMs: number;
  // undefined: the graph has not drawn this file yet, and will select the whole clip, as the original did.
  selection?: Range | null;
  // The marker strip's (F-CHO-01), in order; undefined until a graph shows them.
  markers?: number[];
  // The selection came from Back, Forward or auto-advance: the whole clip then counts as one too (F-CHO-02).
  stepped?: boolean;
  // Play starts at the selection's start, wherever the cursor is, until the cursor is placed again.
  fromStart?: boolean;
}

// An Ogg clip's WAV copy to seek in: its blob URL (null: not there, or it could not be made) and the wait for it.
export interface AudioCopy {
  filename: string;
  url: string | null;
  made: Promise<void> | null;
}

export interface FieldControls {
  ord: number;
  // The field's audio files in field order, and the picked one the toolbar acts on (SPEC C8).
  files: string[];
  file: number;
  filename: string | null; // files[file]; null: the user removed the field's audio by hand
  preset: number; // the one its Preset button runs, by position in the menu
  root: HTMLElement;
  status: HTMLElement;
  audio: HTMLAudioElement | null;
  histories: Record<HistoryDirection, string[]>[]; // each file's, by position
  history: Record<HistoryDirection, string[]>; // the picked file's
  // Playback (F-PLY-01..03): Repeat and its pause are this field's own, from the Play menu (F-TB-06).
  state: PlayState;
  repeat: boolean;
  pause: number;
  wait: ReturnType<typeof setTimeout> | null;
  ready: (() => void) | null; // cancels the wait for an edited file's metadata
  afterEdit: boolean;
  exhausted: boolean;
  due: boolean; // a gesture held it back while the next pass, or the first one's file, was on its way
  held: boolean; // a gesture holds the playback: it is paused, and goes on afterwards
  asked: number; // when playback was last started, as performance.now() has it
  once: (() => void) | null; // this pass is the only one, whatever Repeat says, and what follows it (SPEC C26)
  moved: boolean; // the cursor or selection moved while the audio was paused: the next Play starts from there
  copy: AudioCopy | null;
  // The graph (F-TB-07, F-GRA-01): asked for on this note, the analysis drawn, and how many were drawn.
  graph: boolean;
  track: GraphEvent | null;
  analyses: number;
  marks: Map<string, Mark>;
  // Where the playing window ends (a selection's end, else the clip's), and the frame that moves the cursor line.
  windowEnd: number;
  frame: number;
  // Auto-advance (F-CHO-04), from the start of a playback: the passes done, and after how many the selection moves.
  passes: { done: number; of: number } | null;
  passStart: number; // where a pass over the whole clip starts: at the cursor Play began from (F-PLY-02)
  said: string; // the last status that was no work in progress and no error
}

// The commands of the graph's selection toolbar; the main toolbar has none of them (F-TB-18).
export type RegionOp = Extract<ToolbarCommand, "copy-selection" | "delete-selection" | "delete-rest">;
export interface RegionButton {
  command: RegionOp;
  mode: ToolbarButton["mode"];
}

// What the menus may ask of the runtime in editor-core.js.
export interface MenuHost {
  readonly note: string;
  /** The field whose command runs: every toolbar is locked until it ends (F-OPS-22). */
  readonly busy: FieldControls | null;
  /** Why the audio engine cannot work yet (SPEC §7), "" once it can. */
  readonly engine: string;
  /** What the Preset menu lists (F-TB-10). */
  readonly presets: readonly PresetOption[];
  runPreset(field: FieldControls): void;
  /** The delete buttons the settings show in the graph's selection toolbar. */
  readonly regionButtons: readonly RegionButton[];
  /** How far apart the graph's markers start; null while nothing uses markers. */
  readonly markerIntervalMs: number;
  /** The graph shows the buttons at the selection's edges, and the marker strip. */
  readonly markerShift: boolean;
  readonly markerStrip: boolean;
  quickValue<K extends QuickKey>(ord: number, key: K): QuickSettings[K];
  setLocal<K extends QuickKey>(ord: number, key: K, value: QuickSettings[K]): void;
  /** The pause between repeats, in seconds; the field position keeps it for later notes. */
  setPause(field: FieldControls, seconds: number): void;
  /** What a press on the toolbar's Play does. */
  playPause(field: FieldControls): void;
  playFromStart(field: FieldControls): void;
  /** The page still has the field. */
  shows(field: FieldControls): boolean;
  /** The field whose toolbar holds ``target``. */
  fieldFor(target: EventTarget | null): FieldControls | null;
  /** The selection when it is a part of the clip. */
  partial(field: FieldControls): Range | null;
  send(command: BridgeCommand): void;
  startEdit(field: FieldControls, op: EditOp): void;
  sendHistory(field: FieldControls, direction: HistoryDirection, steps: number): void;
  pickFile(field: FieldControls, index: number): void;
  /** The picked file's cursor and selection; made on first use. */
  mark(field: FieldControls): Mark;
  /** A cursor gesture begins: playing audio pauses (its Pause button stays). True when it was playing. */
  suspend(field: FieldControls): boolean;
  /**
   * A gesture ended: the cursor and selection become what ``patch`` says. ``resume``: playback that ``suspend`` paused
   * goes on from the cursor (or the selection's start); paused audio is moved there for the next Play.
   */
  moved(field: FieldControls, patch: { cursorMs?: number; selection?: Range | null; stepped?: boolean }, resume: boolean): void;
  /** A gesture ended without a change: the audio ``suspend`` paused plays on. */
  resume(field: FieldControls): void;
  /** Draw the field's graph: ``wait`` locks the toolbar as Graph does; else it redraws one already shown. */
  analyze(field: FieldControls, wait: boolean): void;
  endWait(field: FieldControls): void;
  graphSettings(ord: number): GraphSettings;
  /** One pass, of the selection or the whole clip, whatever Repeat says; then ``then``, unless anything stops it. */
  playOnce(field: FieldControls, then: () => void): void;
  /** Every field falls silent. */
  quiet(): void;
  /** ``field``'s command begins: silence, and no other command until ``unlock``. showLock() disables the controls. */
  hold(field: FieldControls): void;
  /** ``hold`` and ``showLock``. */
  lock(field: FieldControls): void;
  showLock(): void;
  unlock(field: FieldControls): void;
  setStatus(field: FieldControls, kind: StatusKind, text: string, more?: { code?: string; title?: string }): void;
}

// The split buttons' menus and popovers, from editor-lazy.js.
export interface Menus {
  readonly commands: Commands;
  /** Gives a toolbar, or the template of one, its tooltips. */
  titles(root: ParentNode): void;
  /** The tooltips that name what the field has chosen, or whether its graph is drawn. */
  syncTitles(field: FieldControls): void;
  open(field: FieldControls, kind: MenuKind): void;
  close(refocus: boolean): void;
  isOpen(): boolean;
  /** Opens or closes the field's Help panel under ``toggle`` (F-STA-03). */
  help(field: FieldControls, toggle: HTMLElement): void;
  /** A shortcut (SPEC C20): runs ``command`` in the field being typed in, else in the first one with audio. */
  key(command: ToolbarCommand | KeyCommand): void;
  /** ``field``'s status says that something runs, or no longer: a long one can be stopped (SPEC C32). */
  working(field: FieldControls, busy: boolean): void;
  /** No tooltip until the pointer or the focus reaches something again. */
  untip(): void;
  /** Whether Redraw waits for an answer first, as there are attempts on the graph (SPEC C45). */
  asks(field: FieldControls): boolean;
  /** After a copy its status offers to remove it again (SPEC C18). */
  offerRemoval(field: FieldControls, copied: Copied): void;
  /** A click anywhere: closes the menu when outside it; true when the click belonged to the menu. */
  click(event: Event, target: Element | null): boolean;
  /** New defaults (F-SPL-06): an open popover shows the field's values again. */
  refresh(): void;
  historyChanged(field: FieldControls): void;
  sourceInfo(field: FieldControls, event: SourceInfoEvent): void;
  /** Builds the field's graph area out of the page, for ``graph`` to show. */
  prepareGraph(field: FieldControls): void;
  /** Shows the field's graph area and draws ``field.track``. */
  graph(field: FieldControls): void;
  dropGraph(field: FieldControls): void;
  /** After new settings: a graph whose own buttons they change is built anew, and its attempts stay. */
  rebuild(field: FieldControls): void;
  graphState(field: FieldControls): GraphState | null;
  setCursor(field: FieldControls, ms: number): void;
  /** The cursor line moves with the audio (``ms``), and goes back to the placed cursor on ``null``. */
  progress(field: FieldControls, ms: number | null): void;
  /** A blob URL of the clip as WAV, which can always be seeked in; null when the page can't make one. */
  seekable(url: string): Promise<string | null>;
  /** Counts ``seconds`` down over the graph while playback waits to repeat (F-PLY-02); 0 takes it away. */
  countdown(field: FieldControls, seconds: number): void;
  setViewport(field: FieldControls, startMs: number, endMs: number): void;
  /** Back or Forward (F-CHO-03). */
  step(field: FieldControls, direction: "previous" | "next"): void;
  /** Shows the sounds of a field's new ``html`` in the input of ``container`` that has the caret. */
  showSounds(container: Element, html: string): void;
  /** The buttons with reasons of their own to be disabled: Back, Forward and the recording panel's. */
  syncButtons(field: FieldControls): void;
  /** Auto-advance: the selection goes back a marker; false when none is left. */
  advance(field: FieldControls): boolean;
  setCursorAtClientX(field: FieldControls, clientX: number): { cursorMs: number; cursorX: number } | null;
  /** A press in the recording panel (F-TB-21..24), what Python says of the recording, and silence for the take. */
  record(field: FieldControls, command: TakeCommand): void;
  recording(field: FieldControls, event: RecordingEvent | TakeEvent): void;
  stopTake(field: FieldControls): void;
  dropTake(field: FieldControls): void;
}

/** The field's recording (F-REC-01): its phase, and its place on the graph's timeline. */
export interface TakeState {
  phase: "counting" | "recording" | "stopping" | "analyzing" | "ready";
  attempt: number;
  attempts: number[]; // the finished ones (SPEC C24)
  startMs: number;
  endMs: number;
  pitchPaths: number;
  playback: PlayState;
  comparing: boolean;
  closeness: number | null; // of the melody, 0 to 100 (SPEC C35)
  src: string | null;
}

// What the test API reads of a drawn graph (editor-lazy.js's graph.ts fills it).
export interface GraphState {
  hidden: boolean;
  hasTrack: boolean;
  durationMs: number; // the timeline: the clip, or as long as a recording that goes on after it
  targetDurationMs: number; // the clip
  take: TakeState | null;
  sourceFilename: string | null;
  decoder: string | null;
  pitchPaths: number;
  pitchPoints: number;
  pitchLine: ReadonlyArray<readonly [ms: number, y: number]>; // the points of the pitch line, y down from the plot's top
  intensityPoints: number;
  cursorVisible: boolean;
  cursorMs: number; // the line: with the audio while it plays or is paused
  anchorMs: number; // where the user placed the cursor; the line returns there when playback ends
  cursorX: number;
  progressMs: number;
  flag: string;
  xAxisLabels: string[];
  yAxisLabels: string[];
  // F-GRA-06: the selection (the whole clip until the user changes it; null once cleared), the draft of a gesture in
  // progress, and whether each edge's handle is on the plot.
  selection: Range | null;
  markersMs: readonly number[];
  draft: Range | null;
  startHandleVisible: boolean;
  endHandleVisible: boolean;
  // F-GRA-04: the part of the clip in view.
  viewportStartMs: number;
  viewportEndMs: number;
  colors: { cursor: string; pitch: string; intensity: string };
  plot: { left: number; width: number; redrawnAt: number };
  // P5: the first frame after a new analysis was drawn, what the last draw, cursor move and zoom or pan cost, and how
  // often the graph was painted.
  frames: { paintedAt: number; drawMs: number; cursorMs: number; selectionMs: number; zoomMs: number; paints: number };
}

export type MenusFactory = (host: MenuHost) => Menus;

// Popover and split titles (the original's texts).
export const TITLES: Readonly<Record<QuickKind | ChoiceKind, string>> = {
  speed: t`Speed`,
  volume: t`Volume`,
  convert: t`Convert`,
  share: t`Share`,
  "reduce-size": t`Compress Audio`,
  denoise: t`Denoise`,
  "remove-pauses": t`Shorten Pauses`,
  "pitch-hum": t`Pitch Hum`,
};
/** Each detector's settings: threshold, shortest silence, shortest speech, and whether it hears a cleaned clip. */
export const PAUSE_KEYS = {
  silencedetect: [
    "pause_silencedetect_threshold_db",
    "pause_silencedetect_min_silence_seconds",
    "pause_silencedetect_min_speech_seconds",
    "pause_silencedetect_preprocess_denoise",
  ],
  silero_vad: ["pause_silero_threshold", "pause_silero_min_silence_seconds", "pause_silero_min_speech_seconds", "pause_silero_preprocess_denoise"],
} as const;
export const presetTitle = (name: string): string => t`Running ${name}...`;
export const QUICK_KEY: Readonly<Record<QuickKind, "speed_step" | "volume_step_db">> = { speed: "speed_step", volume: "volume_step_db" };
export const QUICK_OF: Readonly<Record<EditOp, QuickKind>> = { slower: "speed", faster: "speed", "volume-down": "volume", "volume-up": "volume" };

// What works while the audio engine is still being downloaded.
const WITHOUT_ENGINE = ["play", "undo", "redo", "share", "copy-file", "show-file", "settings", "file"];
export function needsEngine({ dataset }: HTMLElement): boolean {
  const command = dataset.saeCommand ?? dataset.saeMenu;
  return command !== undefined && !WITHOUT_ENGINE.includes(command);
}

export function isEdit(command: string | undefined): command is EditOp {
  return command !== undefined && Object.prototype.hasOwnProperty.call(QUICK_OF, command);
}

export function isChoice(kind: string | undefined): kind is ChoiceKind {
  return kind === "convert" || kind === "share" || kind === "reduce-size" || kind === "denoise" || kind === "remove-pauses" || kind === "pitch-hum";
}

export function formatLabel(format: ConvertFormat): string {
  return format === "source" ? t`Same as source` : format.toUpperCase();
}

export const DENOISE_NAMES: Readonly<Record<DenoiseAlgorithm, string>> = { standard: t`Standard`, rnnoise: t`Light, fast`, dpdfnet: t`Speech, strong`, voice_only: t`Voice without music` };

const LEVEL_LABELS: Readonly<Record<SizeReductionMode, string>> = { gentle: t`Gentle`, normal: t`Normal`, aggressive: t`Aggressive` };
export const levelLabel = (mode: SizeReductionMode): string => LEVEL_LABELS[mode];

// Chromium may pause a sound by itself this soon after our start: then it is started again, once.
export const JUST_STARTED_MS = 300;

export function mediaUrl(filename: string): string {
  return encodeURIComponent(filename).replace(/%2F/g, "/");
}

/** Our styles, as they are in Anki's editor; the reviewer's page hardens them against the card's own (review.ts). */
export function addStyle(text: string): void {
  const style = document.createElement("style");
  style.textContent = (window as { __snappyStyle?: (text: string) => string }).__snappyStyle?.(text) ?? text;
  document.head.appendChild(style);
}
