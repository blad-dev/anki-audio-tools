# What each neural tool of the original does around its model

SPEC §5.1, R4, R5. Collected 2026-12-22 by reading sources; nothing was built or run yet. Lines marked **(inferred)**
or listed under "To verify" need a check against a golden before code relies on them. D8 applies: the tools' edge
behaviour is reproduced, not fixed.

## Licenses (ship every license and copyright text in the engine pack)

| Part | Code | Weights |
|---|---|---|
| DeepFilterNet 0.5.6, DeepFilterNet3 | MIT or Apache-2.0 | the same, stated upstream in commit 7b14b895 |
| RNNoise 0.2 | BSD-3-Clause | in the tarball (`src/rnnoise_data.c`), no separate license |
| DPDFNet | Apache-2.0 | Apache-2.0 (Hugging Face model card) |
| Spleeter 2-stem | MIT | **unclear**: the paper says MIT, the README names only the code, deezer/spleeter#898 is open |
| Silero VAD | MIT | MIT |
| sherpa-onnx 1.13.2 | Apache-2.0, plus notices of its bundled libraries | |
| onnxruntime 1.24.4 | MIT, plus `ThirdPartyNotices.txt` | |

## DeepFilterNet (`deep-filter -D [--pf]`, git tag v0.5.6; crates.io stops at 0.2.5)

Its model cannot leave the thread it was made on, so each loaded one has its own; the engine keeps one of each kind idle and
encodes while the model works (`engine/src/denoise.rs`). Built and checked against the program itself: `src/deep_filter.rs`, `tests/deep_filter.rs`.

- Library features: `tract,default-model,transforms`. The model is compiled in. tract is locked at 0.19.16.
- The binary's defaults (`libDF/src/bin/enhance_wav.rs`): attenuation limit 100 dB (none); thresholds −15 / 35 / 35, not
  the library's −10 / 30 / 20; post-filter beta 0.02.
- `-D` drops the first 1440 samples without padding the end, so the output is 30 ms shorter. A last partial hop of 480 is
  not processed (zeros).
- Frames with a mean power under 1e-7 give zeros and leave the state alone.
- Reads i16 / 32767, writes `(x * 32767) as i16`.

## RNNoise (`original-1.9:scripts/rnnoise_cli/rnnoise_cli.c`)

- 480-sample frames at 48 kHz, i16 values unscaled as float. No frame is dropped; the last partial frame is padded with
  zeros and only its own samples are written. Clamp, then truncate.
- The output is ~960 samples late, uncompensated **(inferred)**.
- The final encoder gets the source's own rate, channels and bitrate, unlike after DeepFilterNet.
- Compiled into the engine with the original's settings (`build.rs`); checked against the program: `tests/make_rnnoise_goldens.sh`.

## DPDFNet (`original-1.9:scripts/dpdfnet_cli/lite_src/`)

Built and checked against the program's own code: `src/{dpdfnet,litert}.rs`, `tests/make_dpdfnet_goldens.py`; a whole
stereo clip differs from the original's path by −110 dBFS. LiteRT is a static library with only its C API visible
(`third_party/build_litert.sh`).

- LiteRT 2.1.5 (1.0.1 on macOS x86_64) runs `dpdfnet4.tflite` (13,515,600 bytes). D6 keeps this runtime.
- 16 kHz mono f32; window 320 (Vorbis), hop 160, spectrum times 1/320. The state lives in the interpreter.
  LiteRT's `reset_all_variables` does **not** clear it (a second clip came out different, −52 dB); the program ran once
  per file, so every clip here gets a fresh interpreter, loaded ahead in the background (~50 ms).
- ffmpeg decodes for it to f32, and mixes stereo down to floats without lowering the level: 3 dB louder than to s16.
- Attenuation limit: `a = 10^(-dB/20)`; `a * noisy (4 frames late) + (1 - a) * enhanced`; 6, 12 or 18 dB.
- 320 zeros at the end, then 160 reflected on each side; after overlap-add drop 160, then 640, and append zeros.
- Clip, times 32767, truncate.

## Silero VAD (`sherpa-onnx-vad` 1.13.2, CPU, 1 thread)

Built and checked against the original program: `src/silero.rs`, `tests/make_silero_goldens.sh`; intervals and written
audio are identical for four settings.

- The released static library is used (all five targets; onnxruntime 1.24.4; linux-aarch64 has no "no-tts" one), through
  its C API. `third_party/build_sherpa.sh` seals it into one object with only the needed functions visible and renames
  its GNU unique symbols: Eigen's would otherwise clash with LiteRT's.
- 16 kHz s16, window 512, max speech 20 s, buffer 60 s. The program feeds a window only while more than one is left, so
  a clip's last window is never heard; then `Flush`. The add-on read the intervals as printed: `%.3f -- %.3f`.
- An interval starts two windows and the shortest speech before the detector fired. Its audio is written × 32767,
  truncated.
- Thresholds below about 0.0101 are refused: the library compares the float with the double 0.01.
- The library reads the model only from a path, so it is written to a temporary file. **On Windows it opens that path in
  the ANSI code page:** the engine will need a UTF-8 active-code-page manifest.
- Loading takes 12 ms (the first time in a process 70 ms), so the engine loads it ahead.

## Spleeter (sherpa-onnx 1.13.2, CPU, 1 thread per model)

- 44.1 kHz stereo; STFT 4096/1024, periodic Hann, not centred; the lower 1024 bins, the upper ones silent; stretches of
  512 frames (11.9 s), the last one filled up with silence. Each model gives a spectrum; the vocals' share of the squares
  is the mask. Reads / 32768, writes × 32767, truncated.
- **Run on the same onnxruntime 1.24.4 from the sherpa-onnx library, without sherpa-onnx's code around it.** That code
  takes a whole clip in one call that cannot be cancelled (4 s per minute of sound) and needs memory for all of it. Here
  each stretch is a run of its own, stopped by onnxruntime's own flag, and both models run at once: 0.3 s instead of
  0.6 s for a stretch.
- In the background lane the models run one after the other: several files at once are work enough, and each run needs
  about 100 MB. onnxruntime's own memory pool is off, and `main.rs` has glibc give large pieces back at once: 160 MB
  while loaded instead of 500, 560 MB at the most with 4 files at once instead of 1.3 GB, for 10 % more time.
- **The original's defects, not taken over:** a clip has no overlapping windows at its ends, so what the mask left there
  was divided by nearly 0: a full-scale click at the start and at the end. And up to 23 ms went missing at the end. Here
  silence stands around the clip and is cut off again; the golden is the original's program with the same silence.
- The licence of the weights is not stated clearly (the paper says MIT, the README names only the code). The owner decided
  to ship them, as the original does (2026-12-22).

## To verify

- The Windows, macOS and aarch64 archives' contents; `build_sherpa.sh` on macOS.
- The flags of the original's Windows RNNoise binary.
