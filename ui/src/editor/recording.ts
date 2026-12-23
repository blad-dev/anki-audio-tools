// Recording the user's voice over a field's graph, part of editor-lazy.js: the countdown, the running recording, and the
// take's pitch line, playback and buttons (F-REC-01, F-REC-03, F-TB-21..24). Python holds the microphone.
import type { RecordingEvent, TakeEvent } from "../shared/contracts";
import { alignedStart } from "./align";
import type { Commands } from "./commands";
import { type FieldGraph, pitchRuns } from "./graph";
import { icon, svgIcon } from "./icons";
import { type FieldControls, type MenuHost, type PlayState, type TakeCommand, type TakeState, mediaUrl } from "./shared";
import { t } from "../shared/t";

const TEXT = {
  record: [t`Record`, t`Record your voice for this graph`],
  stop: [t`Stop`, t`Stop recording your voice`],
  play: [t`Play yours`, t`Play your latest recording`],
  pause: [t`Pause yours`, t`Pause your recording`],
  recording: t`Recording...`,
  silence: t`Recording... The microphone hears nothing yet.`,
  drag: t`Drag your line sideways if it does not start with the voice.`,
  stopping: t`Stopping recording...`,
  analyzing: t`Analyzing...`,
  unavailable: t`Browser audio is unavailable.`,
  active: t`Stop the current recording before using this control.`,
} as const;
// Why a button is disabled (F-STA-02).
const REASONS: Readonly<Record<TakeCommand, string>> = {
  "record-voice": t`Draw the graph before recording your voice`,
  "play-recording": t`Record your voice before playing it`,
  "share-recording": t`Record your voice before sharing it`,
  "show-recording-file": t`Record your voice before showing it in a folder`,
};
export const isTake = (command: string | undefined): command is TakeCommand => command !== undefined && command in REASONS;
const SQUARE = svgIcon("square", '<rect width="18" height="18" x="3" y="3" rx="2" fill="currentColor"/>');
const DARK = ":is(html.night-mode,body.nightMode,[data-bs-theme=dark])";

export const RECORDING_STYLE =
  `.sae-controls{--sae-record:#dc2626;--sae-record-hover:#b91c1c}${DARK} .sae-controls{--sae-record:#ef4444;--sae-record-hover:#dc2626}` +
  '.sae-controls .sae-button[data-sae-command="record-voice"]:enabled{background:var(--sae-record)!important;border-color:var(--sae-record);color:#fff}' +
  '.sae-controls .sae-button[data-sae-command="record-voice"]:enabled:is(:hover,:focus-visible){background:var(--sae-record-hover)!important;border-color:var(--sae-record-hover)}' +
  '.sae-controls .sae-button[data-sae-command="play-recording"]:enabled{border-color:var(--sae-record);color:var(--sae-record)}';

interface Voice {
  phase: TakeState["phase"];
  startMs: number;
  clipMs: number; // the clip's length then // the cursor when Record was pressed
  loudest: number; // what the microphone has heard so far, 0 to 1
  since: number; // when the recording started
  timer: number;
  frame: number;
  take: TakeEvent | null;
  audio: HTMLAudioElement | null;
  playback: PlayState;
}

function show(button: HTMLButtonElement | null, [label, title]: readonly [string, string], picture: string, disabled: boolean): void {
  if (!button) return;
  if (button.title !== title) {
    button.title = title;
    if (button.hasAttribute("aria-label")) {
      button.setAttribute("aria-label", label);
      button.innerHTML = picture;
    } else button.textContent = label;
  }
  if (button.disabled !== disabled) button.disabled = disabled;
}

const SAME_LENGTH_MS = 120;
// A level of 0 is -60 dB or less, 1 as loud as it gets; a quiet room is below the first one.
const HEARD = 0.25;
const SILENT_MS = 2000;

export class Voices {
  private readonly voices = new Map<FieldControls, Voice>();

  constructor(
    private readonly host: MenuHost,
    private readonly commands: Commands,
    private readonly graphOf: (field: FieldControls) => FieldGraph | undefined,
  ) {}

