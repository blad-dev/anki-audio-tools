# Security

## Report a problem

Please do not describe a security problem in a public issue.

1. Open the repository's **Security** tab and choose **Report a vulnerability**. Only the maintainer can read it.
2. If that button is not there, open an [issue](https://github.com/blad-dev/snappy-audio-editor/issues) that only asks for a private way to talk, without any details.

What helps: the version (Settings → Diagnostics), your system, and the steps or the file that show the problem. You get an answer as soon as possible; this is a project of one person's spare time. Once the fix is released, the release notes say what was wrong, with your name if you like.

## Which versions get fixes

The newest release only. Anki's add-on window and the releases page say which one that is.

## What to look at

The add-on works on files that other people made: shared decks and downloads.

- **Audio files** are opened by FFmpeg inside a process of its own (`snappy-engine`), built with only the formats that the add-on needs and without network access. A broken file can end that process, not Anki.
- **Names in a note's fields** never lead out of Anki's media folder, and text from notes is never run as HTML or a command.
- **The engine's download** is checked against a sha256 that is part of the add-on.
- **Uploads** happen only on Share, to Catbox or Litterbox.

A way around any of these is a security problem. Libraries with known problems are looked for automatically: GitHub's alerts for Rust, npm and Python, and `scripts/dev.py outdated` every week for the C libraries.
