# Snappy Audio Editor

An Anki add-on for quick audio edits right in the note editor. Every edit is saved as a new file; the original stays untouched, and undo and redo work even after Anki was closed.

It is a rewrite of [Anki Audio Quick Editor](https://github.com/ganqqwerty/anki-audio-tools) by Iurii Katkov, with the same features and the same look, made to run at Anki's own speed on Linux, Windows and macOS.

## What it does

- **In the editor**, for each field with a `[sound:…]`: play, cut, change speed and volume, shorten pauses, denoise, hum the pitch, convert, compress, share.
- **Graph** of pitch and intensity (Praat's), with a cursor, a selection to play, repeat or cut, and markers for shadowing.
- **Recording** of your own voice, drawn next to the clip.
- **Reviewer**: the same tools on a card's answer.
- **Presets** of several steps, and **triggers** that run one when a note is added or edited.
- **Browser**: Batch edits of the selected notes, and Export of their audio as one file.
- In English, German, Japanese, Russian, Vietnamese, and simplified and traditional Chinese.

## Install

It needs Anki 25.09 or newer, on Linux (x86-64), Windows (x86-64) or macOS (Apple silicon or Intel).

1. Get the `.ankiaddon` file from the [releases](https://github.com/blad-dev/anki-audio-tools/releases) and open it with Anki, or choose it in Tools → Add-ons → Install from file.
2. Restart Anki. The audio engine for your system downloads in the background once; the editor says when it is ready.

Without a connection, get your system's engine pack (`snappy-engine-….zip`) from the newest `engine-v…` release and choose it in Settings → Diagnostics → Install engine from file.

If Anki Audio Quick Editor is installed, the first start offers to take over its settings, presets, triggers and undo history, and to turn it off.

## How it is built

- `engine/`: the audio engine in Rust, with FFmpeg, Praat and the denoisers built in. One process that stays ready.
- `addon/`: a thin Python layer between Anki and the engine.
- `ui/`: the toolbar, graph and windows in TypeScript, without a framework.

[SPEC.md](docs/spec/SPEC.md) has the design and the speed limits that the tests enforce, [FEATURES.md](docs/spec/FEATURES.md) every feature. [AGENTS.md](AGENTS.md) says how to work on the code.

```bash
python3 scripts/dev.py setup
.venv/bin/python scripts/dev.py check
.venv/bin/python scripts/dev.py test-e2e
```

## License

AGPL-3.0, see [COPYING](COPYING) and [LICENSE](LICENSE).
