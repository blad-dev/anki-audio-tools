// @vitest-environment node
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { evaluateAudibleContract, type AudibleExpectation } from "./audible-contract.js";
import {
  analyzeAudioCapture,
  decodeReferenceFromManifest,
  writeAudibleFailureArtifacts,
  type AcousticReference,
} from "./audio-oracle.js";
import { segmentSourcePositionTrace } from "../support/audio-segments.js";
import { decodeCoarseTimecode, timecodeConfig } from "../support/audio-timecode.js";
import type { SourcePositionTraceSample } from "./audio-oracle-types.js";

const AUDIO_ROOT = fileURLToPath(new URL("../../e2e/fixtures/audio", import.meta.url));
const MANIFEST = join(AUDIO_ROOT, "addressable-timecode.manifest.json");
const SOURCE = "addressable-timecode.wav";
const SAMPLE_RATE = 48_000;
let reference: AcousticReference;
const temporaryDirectories: string[] = [];

beforeAll(async () => {
  reference = await decodeReferenceFromManifest(MANIFEST, {
    fileName: SOURCE,
    source: SOURCE,
  });
});

afterAll(async () => {
  await Promise.all(
    temporaryDirectories.map((directory) => rm(directory, { force: true, recursive: true })),
  );
});

describe("acoustic playback oracle", () => {
  it("identifies a cropped source interval after capture delay and gain change", () => {
    const delayMs = 100;
    const capture = concatenate(silence(delayMs), scaledSlice(reference, 300, 900, 0.35));
    const analysis = analyzeAudioCapture({ capture: pcm(capture), references: [reference] });
    const verdict = evaluateAudibleContract(
      analysis,
      [{ kind: "segment", source: SOURCE, startMs: 300, endMs: 900 }],
      { maxLeadingSilenceMs: 130, sourcePositionToleranceMs: 30 },
    );

    expect(analysis.metrics.overlapFrameCount).toBeLessThanOrEqual(2);
    expect(verdict, verdict.diagnosis).toMatchObject({ pass: true });
    expect(analysis.metrics.firstAudibleMs).toBeGreaterThanOrEqual(80);
    expect(analysis.metrics.firstConfidentMs).toBeLessThanOrEqual(120);
    expect(medianSourceOffset(analysis.trace, delayMs)).toBeCloseTo(300, -1);
  });

  it("uses timecode and sample-level refinement for a non-millisecond phase offset", () => {
    const startSample = 2_000 * (SAMPLE_RATE / 1_000) + 64;
    const capture = Float32Array.from(reference.samples).slice(
      startSample,
      startSample + Math.round(SAMPLE_RATE * 0.8),
    );
    const analysis = analyzeAudioCapture({ capture: pcm(capture), references: [reference] });
    const first = analysis.trace.find((sample) => sample.classification === "content");
    const verdict = evaluateAudibleContract(
      analysis,
      [{ kind: "segment", source: SOURCE, startMs: 2_000, endMs: 2_800 }],
      { sourcePositionToleranceMs: 30 },
    );

    expect(first?.sourceTimeMs).toBeCloseTo(2_001.333, 1);
    expect(first?.confidence).toBeGreaterThan(0.8);
    expect(verdict, verdict.diagnosis).toMatchObject({ pass: true });
    expect(analysis.segments[0]).toMatchObject({
      kind: "content",
      source: SOURCE,
    });
  });

  it("distinguishes an expected silent dropout from unknown energetic audio", () => {
    const capture = concatenate(
      slice(reference, 1_000, 1_300),
      silence(100),
      slice(reference, 1_400, 1_700),
    );
    const contract: AudibleExpectation[] = [
      { kind: "segment", source: SOURCE, startMs: 1_000, endMs: 1_300 },
      { expectedMs: 100, kind: "silence", minMs: 80, maxMs: 120 },
      { kind: "segment", source: SOURCE, startMs: 1_400, endMs: 1_700 },
    ];
    const analysis = analyzeAudioCapture({ capture: pcm(capture), references: [reference] });
    const verdict = evaluateAudibleContract(analysis, contract, {
      sourcePositionToleranceMs: 30,
    });

    expect(verdict, verdict.diagnosis).toMatchObject({ pass: true });
    expect(analysis.metrics.dropoutCount).toBe(1);
    expect(analysis.segments.some((segment) => segment.kind === "silence")).toBe(true);

    const foreign = analyzeAudioCapture({
      capture: pcm(deterministicNoise(500, 0x1badf00d)),
      references: [reference],
    });
    expect(foreign.segments.some((segment) => segment.kind === "unknown")).toBe(true);
    expect(foreign.segments.some((segment) => segment.kind === "silence")).toBe(false);
    expect(
      evaluateAudibleContract(foreign, [
        { kind: "segment", source: SOURCE, startMs: 0, endMs: 500 },
      ]).failures,
    ).toEqual(expect.arrayContaining([expect.objectContaining({ code: "unknown_audio" })]));
  });

  it("uses the coarse code only to localize and rejects carrier-free coded tones", () => {
    const startMs = 2_000;
    const carrierFree = coarseToneOnly(startMs, 500);
    const config = timecodeConfig(reference);
    if (!config) throw new Error("addressable fixture metadata is missing");
    const coarse = decodeCoarseTimecode(
      carrierFree.subarray(0, Math.round(SAMPLE_RATE * 0.04)),
      SAMPLE_RATE,
      config,
      0,
    );
    const analysis = analyzeAudioCapture({ capture: pcm(carrierFree), references: [reference] });
    const verdict = evaluateAudibleContract(analysis, [
      { kind: "segment", source: SOURCE, startMs, endMs: startMs + 500 },
    ]);

    expect(coarse?.confidence).toBeGreaterThan(0.9);
    expect(analysis.trace.some((sample) => sample.classification === "content")).toBe(false);
    expect(analysis.trace.every((sample) => sample.sourceTimeMs === null)).toBe(true);
    expect(analysis.segments.some((segment) => segment.kind === "unknown")).toBe(true);
    expect(verdict.pass).toBe(false);
    expect(verdict.failures).toEqual(
      expect.arrayContaining([expect.objectContaining({ code: "unknown_audio" })]),
    );
  });

  it("reports a duplicated source range and preserves each ordered pass", () => {
    const capture = concatenate(slice(reference, 2_000, 2_400), slice(reference, 2_200, 2_600));
    const analysis = analyzeAudioCapture({ capture: pcm(capture), references: [reference] });
    const verdict = evaluateAudibleContract(
      analysis,
      [
        { kind: "segment", source: SOURCE, startMs: 2_000, endMs: 2_400 },
        { kind: "segment", source: SOURCE, startMs: 2_200, endMs: 2_600 },
      ],
      { sourcePositionToleranceMs: 30 },
    );

    expect(analysis.metrics.duplicateEventCount).toBeGreaterThanOrEqual(1);
    expect(analysis.metrics.sourceReversalCount).toBeGreaterThanOrEqual(1);
    expect(verdict, verdict.diagnosis).toMatchObject({ pass: true });
  });

  it("detects simultaneous source positions and clipped samples", () => {
    const first = slice(reference, 3_000, 3_600);
    const second = slice(reference, 5_000, 5_600);
    const mixed = new Float32Array(first.length);
    for (let index = 0; index < mixed.length; index += 1) {
      mixed[index] = (first[index] ?? 0) * 0.65 + (second[index] ?? 0) * 0.65;
    }
    const overlap = analyzeAudioCapture({ capture: pcm(mixed), references: [reference] });
    expect(overlap.metrics.overlapFrameCount).toBeGreaterThan(0);
    expect(overlap.trace.some((sample) => sample.secondaryConfidence > 0.7)).toBe(true);

    const clipped = scaledSlice(reference, 4_000, 4_300, 5, true);
    const clippingAnalysis = analyzeAudioCapture({
      capture: pcm(clipped),
      references: [reference],
    });
    expect(clippingAnalysis.metrics.clippedSampleCount).toBeGreaterThan(0);
    const verdict = evaluateAudibleContract(clippingAnalysis, [
      { kind: "segment", source: SOURCE, startMs: 4_000, endMs: 4_300 },
    ]);
    expect(verdict.failures.some((failure) => failure.code === "clipping")).toBe(true);
  });

  for (const fileName of [
    "addressable-timecode.mp3",
    "addressable-timecode.ogg",
    "addressable-timecode.m4a",
  ]) {
    // Needs the test FFmpeg, which the audible e2e scenarios name; the plain unit tests run without one.
    it.skipIf(!process.env.SAE_E2E_FFMPEG)(`tracks a crop decoded from ${fileName}`, async () => {
      const compressed = await decodeReferenceFromManifest(MANIFEST, { fileName });
      const analysis = analyzeAudioCapture({
        capture: pcm(slice(compressed, 6_000, 6_500)),
        options: { minConfidence: 0.25 },
        references: [reference],
      });
      const confident = analysis.trace.filter((sample) => sample.classification === "content");
      expect(confident.length).toBeGreaterThan(35);
      expect(median(confident.map((sample) => sample.sourceTimeMs ?? 0))).toBeCloseTo(6_250, -1);
    });
  }

  it("writes listenable, structured, and visual failure evidence", async () => {
    const capture = pcm(slice(reference, 0, 250));
    const analysis = analyzeAudioCapture({ capture, references: [reference] });
    const contract: AudibleExpectation[] = [
      { kind: "segment", source: SOURCE, startMs: 400, endMs: 650 },
    ];
    const verdict = evaluateAudibleContract(analysis, contract);
    const directory = await mkdtemp(join(tmpdir(), "audible-oracle-"));
    temporaryDirectories.push(directory);
    const artifacts = await writeAudibleFailureArtifacts({
      analysis,
      capture,
      contract,
      directory,
      metadata: { captureTier: "unit" },
      references: [reference],
      verdict,
    });

    expect(verdict.pass).toBe(false);
    expect((await readFile(artifacts.files.capturedOutput)).toString("ascii", 0, 4)).toBe("RIFF");
    expect((await readFile(artifacts.files.timeline)).subarray(1, 4).toString("ascii")).toBe("PNG");
    expect((await readFile(artifacts.files.spectrogram)).subarray(1, 4).toString("ascii")).toBe(
      "PNG",
    );
    expect(JSON.parse(await readFile(artifacts.files.metrics, "utf8"))).toMatchObject({
      metadata: { captureTier: "unit" },
      verdict: { pass: false },
    });
    expect(await readFile(artifacts.files.diagnosis, "utf8")).toContain("Requested");
  });
});