  /** A press on one of the panel's buttons. */
  press(field: FieldControls, command: TakeCommand): void {
    const { host } = this;
    const voice = this.voices.get(field);
    if (host.busy) {
      if (command === "record-voice" && voice?.phase === "recording") this.stop(field, voice);
    } else if (command === "record-voice") {
      if (this.drawn(field)) this.begin(field);
    } else if (voice?.phase === "ready") {
      if (command === "play-recording") this.playPause(field, voice);
      else if (command === "share-recording") this.commands.share(field, true);
      else host.send({ cmd: "reveal", note: host.note, ord: field.ord, file: field.file, take: true });
    }
  }

  // Everything locks until the take is on the graph or the recording failed: F-OPS-22, and other sounds would be recorded.
  private begin(field: FieldControls): void {
    const { host } = this;
    this.drop(field);
    host.hold(field);
    host.showLock();
    const startMs = Math.min(field.track!.duration_ms, host.mark(field).cursorMs);
    const clipMs = field.track!.duration_ms;
    const voice: Voice = { phase: "counting", startMs, clipMs, loudest: 0, since: 0, timer: 0, frame: 0, take: null, audio: null, playback: "stopped" };
    this.voices.set(field, voice);
    const tick = (left: number): void => {
      const text = t`Recording starts in ${left}s`;
      this.graphOf(field)?.count(left, text);
      if (left > 0) {
        host.setStatus(field, "processing", text);
        voice.timer = window.setTimeout(() => tick(left - 1), 1000);
      } else {
        voice.timer = 0;
        host.send({ cmd: "record", note: host.note, ord: field.ord, file: field.file, settings: host.graphSettings(field.ord) });
      }
    };
    tick(host.quickValue(field.ord, "voice_recording_countdown_seconds"));
  }

  private stop(field: FieldControls, voice: Voice): void {
    const { host } = this;
    voice.phase = "stopping";
    cancelAnimationFrame(voice.frame);
    host.setStatus(field, "processing", TEXT.stopping);
    this.sync(field);
    host.send({ cmd: "record-stop", note: host.note, ord: field.ord });
  }

  /** What Python says of the field's recording. */
  receive(field: FieldControls, event: RecordingEvent | TakeEvent): void {
    const { host } = this;
    const voice = this.voices.get(field);
    if (!voice || voice.phase === "ready") return;
    if (event.type === "take") {
      this.finish(field, voice, event);
    } else if (event.level !== undefined) {
      this.hear(field, voice, event.level);
    } else if (event.state === "recording") {
      voice.phase = "recording";
      voice.since = performance.now();
      host.setStatus(field, "processing", TEXT.recording);
      this.sync(field);
      const step = (): void => {
        this.graphOf(field)?.recordTo(voice.startMs, voice.startMs + performance.now() - voice.since);
        voice.frame = requestAnimationFrame(step);
      };
      voice.frame = requestAnimationFrame(step);
    } else {
      voice.phase = "analyzing";
      host.setStatus(field, "processing", TEXT.analyzing);
    }
  }

  // SPEC C23: the volume under the running line, and a word when there is none.
  private hear(field: FieldControls, voice: Voice, level: number): void {
    if (voice.phase !== "recording") return;
    const ms = performance.now() - voice.since;
    voice.loudest = Math.max(voice.loudest, level);
    this.graphOf(field)?.heard(voice.startMs + ms, level);
    const text = voice.loudest < HEARD && ms > SILENT_MS ? TEXT.silence : TEXT.recording;
    if (field.status.textContent !== text) this.host.setStatus(field, "processing", text);
  }

  private finish(field: FieldControls, voice: Voice, take: TakeEvent): void {
    cancelAnimationFrame(voice.frame);
    voice.phase = "ready";
    voice.take = take;
    const audio = (voice.audio = new Audio());
    audio.preload = "auto";
    audio.src = mediaUrl(take.filename);
    audio.addEventListener("ended", () => this.stopTake(field));
    const runs = pitchRuns(take);
    if (this.drawn(field)) voice.startMs = alignedStart(pitchRuns(field.track!), runs, voice.startMs);
    this.host.setStatus(field, "info", runs.length ? TEXT.drag : "");
    this.host.unlock(field);
    this.graphOf(field)?.setVoice({
      startMs: voice.startMs,
      endMs: voice.startMs + take.duration_ms,
      runs,
      moved: (startMs) => {
        this.stopTake(field);
        voice.startMs = startMs;
      },
      lowHz: take.pitch_min_hz,
      highHz: take.pitch_max_hz,
    });
  }

