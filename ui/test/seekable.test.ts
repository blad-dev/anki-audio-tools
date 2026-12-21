import { describe, expect, it } from "vitest";

import { wav } from "../src/editor/seekable";

describe("the WAV copy an Ogg clip seeks in", () => {
  it("is 16-bit PCM with the channels interleaved and loud samples held to the range", () => {
    const view = new DataView(wav([Float32Array.of(0, 1, -2), Float32Array.of(0.5, -0.5, 0)], 48000));
    const text = (at: number) => String.fromCharCode(...Array.from({ length: 4 }, (_, index) => view.getUint8(at + index)));
    expect([text(0), text(8), text(12), text(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(view.getUint32(4, true)).toBe(view.byteLength - 8);
    expect([view.getUint16(20, true), view.getUint16(22, true), view.getUint32(24, true)]).toEqual([1, 2, 48000]);
    expect([view.getUint32(28, true), view.getUint16(32, true), view.getUint16(34, true)]).toEqual([192000, 4, 16]);
    expect(view.getUint32(40, true)).toBe(12);
    const samples = Array.from({ length: 6 }, (_, index) => view.getInt16(44 + index * 2, true));
    expect(samples).toEqual([0, 16384, 32767, -16383, -32767, 0]);
  });
});