function pcm(samples: Float32Array): { sampleRate: number; samples: Float32Array } {
  return { sampleRate: SAMPLE_RATE, samples };
}

function silence(durationMs: number): Float32Array {
  return new Float32Array(Math.round((durationMs * SAMPLE_RATE) / 1_000));
}

function slice(audio: AcousticReference, startMs: number, endMs: number): Float32Array {
  const start = Math.round((startMs * audio.sampleRate) / 1_000);
  const end = Math.round((endMs * audio.sampleRate) / 1_000);
  return Float32Array.from(audio.samples).slice(start, end);
}

function scaledSlice(
  audio: AcousticReference,
  startMs: number,
  endMs: number,
  gain: number,
  clamp = false,
): Float32Array {
  return slice(audio, startMs, endMs).map((sample) => {
    const value = sample * gain;
    return clamp ? Math.max(-1, Math.min(1, value)) : value;
  });
}

function deterministicNoise(durationMs: number, seed: number): Float32Array {
  const samples = silence(durationMs);
  let state = seed >>> 0;
  for (let index = 0; index < samples.length; index += 1) {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    samples[index] = ((state >>> 0) / 0xffffffff - 0.5) * 0.7;
  }
  return samples;
}

function coarseToneOnly(sourceStartMs: number, durationMs: number): Float32Array {
  const frameDurationMs = 50;
  const banks = [
    [600, 700, 800, 900, 1000, 1100, 1200, 1300],
    [1700, 1800, 1900, 2000, 2100, 2200, 2300, 2400],
    [2900, 3000, 3100, 3200, 3300, 3400, 3500, 3600],
    [4100, 4200, 4300, 4400, 4500, 4600, 4700, 4800],
  ] as const;
  const places = [512, 64, 8, 1] as const;
  const samples = silence(durationMs);
  for (let index = 0; index < samples.length; index += 1) {
    const sourceTimeMs = sourceStartMs + (index / SAMPLE_RATE) * 1_000;
    const frame = Math.floor(sourceTimeMs / frameDurationMs);
    let value = 0;
    for (let bankIndex = 0; bankIndex < banks.length; bankIndex += 1) {
      const digit = Math.floor(frame / (places[bankIndex] ?? 1)) % 8;
      const frequency = banks[bankIndex]?.[digit] ?? 0;
      value += Math.sin((2 * Math.PI * frequency * sourceTimeMs) / 1_000) * 0.12;
    }
    samples[index] = value;
  }
  return samples;
}

