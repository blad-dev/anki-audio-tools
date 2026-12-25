# AGENTS.md

These are the repository instructions; CLAUDE.md points here.

## Project

**Snappy Audio Editor** is a rewrite of the Anki add-on "Anki Audio Quick Editor". The original's last state is the tag `original-1.9`. Work happens on `main`, in a short-lived branch when a change is large or risky. The goals:
- the same functionality as the original;
- Anki's own speed;
- the same features on Linux, Windows and macOS.

Linux comes first.

The specification is the source of truth. Read the part you are working on before you change code:
- [docs/spec/SPEC.md](docs/spec/SPEC.md): decisions D1–D16, changes C1–C55, speed limits P1–P12, architecture, tests, milestones.
- [docs/spec/FEATURES.md](docs/spec/FEATURES.md): every feature of the original, with IDs.
- [docs/spec/ACCEPTANCE.md](docs/spec/ACCEPTANCE.md): the e2e scenarios, all ported, and v2's own.
- [docs/spec/BASELINE.md](docs/spec/BASELINE.md): measurements of the original.

**Status:** M0 to M8 (SPEC §9) are built; M9 (Windows, macOS, polishing, the first release) is in progress.

## Ask the owner first

Never do these on your own:
- relax a speed limit;
- change anything a user can see beyond SPEC §3: the UI looks like the original's, and an improvement on it is proposed to the owner first;
- drop a test scenario;
- change a decision in SPEC §2.

## Layout

This is the target layout from SPEC §10. Create folders as the milestones need them.

