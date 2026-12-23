# Baseline measurements (2026-12-17)

What the original add-on costs on Linux, measured before v2. The speed limits in [SPEC.md §4](SPEC.md#4-speed-limits) are set against these numbers.

## Setup

| Item | Value |
|---|---|
| Machine | Debian 13, Linux 6.12, AMD Ryzen 7 5800H (16 threads), 14 GB RAM |
| Anki | 26.11, Qt 6.11, Python 3.13.18; the test venv is `.venv-tests/venv` |
| Qt platform | `QT_QPA_PLATFORM=offscreen` |
| Clips | 3 s mono MP3 (sine tone), notes with one audio field |
| ffmpeg | the system `ffmpeg` / `ffprobe` 7.1.6 from Debian |
| Versions measured | "original" = tag `original-1.9` (1.9.0rc3); "linux-support" = branch `linux-support` (9798ffe) |

The measurement scripts are in [baseline/](baseline/). Each one is copied into `e2e/` of a worktree of the version being measured. Run them like this:

```bash
cd .worktrees/main   # git worktree add --detach .worktrees/main original-1.9
AQE_MEASURE_OUT=/tmp/out.json QT_QPA_PLATFORM=offscreen PYTHONPATH=../../docs/spec/baseline \
  ../../.venv-tests/venv/bin/python -m pytest e2e/test_zz_profile.py -p nodialog -q --randomly-seed=1
```

## Results

| Action | Original | linux-support | Anki alone |
|---|---|---|---|
| Page frozen per Browser card switch (heartbeat gaps > 4 ms, median) | 203 ms | 72 ms | 17 ms |
| Longest page freeze while switching cards | 428 ms | 66 ms | |
| Card switch until the controls are visible | 230 ms | 218 ms (includes a 120 ms debounce) | |
| Opening an editor until Anki's fields exist | 700–880 ms | 510–760 ms | same; this is Anki's own cost |
| Opening an editor until the controls exist | 740–930 ms | 690–950 ms | |
| Graph: click until drawn | 210–320 ms | 220–265 ms | |
| "Faster": click until the field holds the new file | 411–418 ms | 395–433 ms | |
| Add-on import at startup | 11.5 ms | | |
| Empty AnkiWebView dialog until its DOM is ready | | | 230 ms first, then 95 ms |
| Qt widget dialog with 300 controls built from Python | | | 120 ms |

Earlier numbers on the `linux-support` branch, from its commit messages:
- Every card switch re-ran the 714 KB editor bundle (141 → 64 ms).
- WeakMap-heavy transpiled output caused garbage-collection pauses of up to 735 ms (fixed to 39 ms by targeting Chromium 90).
- About 20 tooltips were set up per card (64 → 54 ms).
- Memory grew to 147 MB over 54 card switches (fixed to 18 MB).

## Where the time goes

Traced subprocesses during one editor session. Times are in ms from opening the editor.

```
   0  open editor
 914  controls ready, Graph clicked
 979  ffprobe duration                          85 ms
1137  graph shown
2640  click Faster
2665  ffprobe duration                          85 ms
2751  ffprobe stream metadata                   83 ms
2834  ffmpeg atrim+atempo → libmp3lame          97 ms
2932  ffprobe duration of the result            82 ms
3036  field updated                             (396 ms after the click)
3301  ffprobe duration of the new file          88 ms   (graph and metadata refresh)
```

- **Program startup dominates.** Debian's `ffprobe -version` alone takes 80 ms, because it loads 214 shared libraries. The real work of an edit, atempo plus MP3 encoding of 3 s, is about 10–15 ms. One "Faster" runs four tools one after another, which accounts for about 350 of its 410 ms.
- **The editor page is heavy.** It runs a 714 KB Svelte + bits-ui bundle; the settings bundle is 3.85 MB and the batch bundle 442 KB. Most of the per-card page freeze is building the Svelte toolbar.
- **The Python side is small.** cProfile measured about 32 ms per card switch on the main thread, including Anki's own note loading.
- **Linux is missing features.** RNNoise, DPDFNet, Spleeter and Silero don't work on Linux, because no runtime pack exists for it. Pause removal skips its denoise step there.

## Original runtime pack, for reference

The packs exist for macOS arm64/x86_64 and Windows x86_64 only. Each is about 155 MB zipped.

| Tool | Size |
|---|---|
| ffmpeg + ffprobe 8.1.1 | 63–204 MB each |
| deep-filter 0.5.6 | 27–30 MB |
| dpdfnet | 40–49 MB |
| onnxruntime 1.24.4 | 16–30 MB |
| rnnoise-cli (RNNoise 0.2) | 1.5 MB |
| sherpa-spleeter (sherpa-onnx 1.13.2) | 0.3–0.5 MB |
| silero-vad | 0.3–0.5 MB |
| Spleeter fp16 models | 2 × 19.7 MB |
| Silero model | 0.6 MB |

Pinned sources: `original-1.9:release_assets.lock.json` and `original-1.9:runtime_release.lock.json`.
