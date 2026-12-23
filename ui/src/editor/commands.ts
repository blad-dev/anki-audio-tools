// What the toolbar's commands with choices of their own ask of Python (Convert, Compress, Denoise, Pitch Hum, Shorten
// Pauses, Share, the region's cuts), and why a clip cannot be played. Part of editor-lazy.js: none of it is needed
// before the user presses something.
import type { ConvertFormat, ShareTarget } from "../shared/contracts";
import { t } from "../shared/t";
import { type ChoiceKind, DENOISE_NAMES, type FieldControls, type MenuHost, PAUSE_KEYS, type RegionOp, formatLabel, levelLabel, mediaUrl } from "./shared";

const SHARE_NAMES: Readonly<Record<ShareTarget, string>> = { catbox: "Catbox", litterbox: "Litterbox" };

export class Commands {
  /** An upload runs, which cannot be taken back. */
  sharing = false;

  constructor(private readonly host: MenuHost) {}

  run(field: FieldControls, kind: ChoiceKind | "loudness"): void {
    const { host } = this;
    if (host.busy) return;
    const { ord } = field;
    const at = { note: host.note, ord, file: field.file };
    if (kind === "convert") {
      this.convert(field, host.quickValue(ord, "output_format"));
    } else if (kind === "reduce-size") {
      const mode = host.quickValue(ord, "size_reduction_mode");
      this.start(field, t`Compressing audio with ${levelLabel(mode)} compression...`);
      host.send({
        cmd: "compress",
        ...at,
        mode,
        bitrate_kbps: host.quickValue(ord, "size_reduction_bitrate_kbps"),
        sample_rate_hz: host.quickValue(ord, "size_reduction_sample_rate_hz"),
        channels: host.quickValue(ord, "size_reduction_channels"),
      });
    } else if (kind === "loudness") {
      this.start(field, t`Measuring loudness...`);
      host.send({ cmd: "loudness", ...at });
    } else if (kind === "denoise") {
      const algorithm = host.quickValue(ord, "denoise_algorithm");
      this.start(field, algorithm === "voice_only" ? t`Separating the voice from the music...` : t`Denoising: ${DENOISE_NAMES[algorithm]}...`);
      host.send({ cmd: "denoise", ...at, algorithm, limit_db: host.quickValue(ord, "dpdfnet_attn_limit_db") });
    } else if (kind === "pitch-hum") {
      this.start(field, t`Rendering pitch hum...`);
      host.send({ cmd: "pitch-hum", ...at, mode: host.quickValue(ord, "pitch_hum_mode"), settings: host.graphSettings(ord) });
    } else if (kind === "remove-pauses") {
      const detector = host.quickValue(ord, "pause_detection_algorithm");
      const keys = PAUSE_KEYS[detector];
      this.start(field, t`Processing...`);
      host.send({
        cmd: "remove-pauses",
        ...at,
        aggressiveness: host.quickValue(ord, "pause_aggressiveness"),
        detector,
        threshold: host.quickValue(ord, keys[0]),
        min_silence_seconds: host.quickValue(ord, keys[1]),
        min_speech_seconds: host.quickValue(ord, keys[2]),
        preprocess_denoise: host.quickValue(ord, keys[3]),
      });
    } else {
      this.share(field);
    }
  }

  // Uploads the field's file, or its latest recording.
  share(field: FieldControls, take = ""): void {
    const target = this.host.quickValue(field.ord, "share_target");
    this.start(field, t`Sharing to ${SHARE_NAMES[target]}...`);
    this.sharing = true;
    this.host.send({ cmd: "share", note: this.host.note, ord: field.ord, file: field.file, target, ...(take && { take }) });
  }

  // ``source``: the file the page could not play, so Python converts nothing if the field moved on (F-PLY-05).
  convert(field: FieldControls, format: ConvertFormat, source?: string): void {
    if (this.host.busy) return;
    this.start(field, t`Converting to ${formatLabel(format)}...`);
    const command = { cmd: "convert", note: this.host.note, ord: field.ord, file: field.file, format } as const;
    this.host.send(source === undefined ? command : { ...command, source });
  }

  /** Adds the field's file, or its recording ``take``, to the field at ``to`` as well (SPEC C18, C33). */
  copyFile(field: FieldControls, to: number, take?: string): void {
    if (this.host.busy || field.filename === null) return;
    this.host.lock(field);
    this.host.send({ cmd: "copy-file", note: this.host.note, ord: field.ord, file: field.file, to, ...(take !== undefined && { take }) });
  }

  // Python cuts nothing if the field's file is no longer the one the selection was made on (F-OPS-21).
  // ``to``: the field a copy goes into, if not this one.
  cut(field: FieldControls, op: RegionOp, to?: number): void {
    const part = this.host.partial(field);
    if (this.host.busy || !part || field.filename === null) return;
    const beside = op === "copy-selection";
    const keep = op !== "delete-selection";
    this.start(field, beside ? t`Copying region...` : keep ? t`Deleting rest...` : t`Deleting region...`);
    this.host.send({
      cmd: "region",
      note: this.host.note,
      ord: field.ord,
      file: field.file,
      source: field.filename,
      start_ms: Math.round(part.startMs),
      end_ms: Math.round(part.endMs),
      keep,
      ...(beside && { beside }),
      ...(to !== undefined && { to }),
    });
  }

  // ``audio`` did not play. A missing file answers 404 from Anki's media server; anything else is the format or the
  // browser.
  async explain(field: FieldControls, audio: HTMLAudioElement): Promise<void> {
    const { host } = this;
    const src = audio.getAttribute("src") ?? "";
    const mediaError = audio.error?.code ?? 0;
    let missing = false;
    try {
      missing = (await fetch(mediaUrl(field.filename ?? ""), { method: "HEAD" })).status === 404;
    } catch {
      // unknown: treat it as the browser's
    }
    if (!host.shows(field) || audio.getAttribute("src") !== src) return;
    if (missing) {
      host.setStatus(field, "error", t`The referenced audio file was not found in Anki's media folder.`, { code: "AQE-MEDIA-002" });
    } else if (mediaError === 3 || mediaError === 4) {
      const text = field.afterEdit
        ? t`The edited audio format cannot be played in Snappy Audio Editor.`
        : t`This audio format cannot be played in Snappy Audio Editor.`;
      host.setStatus(field, "error", text, { code: "AQE-PLAYBACK-002" });
      if (field.filename !== null) this.offerMp3(field, field.filename);
    } else {
      host.setStatus(field, "error", t`Browser audio is unavailable.`);
    }
  }

  private offerMp3(field: FieldControls, filename: string): void {
    const action = document.createElement("button");
    action.type = "button";
    action.textContent = t`Convert to MP3`;
    action.dataset.saeRecover = filename;
    action.dataset.testid = `sae-convert-to-mp3-${field.ord}`;
    action.disabled = this.host.busy !== null;
    field.status.append(action);
  }

  private start(field: FieldControls, status: string): void {
    this.host.lock(field);
    this.host.setStatus(field, "processing", status);
  }
}