// One window every 10 ms: null is silence, "?" an unknown sound, a number the place heard in the source.
function heard(...windows: ReadonlyArray<number | "?" | null>): SourcePositionTraceSample[] {
  return windows.map((place, index) => ({
    captureTimeMs: index * 10,
    classification: place === null ? "silence" : place === "?" ? "unknown" : "content",
    clipped: false,
    confidence: 0.3,
    overlap: false,
    rms: 0.1,
    secondaryConfidence: 0,
    secondarySource: null,
    secondarySourceTimeMs: null,
    source: typeof place === "number" ? SOURCE : null,
    sourceTimeMs: typeof place === "number" ? place : null,
  }));
}

function kinds(trace: SourcePositionTraceSample[], transitionMaxMs: number): string[] {
  const options = { traceIntervalMs: 10, transitionMaxMs } as Parameters<typeof segmentSourcePositionTrace>[2];
  return segmentSourcePositionTrace(trace, trace.length * 10, options).map((segment) => segment.kind);
}

describe("two sounds at once", () => {
  // Now and then a window of one sound alone resembles another place: at a cut, and where the clip resembles itself.
  function flagged(...frames: number[]): boolean {
    const trace = heard(...Array.from({ length: 40 }, (_, index) => 6_000 + index * 10)).map((sample, index) => ({
      ...sample,
      overlap: frames.includes(index),
    }));
    const options = { traceIntervalMs: 10, transitionMaxMs: 20 } as Parameters<typeof segmentSourcePositionTrace>[2];
    return segmentSourcePositionTrace(trace, trace.length * 10, options).some((segment) => segment.overlap);
  }

  it("are heard in windows that follow one another, not in a few here and there", () => {
    expect(flagged(0, 1, 24, 25)).toBe(false);
    expect(flagged(3, 5, 7, 9)).toBe(false);
    expect(flagged(20, 21, 22)).toBe(true);
    expect(flagged(37, 38, 39)).toBe(true);
  });
});

