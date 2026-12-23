# Contributing

Thank you for helping! In any language you like, though English reaches the most people.

## Something does not work

Open an [issue](https://github.com/blad-dev/snappy-audio-editor/issues) with:

- what you did, what happened, and what you expected;
- your system and Anki's version;
- the support report from Settings → Diagnostics → Reveal Support Report. It leaves out your user name, but has the names of audio files: read it before you post it;
- the audio file, if the problem is about one file and you may share it.

A security problem goes a [different way](SECURITY.md).

## An idea or a question

[Discussions](https://github.com/blad-dev/snappy-audio-editor/discussions) are the place. Please ask there before you build something large: the add-on keeps the look and the features of the original on purpose, and every change of behaviour is a decision written down in [SPEC.md](docs/spec/SPEC.md), section 2.

## A better translation

The texts are in `ui/locales/` and `addon/snappy_audio_editor/locales/`, one JSON file for each language: English on the left, the translation on the right. Use the words that Anki itself uses for cards, notes and fields.

## Code

You need Python 3.13, Node 22, and for the engine Rust and a C++ compiler.

```bash
python3 scripts/dev.py setup
.venv/bin/python scripts/dev.py check
.venv/bin/python scripts/dev.py test-e2e
.venv/bin/python scripts/dev.py try
```

`check` runs the linters, the type checks and the fast tests, `test-e2e` the scenarios in a real Anki, and `try` opens an Anki of its own with the add-on, away from your cards. [AGENTS.md](AGENTS.md) has the layout of the code and the rules, for people and for AI tools alike. The important ones:

- A change comes with a test that fails without it.
- The speed limits in SPEC.md, section 4, are tests too, and are not relaxed.
- Every text on the screen is translated into all six languages.

By sending a change you agree that it is published under the project's license, [AGPL-3.0-or-later](LICENSE).
