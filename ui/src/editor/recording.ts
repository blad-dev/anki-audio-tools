// Recording the user's voice over a field's graph, part of editor-lazy.js: the countdown, the running recording, and the
// take's pitch line, playback and buttons (F-REC-01, F-REC-03, F-TB-21..24). Python holds the microphone.
import type { RecordingEvent, TakeEvent } from "../shared/contracts";
import { alignedStart } from "./align";
import { closeness } from "./closeness";
import type { Commands } from "./commands";
import type { FieldGraph } from "./graph";
import { pitchRuns } from "./graph-model";
import { TRASH } from "./help";
import { icon, svgIcon } from "./icons";
import { button, h } from "./popover";
import { JUST_STARTED_MS, type FieldControls, type MenuHost, type PlayState, type TakeCommand, type TakeState, mediaUrl } from "./shared";
import { t } from "../shared/t";

const TEXT = {
  cancel: [t`Cancel`, t`Cancel the countdown`],
  record: [t`Record`, t`Record your voice for this graph`],
  stop: [t`Stop`, t`Stop recording your voice`],
  play: [t`Play yours`, t`Play your latest recording`],
  pause: [t`Pause yours`, t`Pause your recording`],
  recording: t`Recording...`,
  silence: t`Recording... The microphone hears nothing yet.`,
  drag: t`Drag your line sideways if it does not start with the voice.`,
  canceled: t`Recording canceled.`,
  unheard: t`No voice was heard. Check the microphone.`,
  stopping: t`Stopping recording...`,
  analyzing: t`Analyzing...`,
  unavailable: t`Browser audio is unavailable.`,
  attempts: t`Your attempts`,
  compare: [t`Compare`, t`Play the speaker, then your attempt`],
  comparing: [t`Stop`, t`Stop comparing`],
  copy: t`Copy this attempt into a field`,
  first: t`Record your voice first`,
  remove: t`Remove this attempt: its file goes to the trash of Anki's media`,
  active: t`Stop the current recording before using this control.`,
} as const;
// Why a button is disabled (F-STA-02).
const REASONS: Readonly<Record<TakeCommand, string>> = {
  "record-voice": "",
  "play-recording": t`Record your voice before playing it`,
  "share-recording": t`Record your voice before sharing it`,
  "show-recording-file": t`Record your voice before showing it in a folder`,
};
export const isTake = (command: string | undefined): command is TakeCommand => command !== undefined && command in REASONS;
const SQUARE = svgIcon("square", '<rect width="18" height="18" x="3" y="3" rx="2" fill="currentColor"/>');
const DARK = ":is(html.night-mode,body.nightMode,[data-bs-theme=dark])";

export const RECORDING_STYLE =
  `.sae-controls{--sae-record:#dc2626;--sae-record-hover:#b91c1c}${DARK} .sae-controls{--sae-record:#ef4444;--sae-record-hover:#dc2626}` +
  '.sae-controls[data-sae-drawn] .sae-button[data-sae-command="record-voice"]:enabled{background:var(--sae-record)!important;border-color:var(--sae-record);color:#fff}' +
  '.sae-controls[data-sae-drawn] .sae-button[data-sae-command="record-voice"]:enabled:is(:hover,:focus-visible){background:var(--sae-record-hover)!important;border-color:var(--sae-record-hover)}' +
  ".sae-attempts{display:inline-flex;flex-wrap:wrap;align-items:center;gap:4px;font-weight:700;color:var(--sae-subtle,GrayText)}.sae-attempts>span{margin-right:4px}" +
  ".sae-controls .sae-attempts .sae-button{display:inline-flex;align-items:center;justify-content:center;min-width:27px;padding:0 6px;color:var(--fg,CanvasText)}.sae-attempts svg{width:14px;height:14px}.sae-attempts small{margin-left:4px;font-size:.82em;font-weight:400;opacity:.8}" +
  ".sae-controls .sae-attempts [aria-pressed=true]{border-color:var(--sae-voice);box-shadow:inset 0 0 0 1px var(--sae-voice)}" +
  '.sae-controls .sae-button[data-sae-command="play-recording"]:enabled{border-color:var(--sae-record);color:var(--sae-record)}';

