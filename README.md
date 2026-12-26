<div align="center">

# Snappy Audio Editor

**Edit, compare and practise audio right in Anki's note editor.**

[![Tests](https://github.com/blad-dev/snappy-audio-editor/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/blad-dev/snappy-audio-editor/actions/workflows/ci.yml)
[![Anki 25.09+](https://img.shields.io/badge/Anki-25.09%2B-2f6fdb)](https://apps.ankiweb.net)
![Linux, Windows, macOS](https://img.shields.io/badge/Linux%20%C2%B7%20Windows%20%C2%B7%20macOS-555)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-3da639)](LICENSE)

[Install](#install) · [What it does](#what-it-does) · [Shortcuts](#shortcuts) · [Questions and problems](https://github.com/blad-dev/snappy-audio-editor/issues)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/editor-dark.png">
  <img src="docs/images/editor-light.png" width="760" alt="A card in Anki's editor: under the field with the word there is the toolbar, and under that the pitch graph with a selected part">
</picture>

</div>

> [!NOTE]
> This is a beta: everything is there and tested by programs, but few people have used it so far. Make a backup first (File → Create Backup), and please tell us [what does not work](https://github.com/blad-dev/snappy-audio-editor/issues) or [what you think of it](https://github.com/blad-dev/snappy-audio-editor/discussions).

You found the perfect recording, but it is too fast, too quiet, or the word you need is in the middle of a sentence. Fix it where you are: under every field with audio there is a toolbar. Each edit makes a new file, the original stays as it is, and Undo still works after Anki was closed. An edit that takes long can be stopped.

## See it

Play the word, select a part of it, and copy that part beside it:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/demo-dark.webp">
  <img src="docs/images/demo-light.webp" width="760" alt="Moving picture: the word plays, a part of the graph is selected, and Copy Region adds it to the field as a second sound">
</picture>

## What it does

### Make a clip right for your card

| | |
|---|---|
| **Cut** | Delete the selected region, or everything else. |
| **Copy** | Put the selected region, or the whole file, beside the clip or into another field: the word and its sentence on one card. |
| **Tempo and volume** | Slower, Faster, Volume − and +, or **Same Loudness**, so that no card is louder than the next. |
| **Clean up** | Remove noise and background music, shorten pauses. |
| **Files** | Convert, compress, share a link, show the file in its folder. |

Each edit makes a new file, and Undo brings the old one back:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/edits-dark.webp">
  <img src="docs/images/edits-light.webp" width="760" alt="Moving picture: only the selected word is kept, then it is made slower, and Undo takes both back">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/menu-dark.png">
  <img src="docs/images/menu-light.png" width="640" alt="A right-click on the selected region opens a menu: Play selection, Copy Region, Copy to field, Delete Region, Delete the rest">
</picture>

### Hear and see the pitch

The graph shows pitch and loudness, measured by [Praat](https://www.praat.org), the tool phoneticians use. Click to place the cursor, drag with Shift to select, repeat a part, or set markers and go through a sentence piece by piece. The Play menu plays slower or faster without changing the file.

### Compare your own voice

Record yourself, and your line is drawn over the speaker's. It starts where the speaker's voice does, even if you began too late, and you can drag it. Record as often as you like: your last ten attempts stay in the graph. While you speak, the graph shows that the microphone hears you.

| | |
|---|---|
| **Compare** | Plays the speaker and then you, on request or by itself after each recording. |
| **Closeness** | Each attempt shows how close its melody is to the speaker's, in percent. Only the ups and downs count, not how high your voice is or how fast you speak. |
| **Keep the best one** | Copy an attempt into any field of the note. |
| **Tidy up** | When you leave the note, its recordings can go to Anki's trash: ask, always or never. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-dark.webp">
  <img src="docs/images/compare-light.webp" width="760" alt="Moving picture: a recording, the user's own line over the speaker's with its closeness in percent, and Compare plays both in turn">
</picture>

Older attempts stay in the graph, drawn faintly:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/recording-dark.png">
  <img src="docs/images/recording-light.png" width="760" alt="The graph with two pitch lines: the speaker's, and the user's own in another colour, with an earlier attempt drawn faintly, and below them the attempts' numbers with their closeness">
</picture>

### Do it once for a thousand cards

- **Batch** edits the audio of all the notes selected in the browser.
- **Export** joins their audio into one file, for a walk.
- **Presets** run several steps with one click.
- **Triggers** run a step or a preset whenever a note is added or edited.
- The same toolbar works **while reviewing**, on the card's answer, if you turn it on.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/batch-dark.webp">
  <img src="docs/images/batch-light.webp" width="760" alt="Moving picture: the Batch window brings the audio of 60 selected notes to the same loudness">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/settings-presets-dark.png">
  <img src="docs/images/settings-presets-light.png" width="760" alt="The Settings window with a preset and its steps">
</picture>

### Set it up your way

Show only the buttons you use, as text or icons, with a preview of your toolbar. Choose your shortcuts, and make text and buttons larger. In English, German, Japanese, Russian, Vietnamese, and simplified and traditional Chinese, in the light and the dark theme.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/settings-general-dark.png">
  <img src="docs/images/settings-general-light.png" width="760" alt="The Settings window with the preview of the toolbar above the settings of each button">
</picture>

## Shortcuts

| | Linux, Windows | macOS |
|---|---|---|
| Play, pause | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>Space</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>Space</kbd> |
| Play from the beginning | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>W</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>U</kbd> |
| Graph | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>G</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>G</kbd> |
| Record, stop | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>S</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>S</kbd> |
| Compare | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>L</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>L</kbd> |
| Copy your recording | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>K</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>E</kbd> |
| Stop a long edit | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>O</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>O</kbd> |
| Undo | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>Z</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>J</kbd> |
| Redo | <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>Y</kbd> | <kbd>⌘</kbd> <kbd>⇧</kbd> <kbd>K</kbd> |

After a click on the graph, <kbd>Space</kbd> plays and pauses too. Settings → Shortcuts changes them and gives any other button one.

## Install

It needs Anki 25.09 or newer, on Linux (x86-64), Windows (x86-64) or macOS (Apple silicon or Intel). It also works in the new editor that Anki 26 offers to try.

> [!WARNING]
> Anki's new editor is still an experiment, and it has a fault of its own, with or without this add-on: when you go from note to note quickly while the computer is very busy, it can write the text of one note into the next (seen in Anki 26.11 and 26.12 beta 1). Anki's usual editor does not have this fault.

1. Get the `.ankiaddon` file from the [releases](https://github.com/blad-dev/snappy-audio-editor/releases) and open it with Anki, or choose it in Tools → Add-ons → Install from file.
2. Restart Anki. The audio engine for your system downloads in the background once; the editor says when it is ready.

Install it from one place only: a second copy, from AnkiWeb for example, would run beside the first with settings of its own; the add-on then asks which one to turn off. To remove it, choose Tools → Add-ons → Delete; your cards and sounds stay as they are.

<details>
<summary>Without a connection</summary>

Get your system's engine pack (`snappy-engine-….zip`) from the newest `engine-v…` release and choose it in Settings → Diagnostics → Install engine from file.
</details>

<details>
<summary>You use Anki Audio Quick Editor</summary>

The first start offers to take over its settings, presets, triggers and undo history, and to turn it off. Later, Settings → Import old settings… does the same. Presets and triggers that use De-reverb, from that add-on's 1.9 test versions, are left out: this add-on does not have that function.
</details>

## Privacy

Your audio is edited on your own computer, and the add-on collects nothing. It goes online for two things only:

- **The audio engine** is downloaded once from this repository's releases.
- **Share** uploads the file, with its name, to [Litterbox](https://litterbox.catbox.moe) (about 3 days) or [Catbox](https://catbox.moe) (permanent), when you click it. Everyone who has the link can hear it. The first time, it asks.

Your recordings are files in Anki's media folder, so AnkiWeb syncs them like any other sound, until they are in the trash. A support report from Settings → Diagnostics is written to a file on your computer and sent nowhere. It leaves out your user name, but has the names of audio files: read it before you post it.

## What is new

[CHANGELOG.md](CHANGELOG.md) lists it for each version.

## Where it comes from

Snappy Audio Editor is based on [Anki Audio Quick Editor](https://github.com/ganqqwerty/anki-audio-tools) by Iurii Katkov: the idea, the features and the look come from there. This one is written anew, to run at Anki's own speed on every system, and goes its own way from here.

## For developers

- `engine/`: the audio engine in Rust, with FFmpeg, Praat and the denoisers built in. One process that stays ready.
- `addon/`: a thin Python layer between Anki and the engine.
- `ui/`: the toolbar, graph and windows in TypeScript, without a framework.

```bash
python3 scripts/dev.py setup
.venv/bin/python scripts/dev.py check
.venv/bin/python scripts/dev.py test-e2e
```

[SPEC.md](docs/spec/SPEC.md) has the design and the speed limits that the tests enforce, [FEATURES.md](docs/spec/FEATURES.md) every feature, and [AGENTS.md](AGENTS.md) says how to work on the code.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) says how to report a problem or send a change, [SECURITY.md](SECURITY.md) what to do about a security problem.

## License

AGPL-3.0, see [COPYING](COPYING) and [LICENSE](LICENSE).