describe("the first windows of a sound after silence", () => {
  // The windows that are part silence: the oracle guessed a wrong place, then none, then heard the start.
  const start = [200, null, null, 430, "?", 160, 170, 180, 190, 200, 210] as const;

  it("are one transition, in however many pieces, while they last no longer than a transition may", () => {
    expect(kinds(heard(...start), 40)).toEqual(["content", "silence", "transition", "transition", "content"]);
    expect(kinds(heard(null, 430, "?", 900, 160, 170, 180, 190, 200, 210), 40).slice(1, 4)).toEqual(Array(3).fill("transition"));
  });

  it("are a transition too when the capture begins within them", () => {
    const begun = (confidence: number) => {
      const trace = heard(430, 440, 160, 170, 180, 190, 200, 210);
      trace.slice(0, 2).forEach((sample) => (sample.confidence = confidence));
      return kinds(trace, 40);
    };
    expect(begun(0.31)).toEqual(["transition", "content"]);
    expect(begun(0.95)).toEqual(["content", "content"]); // heard clearly: a jump
  });

  it("stay content when they last longer", () => {
    expect(kinds(heard(...start), 10)).toEqual(["content", "silence", "content", "transition", "content"]);
  });

  it("stay content when no longer sound follows", () => {
    expect(kinds(heard(null, 430, "?", null), 40)).toEqual(["silence", "content", "transition", "silence"]);
  });
});

