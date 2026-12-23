// Where the editor's links go (SPEC D13). The help pages and demo videos are still the original's: this version has none
// of its own yet. Problems and ideas go to this version's own repository.
export const SITE = "https://ganqqwerty.github.io/anki-audio-tools/";
export const REPOSITORY = "https://github.com/blad-dev/snappy-audio-editor";

const video = (name: string): string => `${SITE}go/video-${name}/`;
export const VIDEOS = {
  play: video("play"),
  graph: video("graph"),
  share: video("share"),
  convert: video("convert"),
  denoise: video("denoise"),
  pauses: video("shorten-pauses"),
  hum: video("pitch-hum"),
  speed: video("speed"),
  volume: video("volume"),
  recordVoice: video("record-voice"),
  batch: video("batch-processing"),
} as const;

// The errors that have a help page there; the codes this version added have none.
const EXPLAINED =
  /^AQE-(AUDIO-001|BATCH-001|GRAPH-001|MEDIA-00[12]|PLAYBACK-002|RECORDING-001|RUNTIME-003|SETTINGS-001|UNDO-001)$/;

/** The help page of an error's code, or null when there is none. */
export function errorPage(code: string): string | null {
  return EXPLAINED.test(code) ? `${SITE}errors/${code}/` : null;
}
