import { afterEach, describe, expect, it, vi } from "vitest";

import { seekableCopy, wav } from "../src/editor/seekable";

describe("the WAV copy an Ogg clip seeks in", () => {
  it("is 16-bit PCM with the channels interleaved and loud samples held to the range", () => {
    const view = new DataView(wav([Float32Array.of(0, 1, -2), Float32Array.of(0.5, -0.5, 0)], 48000));
    const text = (at: number) => String.fromCharCode(...Array.from({ length: 4 }, (_, index) => view.getUint8(at + index)));
    expect([text(0), text(8), text(12), text(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(view.getUint32(4, true)).toBe(view.byteLength - 8);
    expect(view.getUint32(16, true)).toBe(16);
    expect([view.getUint16(20, true), view.getUint16(22, true), view.getUint32(24, true)]).toEqual([1, 2, 48000]);
    expect([view.getUint32(28, true), view.getUint16(32, true), view.getUint16(34, true)]).toEqual([192000, 4, 16]);
    expect(view.getUint32(40, true)).toBe(12);
    const samples = Array.from({ length: 6 }, (_, index) => view.getInt16(44 + index * 2, true));
    expect(samples).toEqual([0, 16384, 32767, -16383, -32767, 0]);
  });
  it("is a header alone without a channel", () => {
    expect(wav([], 48000).byteLength).toBe(44);
  });
});

describe("making the copy", () => {
  const made: Blob[] = [];

  function page(response: Partial<Response>): ReturnType<typeof vi.fn> {
    const fetched = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(8), ...response }));
    vi.stubGlobal("fetch", fetched);
    vi.stubGlobal(
      "OfflineAudioContext",
      class {
        async decodeAudioData() {
          const channels = [Float32Array.of(0, 1), Float32Array.of(0.5, -1)];
          return { numberOfChannels: 2, sampleRate: 44100, getChannelData: (index: number) => channels[index] };
        }
      },
    );
    vi.stubGlobal("URL", { createObjectURL: (blob: Blob) => `blob:${made.push(blob)}` });
    return fetched;
  }

  afterEach(() => {
    made.length = 0;
    vi.unstubAllGlobals();
  });

  it("holds every channel of the decoded clip", async () => {
    const fetched = page({});
    expect(await seekableCopy("a.ogg")).toBe("blob:1");
    expect(fetched).toHaveBeenCalledWith("a.ogg");
    expect(made[0].type).toBe("audio/wav");
    expect(made[0].size).toBe(44 + 2 * 2 * 2);
  });

  it("is none for a file that can't be read or decoded", async () => {
    page({ ok: false });
    expect(await seekableCopy("gone.ogg")).toBeNull();
    page({ arrayBuffer: () => Promise.reject(new Error("broken")) });
    expect(await seekableCopy("broken.ogg")).toBeNull();
    expect(made).toEqual([]);
  });

  it("isn't tried in a page that can't decode", async () => {
    const fetched = page({});
    vi.stubGlobal("OfflineAudioContext", undefined);
    expect(await seekableCopy("a.ogg")).toBeNull();
    expect(fetched).not.toHaveBeenCalled();
  });
});