describe("the last windows of a sound before silence", () => {
  // They are part silence as well: heard, then a wrong place, then the right one again, but not surely (an Intel Mac).
  const sound = Array.from({ length: 10 }, (_, index) => 160 + index * 10);
  const end = [...sound, 4_770, 270, 280, null, null, null] as const;

  it("are a transition while they last no longer than one may", () => {
    expect(kinds(heard(...end), 40)).toEqual(["content", "transition", "transition", "silence"]);
  });

  it("stay content when they last longer", () => {
    expect(kinds(heard(...sound, 4_770, 270, 280, 290, 300, null), 40)).toContain("content");
    expect(kinds(heard(...sound, 4_770, 270, 280, 290, 300, null), 40).slice(1)).toContain("content");
  });

  it("stay content when they were surely heard", () => {
    const trace = heard(...end).map((sample) => ({ ...sample, confidence: 0.95 }));
    expect(kinds(trace, 40)).toEqual(["content", "transition", "content", "silence"]);
  });

  it("stay content when no longer sound came before", () => {
    expect(kinds(heard(null, 270, 280, null), 10)).toEqual(["silence", "content", "silence"]);
  });
});

describe("a silence that may be missing (minMs 0)", () => {
  const verdict = (gapMs: number, minMs = 0) => {
    const played = concatenate(slice(reference, 2_000, 2_500), silence(gapMs), slice(reference, 6_000, 6_500));
    const contract: AudibleExpectation[] = [
      { kind: "segment", source: SOURCE, startMs: 2_000, endMs: 2_500 },
      { kind: "silence", minMs, maxMs: 60 },
      { kind: "segment", source: SOURCE, startMs: 6_000, endMs: 6_500 },
    ];
    const analysis = analyzeAudioCapture({ capture: pcm(played), references: [reference] });
    return evaluateAudibleContract(analysis, contract, { maxTransitionMs: 60, sourcePositionToleranceMs: 80 });
  };

  it("passes without it, and up to its longest", () => {
    expect(verdict(0).failures).toEqual([]);
    expect(verdict(40).failures).toEqual([]);
  });

  it("fails when it lasts longer, or when some silence must be heard", () => {
    expect(verdict(120).failures.map((failure) => failure.code)).toEqual(["duration"]);
    expect(verdict(0, 10).failures.map((failure) => failure.code)).toContain("missing_silence");
  });
});

function concatenate(...chunks: Float32Array[]): Float32Array {
  const result = new Float32Array(chunks.reduce((length, chunk) => length + chunk.length, 0));
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.length;
  }
  return result;
}

function medianSourceOffset(
  trace: ReturnType<typeof analyzeAudioCapture>["trace"],
  delayMs: number,
): number {
  return median(
    trace
      .filter((sample) => sample.sourceTimeMs !== null)
      .map((sample) => sample.sourceTimeMs! - Math.max(0, sample.captureTimeMs - delayMs)),
  );
}

function median(values: readonly number[]): number {
  const sorted = [...values].sort((left, right) => left - right);
  return sorted[Math.floor(sorted.length / 2)] ?? Number.NaN;
}