  private playPause(field: FieldControls, voice: Voice): void {
    const audio = voice.audio!;
    if (voice.playback === "playing") {
      audio.pause();
      cancelAnimationFrame(voice.frame);
      voice.playback = "paused";
      this.sync(field);
      return;
    }
    if (voice.playback === "stopped") {
      this.host.quiet();
      if (audio.currentTime > 0) audio.currentTime = 0;
    }
    voice.playback = "playing";
    this.sync(field);
    void audio.play()?.catch((error: unknown) => {
      if ((error as Error | null)?.name === "AbortError" || voice.playback !== "playing") return; // our own pause
      this.stopTake(field);
      this.host.setStatus(field, "error", TEXT.unavailable);
    });
    const step = (): void => {
      if (!audio.paused) this.graphOf(field)?.progress(voice.startMs + audio.currentTime * 1000);
      voice.frame = requestAnimationFrame(step);
    };
    voice.frame = requestAnimationFrame(step);
  }

  /** The take falls silent, with the line back at the placed cursor. */
  stopTake(field: FieldControls): void {
    const voice = this.voices.get(field);
    if (!voice || voice.playback === "stopped") return;
    voice.audio?.pause();
    cancelAnimationFrame(voice.frame);
    voice.playback = "stopped";
    this.graphOf(field)?.progress(null);
    this.sync(field);
  }

  /** Whether the field is counting down, recording or waiting for its take. */
  active(field: FieldControls | null): boolean {
    const voice = field && this.voices.get(field);
    return !!voice && voice.phase !== "ready";
  }

  /**
   * A new analysis is drawn, or awaited: it takes the last recording away, but for an edit that left the clip about as
   * long (Denoise, Convert), as in the original. One asked for before Record may come back during it.
   */
  redrawn(field: FieldControls): void {
    const voice = this.voices.get(field);
    if (voice?.phase === "ready" && Math.abs((field.track?.duration_ms ?? Infinity) - voice.clipMs) > SAME_LENGTH_MS) this.drop(field);
    this.sync(field); // also when this file arrived after the analysis
  }

  /** The field has no take any more, nor a recording. */
  drop(field: FieldControls): void {
    const voice = this.voices.get(field);
    if (!voice) return;
    this.voices.delete(field);
    clearTimeout(voice.timer);
    cancelAnimationFrame(voice.frame);
    if (voice.timer) this.host.unlock(field); // still counting down: Python knows nothing of it
    if (voice.audio) {
      voice.audio.pause();
      voice.audio.removeAttribute("src"); // frees the media player now
      voice.audio.load();
    }
    this.graphOf(field)?.count(0);
    this.graphOf(field)?.setVoice(null);
  }

  private drawn(field: FieldControls): boolean {
    return field.track !== null && field.track.filename === field.filename;
  }

  /** The panel's buttons as the field's state allows. A lock that ended without a take ended the recording: it failed. */
  sync(field: FieldControls): void {
    if (this.active(field) && this.host.busy !== field) this.drop(field);
    const voice = this.voices.get(field);
    const find = (command: TakeCommand) => field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${command}"]`);
    const locked = field.root.dataset.busy === "true" || !this.drawn(field);
    const recording = voice?.phase === "recording";
    const playing = voice?.playback === "playing";
    const silent = locked || voice?.phase !== "ready";
    show(find("record-voice"), recording ? TEXT.stop : TEXT.record, recording ? SQUARE : icon("circle"), locked && !recording);
    show(find("play-recording"), playing ? TEXT.pause : TEXT.play, icon(playing ? "pause" : "play"), silent);
    for (const command of ["share-recording", "show-recording-file"] as const) {
      const button = find(command);
      if (button && button.disabled !== silent) button.disabled = silent;
    }
  }

  /** Why a disabled control waits: for the recording to stop, or for a graph or take. */
  reason(command: string | undefined): string {
    if (this.active(this.host.busy)) return TEXT.active;
    return isTake(command) && !this.host.busy ? REASONS[command] : "";
  }

  state(field: FieldControls): TakeState | null {
    const voice = this.voices.get(field);
    if (!voice) return null;
    const { phase, startMs, take, audio, playback } = voice;
    return {
      phase,
      startMs,
      endMs: startMs + (take?.duration_ms ?? 0),
      pitchPaths: take ? pitchRuns(take).length : 0,
      playback,
      src: audio?.getAttribute("src") ?? null,
    };
  }
}