interface Voice {
  phase: TakeState["phase"];
  attempt: number; // which one of the graph's it is, from 1
  startMs: number; // the cursor when Record was pressed, then where the take's voice belongs
  clipMs: number; // the clip's length then
  loudest: number; // what the microphone has heard so far, 0 to 1
  since: number; // when the recording started
  timer: number;
  frame: number;
  take: TakeEvent | null;
  audio: HTMLAudioElement | null;
  playback: PlayState;
  asked: number; // when its playback was last started
  untilMs: number; // of the take: only a part is played beside a selected part of the clip
  partEndMs: number; // where the part of the clip ends that was selected when it was recorded
  rated: { track: FieldControls["track"]; startMs: number; score: number | null } | null; // the last closeness, and of what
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
const COMPARE = "compare_after_recording";
const KEPT = 10; // attempts on one graph: more lines are no comparison, and the numbers must fit under it

function free(voice: Voice): void {
  clearTimeout(voice.timer);
  cancelAnimationFrame(voice.frame);
  voice.audio?.pause();
  voice.audio?.removeAttribute("src"); // frees the media player now
  voice.audio?.load();
}

export class Voices {
  private readonly voices = new Map<FieldControls, Voice>(); // the one being recorded, or chosen
  private readonly attempts = new Map<FieldControls, Voice[]>(); // all finished ones, with the chosen one (SPEC C24)
  private waiting: FieldControls | null = null; // Record was pressed there, and its graph is being drawn (SPEC C42)
  private comparing: FieldControls | null = null; // where the speaker and the attempt play in turn (SPEC C26)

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
      else if (command === "record-voice") this.callOff();
    } else if (command === "record-voice") {
      if (this.drawn(field)) this.begin(field);
      else this.drawFirst(field);
    } else if (voice?.phase === "ready") {
      if (command === "play-recording") this.playPause(field, voice);
      else if (command === "share-recording") this.commands.share(field, voice.take!.filename);
      else host.send({ cmd: "reveal", note: host.note, ord: field.ord, file: field.file, take: voice.take!.filename });
    }
  }

  // As a press on Graph does; the lock's end says that it is over, and sync() goes on from there.
  private drawFirst(field: FieldControls): void {
    this.waiting = field;
    this.host.analyze(field, true);
    if (this.host.busy !== field) this.waiting = null;
  }

  /** The user stops what runs: no recording begins after it either. */
  stopWaiting(): void {
    this.waiting = null;
  }

  private drawnFirst(field: FieldControls): void {
    this.waiting = null;
    window.setTimeout(() => {
      if (this.host.shows(field) && !this.host.busy && this.drawn(field)) this.begin(field);
    }, 0); // once the graph is there, too
  }

  // Everything locks until the take is on the graph or the recording failed: F-OPS-22, and other sounds would be recorded.
  private begin(field: FieldControls): void {
    const { host } = this;
    const attempt = (this.last(field)?.attempt ?? 0) + 1;
    this.choose(field, null);
    host.hold(field);
    host.showLock();
    const startMs = Math.min(field.track!.duration_ms, host.mark(field).cursorMs);
    const clipMs = field.track!.duration_ms;
    const voice: Voice = { phase: "counting", attempt, startMs, clipMs, loudest: 0, since: 0, timer: 0, frame: 0, take: null, audio: null, playback: "stopped", asked: 0, untilMs: Infinity, partEndMs: host.partial(field)?.endMs ?? Infinity, rated: null };
    this.voices.set(field, voice);
    const tick = (left: number): void => {
      const text = t`Recording starts in ${left}s`;
      this.graphOf(field)?.count(left, text);
      if (left > 0) {
        host.setStatus(field, "processing", text);
        voice.timer = window.setTimeout(() => tick(left - 1), 1000);
      } else {
        voice.timer = 0;
        this.sync(field);
        host.send({ cmd: "record", note: host.note, ord: field.ord, file: field.file, settings: host.graphSettings(field.ord) });
      }
    };
    tick(host.quickValue(field.ord, "voice_recording_countdown_seconds"));
    if (voice.timer) this.sync(field);
  }

  /** End a countdown (SPEC C44); false when none runs. */
  callOff(): boolean {
    const field = this.host.busy;
    if (!field || !this.voices.get(field)?.timer) return false;
    this.abandon(field);
    this.host.setStatus(field, "info", TEXT.canceled);
    return true;
  }

  /** How many attempts the field's graph shows. */
  count(field: FieldControls): number {
    return this.kept(field).length;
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
    if (!voice || voice.phase === "ready") {
      // A Stop from before it, whose word came late, has ended it here. It must not run on without one.
      if (event.type === "recording" && event.state === "recording" && event.level === undefined)
        host.send({ cmd: "record-stop", note: host.note, ord: field.ord, drop: true });
      return;
    }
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
    audio.addEventListener("pause", () => this.onPaused(field, voice, audio));
    const runs = pitchRuns(take);
    if (this.drawn(field)) voice.startMs = alignedStart(pitchRuns(field.track!), runs, voice.startMs);
    this.host.setStatus(field, "info", runs.length ? TEXT.drag : TEXT.unheard);
    this.host.unlock(field);
    const kept = [...this.kept(field), voice];
    if (kept.length > KEPT) free(kept.shift()!);
    this.attempts.set(field, kept);
    this.choose(field, voice);
    if (this.host.quickValue(field.ord, COMPARE)) this.compare(field); // SPEC C34
  }

  // SPEC C35: how close the attempt's melody is to the clip's, where it is placed now.
  private rate(field: FieldControls, voice: Voice): number | null {
    const { track } = field;
    if (!track || !voice.take) return null;
    if (voice.rated?.track !== track || voice.rated.startMs !== voice.startMs) {
      const score = closeness(pitchRuns(track), pitchRuns(voice.take), voice.startMs, voice.partEndMs);
      voice.rated = { track, startMs: voice.startMs, score };
    }
    return voice.rated.score;
  }

  private showRating(field: FieldControls, voice: Voice, node: HTMLElement | null): void {
    if (!node) return;
    const score = this.rate(field, voice);
    const title = score === null ? t`Attempt ${voice.attempt}` : t`Attempt ${voice.attempt}: its melody is ${score} % like the speaker's. Only the ups and downs count, not how high or how fast you speak.`;
    node.title = title;
    node.setAttribute("aria-label", title);
    node.replaceChildren(String(voice.attempt), ...(score === null ? [] : [h("small", {}, `${score} %`)]));
  }

  private kept(field: FieldControls): readonly Voice[] {
    return this.attempts.get(field) ?? [];
  }

  private last(field: FieldControls): Voice | null {
    const kept = this.kept(field);
    return kept[kept.length - 1] ?? null;
  }

  /** The panel and the strong line are about ``voice``, one of the field's attempts; null: about none, while a new one is made. */
  private choose(field: FieldControls, voice: Voice | null): void {
    this.stopTake(field);
    if (voice) this.voices.set(field, voice);
    else this.voices.delete(field);
    const line = (each: Voice) => {
      const take = each.take!;
      const moved = (startMs: number): void => {
        this.stopTake(field);
        each.startMs = startMs;
        this.showRating(field, each, field.root.querySelector(`[data-sae-attempt="${each.attempt}"]`));
      };
      return { startMs: each.startMs, endMs: each.startMs + take.duration_ms, runs: pitchRuns(take), lowHz: take.pitch_min_hz, highHz: take.pitch_max_hz, moved };
    };
    const kept = this.kept(field);
    this.graphOf(field)?.setVoice(voice && line(voice), kept.filter((each) => each !== voice).map(line));
    this.graphOf(field)?.choice(kept.length ? this.numbers(field, kept, voice) : null);
    this.sync(field);
  }

  // The attempts' numbers, under the graph.
  private numbers(field: FieldControls, kept: readonly Voice[], chosen: Voice | null): HTMLElement {
    const nodes = kept.map((each) => {
      const node = button({ class: "sae-button", "aria-pressed": String(each === chosen), "data-sae-attempt": String(each.attempt), "data-testid": `sae-attempt-${field.ord}-${each.attempt}` });
      this.showRating(field, each, node);
      node.addEventListener("click", () => {
        const playing = this.voices.get(field)?.playback === "playing";
        const waiting = this.comparing === field && !playing; // the speaker's turn: this one comes next
        this.choose(field, each);
        this.focus(field);
        if (playing) this.playPause(field, each);
        if (waiting) this.compares(field);
      });
      return node;
    });
    const compare = button({ class: "sae-button sae-compare", title: TEXT.compare[1], "data-sae-key": "compare-recording", "data-testid": `sae-compare-${field.ord}` }, TEXT.compare[0]);
    compare.disabled = chosen === null;
    compare.addEventListener("click", () => this.compare(field));
    const copy = button({ class: "sae-button", title: TEXT.copy, "aria-label": TEXT.copy, "aria-haspopup": "menu", "aria-expanded": "false", "data-sae-menu": "copy-recording", "data-sae-key": "copy-recording", "data-testid": `sae-attempt-copy-${field.ord}` });
    copy.innerHTML = icon("copy");
    copy.disabled = chosen === null;
    const remove = button({ class: "sae-button", title: TEXT.remove, "aria-label": TEXT.remove, "data-testid": `sae-attempt-remove-${field.ord}` });
    remove.innerHTML = TRASH;
    remove.addEventListener("click", () => this.remove(field));
    return h("span", { class: "sae-attempts", role: "group", "aria-label": TEXT.attempts }, h("span", {}, TEXT.attempts), ...nodes, compare, copy, remove);
  }

  /** The file of the field's chosen attempt. */
  file(field: FieldControls): string | undefined {
    return this.voices.get(field)?.take?.filename;
  }

  /** A shortcut for one of the buttons beside the attempts (SPEC C31), or why it does nothing. */
  key(field: FieldControls, command: "compare-recording" | "copy-recording" | "record-voice"): void {
    if (this.host.busy && !(command === "record-voice" && this.active(this.host.busy))) return;
    if (command === "record-voice") {
      const at = this.host.busy ?? field; // the second press ends the recording, wherever the caret is by now
      this.press(at, command);
      return;
    }
    const node = field.root.querySelector<HTMLButtonElement>(command === "compare-recording" ? ".sae-compare" : '[data-sae-menu="copy-recording"]');
    if (node?.disabled === false) node.click();
    else this.host.setStatus(field, "info", TEXT.first);
  }

  // The numbers are made anew: the keyboard stays on the chosen one.
  private focus(field: FieldControls): void {
    field.root.querySelector<HTMLElement>(".sae-attempts [aria-pressed=true]")?.focus();
  }

  private remove(field: FieldControls): void {
    const { host } = this;
    const voice = this.voices.get(field);
    const kept = this.kept(field);
    const index = voice ? kept.indexOf(voice) : -1;
    if (!voice || index < 0) return;
    const left = kept.filter((each) => each !== voice);
    this.attempts.set(field, left);
    this.choose(field, left[Math.min(index, left.length - 1)] ?? null);
    this.focus(field);
    free(voice);
    host.send({ cmd: "remove-take", note: host.note, ord: field.ord, take: voice.take!.filename });
  }

  // SPEC C26: the speaker's pass, then the chosen attempt; of both only the selected part.
  private compare(field: FieldControls): void {
    if (this.comparing === field) {
      this.host.quiet();
      return;
    }
    this.stopTake(field);
    this.host.playOnce(field, () => {
      const voice = this.voices.get(field);
      if (voice?.phase !== "ready") return;
      const part = this.host.partial(field);
      const length = voice.take!.duration_ms;
      const [from, to] = part ? [part.startMs - voice.startMs, part.endMs - voice.startMs] : [0, length];
      const heard = from < length && to > 0; // else the attempt has nothing there: all of it is played
      this.playPause(field, voice, heard ? Math.max(0, from) : 0, heard && to < length ? to : Infinity);
      this.compares(field);
    });
    if (field.state === "playing") this.compares(field);
  }

  private compares(field: FieldControls): void {
    this.comparing = field;
    this.sync(field);
  }

  private playPause(field: FieldControls, voice: Voice, fromMs = 0, untilMs = Infinity): void {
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
      if (audio.currentTime * 1000 !== fromMs) audio.currentTime = fromMs / 1000;
      voice.untilMs = untilMs;
    }
    voice.playback = "playing";
    voice.asked = performance.now();
    this.sync(field);
    void audio.play()?.catch((error: unknown) => {
      if ((error as Error | null)?.name === "AbortError" || voice.playback !== "playing") return; // our own pause
      this.stopTake(field);
      this.host.setStatus(field, "error", TEXT.unavailable);
    });
    const step = (): void => {
      if (audio.currentTime * 1000 >= voice.untilMs) {
        this.stopTake(field);
        return;
      }
      if (!audio.paused) this.graphOf(field)?.progress(voice.startMs + audio.currentTime * 1000);
      voice.frame = requestAnimationFrame(step);
    };
    voice.frame = requestAnimationFrame(step);
  }

  // The browser may pause by itself, as in the clip's playback (playback.ts).
  private onPaused(field: FieldControls, voice: Voice, audio: HTMLAudioElement): void {
    if (voice.playback !== "playing" || !audio.paused || audio.ended) return;
    if (performance.now() - voice.asked < JUST_STARTED_MS) {
      voice.asked = -JUST_STARTED_MS;
      void audio.play()?.catch(() => this.onPaused(field, voice, audio));
      return;
    }
    cancelAnimationFrame(voice.frame);
    voice.playback = "paused";
    this.sync(field);
  }

  /** The take falls silent, with the line back at the placed cursor. */
  stopTake(field: FieldControls): void {
    const voice = this.voices.get(field);
    const compared = this.comparing === field;
    if (compared) this.comparing = null;
    if (!voice || voice.playback === "stopped") {
      if (compared) this.sync(field);
      return;
    }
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
    for (const each of this.kept(field)) this.showRating(field, each, field.root.querySelector(`[data-sae-attempt="${each.attempt}"]`));
    this.sync(field); // also when this file arrived after the analysis
  }

  /** The graph was made anew with other buttons, and shows none of the attempts yet. The end of a recording shows them. */
  again(field: FieldControls): void {
    if (this.kept(field).length && !this.active(field)) this.choose(field, this.voices.get(field) ?? null);
  }

  /**
   * The field has another sound. A recording that Python was already asked for goes on, with its Stop: Python refuses it
   * if the sound it was meant for is gone, and the lock's end then ends it here.
   */
  forget(field: FieldControls): void {
    if (!this.active(field) || this.voices.get(field)!.timer) return this.drop(field);
    this.kept(field).forEach(free);
    this.attempts.delete(field);
  }

  /** The field has no take any more, nor a recording. */
  drop(field: FieldControls): void {
    this.kept(field).forEach(free);
    this.attempts.delete(field);
    this.abandon(field);
  }

  // What was being recorded is gone: the last attempt before it is meant again.
  private abandon(field: FieldControls): void {
    const voice = this.voices.get(field);
    if (!voice) return;
    this.voices.delete(field);
    free(voice);
    if (voice.timer) this.host.unlock(field); // still counting down: Python knows nothing of it
    this.graphOf(field)?.count(0);
    this.choose(field, this.last(field));
  }

  private drawn(field: FieldControls): boolean {
    return field.track !== null && field.track.filename === field.filename;
  }

  /** The panel's buttons as the field's state allows. A lock that ended without a take ended the recording: it failed. */
  sync(field: FieldControls): void {
    if (this.active(field) && this.host.busy !== field) return this.abandon(field); // it comes back here
    const voice = this.voices.get(field);
    const find = (command: TakeCommand) => field.root.querySelector<HTMLButtonElement>(`[data-sae-command="${command}"]`);
    if (this.waiting === field && !this.host.busy) this.drawnFirst(field);
    const busy = field.root.dataset.busy === "true";
    const locked = busy || !this.drawn(field);
    const recording = voice?.phase === "recording";
    const counting = busy && !!voice?.timer;
    const playing = voice?.playback === "playing";
    const silent = locked || voice?.phase !== "ready";
    show(find("record-voice"), recording ? TEXT.stop : counting ? TEXT.cancel : TEXT.record, recording || counting ? SQUARE : icon("circle"), (busy && !recording && !counting) || this.host.engine !== "");
    show(find("play-recording"), playing ? TEXT.pause : TEXT.play, icon(playing ? "pause" : "play"), silent);
    const compare = field.root.querySelector<HTMLButtonElement>(".sae-compare");
    const [name, title] = this.comparing === field ? TEXT.comparing : TEXT.compare;
    if (compare && compare.textContent !== name) [compare.textContent, compare.title] = [name, title];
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
    const { phase, attempt, startMs, take, audio, playback } = voice;
    return {
      attempt,
      attempts: this.kept(field).map((each) => each.attempt),
      phase,
      startMs,
      endMs: startMs + (take?.duration_ms ?? 0),
      pitchPaths: take ? pitchRuns(take).length : 0,
      playback,
      comparing: this.comparing === field,
      closeness: take && this.rate(field, voice),
      src: audio?.getAttribute("src") ?? null,
    };
  }
}