| Path | Contents |
|---|---|
| `engine/` | Rust workspace. The `snappy-engine` process does all audio work: FFmpeg 8.1.4, Praat and neural models, linked in. Praat's goldens come from parselmouth 0.4.7 (`crates/praat/tests/make_goldens.py`); the graph postprocessing's from the original's code on branch main (`crates/ops/tests/make_graph_goldens.py`), and so do Pitch Hum's (`crates/engine/tests/make_hum_goldens.py`). The neural models, and what the original's tools did around each: `crates/neural/NOTES.md`; their goldens come from those tools. |
| `addon/snappy_audio_editor/` | The thin Python package Anki loads. The toolbar: `editor.py` (what is shown, messages), beside it `editor_session.py` (state), `editor_fields.py` (note fields, history, copies), `editor_edits.py` (new files), `editor_graph.py` (graph, recordings), `editor_files.py` (folder, share), `media_trash.py` (files on their way out, tried again while Windows holds them); `new_editor.py` is for Anki's Svelte editor. |
| `ui/` | TypeScript, no framework: the editor runtime (`editor/core.ts` on top of `editor/playback.ts`; menus and popovers (tables in `editor/menu-specs.ts`) and the graph (`editor/graph.ts`, with `graph-model.ts` (calculations), `graph-options.ts`, `graph-settings.ts`, its zoom model `editor/viewport.ts`, and `editor/seekable.ts`, the WAV copy Ogg clips seek in, `editor/recording.ts`, the user's voice over the graph, and `editor/commands.ts`, what Denoise, Share and the like ask of Python) in `editor/lazy.ts`, loaded on first use; `editor/shared.ts` between them) and the dialogs (`dialogs/`: Batch, Export, Settings; pictures in `ui/assets/`). |
| `contracts/` | JSON Schemas for the engine protocol and the bridge; what both use lives once in `common.schema.json` (with tables such as Compress's `x-levels`). Types and constants are generated from them. |
| `tests/` | unit, e2e (real Anki), perf, corpus, diff, upgrade, screenshots (approved pictures of the UI, with a font of their own); `audible/`: the acoustic oracle the audible e2e scenarios run on captured PCM (its tests run with vitest in `ui/`) |
| `scripts/dev.py` | The only task runner. |
| `docs/spec/` | The specification. |

## The original as reference

- Read a file: `git show original-1.9:<path>`.
- Run the original:
  1. `git worktree add --detach .worktrees/main original-1.9`.
  2. Then follow `.worktrees/main/AGENTS.md`.

  That worktree already holds the original's node_modules and vendored wheels. `.worktrees/` is ignored.
- The original's e2e tests are the behavioral reference. Port them as ACCEPTANCE.md describes.

## Commands

`scripts/dev.py` is the only task runner; run it with `.venv/bin/python` (made by `setup`).
- `setup`: `.venv` with the pinned tools of `requirements-dev.txt` (aqt from PyPI, for pyright), and `ui/node_modules`.
- `build`: static FFmpeg, Praat and LiteRT (and RNNoise's sources, sherpa-onnx's released library, DPDFNet's and Silero's models) from pinned sources (`engine/third_party/`, first run ~5 + ~2 + ~10 min; needs cmake and git), the release engine, the UI bundles. `build-ffmpeg`, `build-praat`, `build-litert` and `build-sherpa` build one of them.
- `check`, `test`: static checks; Python, Rust and UI unit tests. `--no-rust-build` where FFmpeg is not built yet.
- `test-e2e`, `perf [--slack 3]`: real Anki from `.venv-tests/venv` (or `SNAPPY_ANKI_PYTHON`); pytest args pass through. `perf` writes `e2e-artifacts/perf.json`. `--desktop` opens real windows (only with the owner's OK). They use the release engine and the built UI bundle: run `build` first after Rust or UI changes. The sound goes to a silent output (`snappy_tests`), not to the speakers.
- `try [--fresh] [--packed FOLDER]`: a real Anki of its own in `dist/try` with the add-on as it is now, or as GitHub packed it, for the owner's hands-on tests; it opens a window.
- `readme-pictures`: takes the pictures of README.md again, into `docs/images/` (~25 s; needs ImageMagick). Run it when what they show has changed.
- `screenshots [--approve]`: every settled state of the UI, light and dark, beside its picture in `tests/screenshots/approved/` (~30 s; Linux only; run `node build.mjs` in `ui/` first after UI changes). `--approve` takes the pictures as they are now: look at them in the diff before you commit. `conftest.py` there explains the method.
- `diff`: the original's own code and the engine edit and analyze every clip of `tests/corpus/manifest.json` (SPEC §8.3; ~2 min; needs the original's commit, which it fetches). `fuzz [--seconds N]`: cargo-fuzz on the protocol and on damaged media.
- `mutants [python|ui|rust] [--jobs 2] [--package snappy-ops]`: suite #13, mutation tests (tools and results in `.mutation/`). A change no unit test notices fails it: write the test, or give the reason in `tests/mutation/explained.toml`.
- `pack-engine`, `pack-addon`: the release's files in `dist/`. A tag `v<VERSION of runtime.py>` publishes them (`.github/workflows/release.yml`); engine changes need a new `ENGINE_VERSION` (runtime.py, `engine/Cargo.toml`, `engine.lock.json`) once that engine is released. A new library or model needs its license: `scripts/release.py`.
- `outdated`: newer fix releases of the C libraries in `engine/third_party/sources.lock`; `weekly.yml` runs it. An update: new version and sha256 there (check the signature), rebuild, then `diff` and the cargo tests must stay as they are. GitHub's Dependabot alerts watch Rust, npm and Python.
- `codegen`: regenerate after a schema change: Python and TS types and constants, and Rust constants from `common.schema.json` (`engine/crates/protocol/src/contracts.rs`). `acceptance-status`: ACCEPTANCE.md ticks vs. ported tests.

## Environment

- Anki for tests is in `.venv-tests/venv`: Anki 26.11, Qt 6.11, Python 3.13.
- Run e2e with `QT_QPA_PLATFORM=offscreen` locally, so no windows open on the owner's desktop. CI uses `xvfb-run`. Offscreen, `dev.py test-e2e` and `dev.py perf` add `--disable-gpu`: real `<audio>` crashes Chromium's GPU thread there now and then.
- On this Debian machine, the system `ffmpeg` and `ffprobe` (7.1) take ~80 ms just to start. v2 must never start a program per operation.

## Working rules

- **Test first.** Use `/tdd`. Port the acceptance scenario or write the unit test, watch it fail, then implement. A feature is done only as defined in SPEC §8.5.
- **Speed is a requirement.** Changes on hot paths come with the perf test for their limit. Pay particular attention to:
  - note load, mounting and edits;
  - work on Anki's main thread (≤ 4 ms);
  - bundle size.
- **Python pure logic stays import-safe**, with no Anki imports. Engine I/O runs only on the client's reader thread; persistent undo's SQLite and hashing only on its worker thread.
- **Contracts are the source of truth** for messages between the engine, Python and the UI. Regenerate the types; never edit generated files.
- **Every text a user sees is translated.** Mark it `` t`…` `` in TypeScript and `tr("… {0}", value)` in Python, and add it to each file in `ui/locales/` or `addon/snappy_audio_editor/locales/` under its English wording; a word that needs two translations gets a hint after `¦`. `ui/test/l10n.test.mjs` finds what is missing or left over. The UI build makes one set of scripts per language (`ui/l10n.mjs`). The support report, logs and exceptions' details stay English.
- What a user notices gets a line in `CHANGELOG.md`, in the user's words.
- **Commits:** one logical change each. The message says what changed for users and why, with measured numbers where speed is involved.
- **Keep this file lean.** When commands or the structure change, replace the outdated lines here.
