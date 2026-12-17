# Snappy Audio Editor

An Anki add-on for quick, non-destructive audio edits in the editor, Browser batch operations and pitch graphs. It is fast on Linux, Windows and macOS.

It is a rewrite of [Anki Audio Quick Editor](https://github.com/ganqqwerty/anki-audio-tools) by Iurii Katkov. It has the same features, but runs at Anki's own speed:
- A Rust audio engine with FFmpeg, Praat and the neural denoisers built in.
- A thin Python layer.
- A lean web UI.

**Status:** specification done, implementation starting (milestone M0). Read [docs/spec/SPEC.md](docs/spec/SPEC.md).

The original add-on is on the `main` branch until v2 matches it.

License: AGPL-3.0 (see [COPYING](COPYING) and [LICENSE](LICENSE)).
