// Qt WebEngine can't be trusted to seek in an Ogg clip: on real recordings its demuxer fails with "PTS is not defined",
// at random, and an Opus seek can land 300 ms off. It decodes them from the start without trouble, so a clip that needs
// seeking (its graph is shown) plays from a WAV copy kept in memory.

const RATE = 48000;

/** A blob URL of ``url``'s audio as 16-bit WAV, or null when the page can't decode it. The caller revokes it. */
export async function seekableCopy(url: string): Promise<string | null> {
  if (typeof OfflineAudioContext === "undefined") return null;
  try {
    const response = await fetch(url);
    if (!response.ok) return null;
    // decodeAudioData runs off the main thread; the context itself renders nothing.
    const audio = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(await response.arrayBuffer());
    const channels = Array.from({ length: audio.numberOfChannels }, (_, index) => audio.getChannelData(index));
    return URL.createObjectURL(new Blob([wav(channels, audio.sampleRate)], { type: "audio/wav" }));
  } catch {
    return null;
  }
}

/** The samples (-1..1, one array per channel) as a 16-bit PCM WAV file. */
export function wav(channels: readonly Float32Array[], rate: number): ArrayBuffer {
  const count = channels.length;
  const frames = channels[0]?.length ?? 0;
  const bytes = frames * count * 2;
  const buffer = new ArrayBuffer(44 + bytes);
  const view = new DataView(buffer);
  const text = (at: number, value: string) => {
    for (let index = 0; index < value.length; index += 1) view.setUint8(at + index, value.charCodeAt(index));
  };
  text(0, "RIFF");
  view.setUint32(4, 36 + bytes, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, count, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * count * 2, true);
  view.setUint16(32, count * 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, bytes, true);
  const samples = new Int16Array(buffer, 44); // little-endian, as every platform Anki runs on
  channels.forEach((channel, offset) => {
    for (let frame = 0; frame < frames; frame += 1) {
      const value = Math.max(-1, Math.min(1, channel[frame]));
      samples[frame * count + offset] = Math.round(value * 32767);
    }
  });
  return buffer;
}
