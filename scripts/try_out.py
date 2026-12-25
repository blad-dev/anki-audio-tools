"""`dev.py try`: a real Anki of its own with the add-on as it is now, to use by hand.

Everything lives in dist/try: profile, notes, media, the add-on's settings. The user's Anki may run beside it, and
nothing of theirs is touched. The folder is kept from one run to the next; `--fresh` starts over. `--packed` takes a
folder with the add-on and the engines as GitHub packed them for a release.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import release

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "dist" / "try"
CLIPS = ROOT / "tests" / "e2e" / "fixtures" / "audio"
PACKAGE = "1000000003"

# Runs in the Python that has Anki: the first time, notes to try things on go into the profile that Anki makes. It is
# named in the language chosen at the start ("Benutzer 1"), and so are the note types.
_START = """
import sys
import aqt
from aqt import gui_hooks

def add_notes():
    col = aqt.mw.col
    if col.note_count():
        return
    names = [col.media.add_file(clip) for clip in clips]
    notes = [(f"One clip: {name}", f"[sound:{name}]") for name in names]
    notes.append(("Several clips in one field", " ".join(f"[sound:{name}]" for name in names)))
    notes.append((f"Audio on both sides [sound:{names[0]}]", f"[sound:{names[-1]}]"))
    notes.append(("No audio", "Record one here."))
    kind = next(each for each in col.models.all() if len(each["flds"]) == 2 and each["type"] == 0)
    for front, back in notes:
        note = col.new_note(kind)
        note.fields = [front, back]
        col.add_note(note, 1)
    aqt.mw.reset()

clips = sys.argv[2:]
gui_hooks.profile_did_open.append(add_notes)
aqt._run(argv=["anki", "-b", sys.argv[1]])
"""


def _copy_built(addon: Path, packs: Path, target: str) -> None:
    exe = ".exe" if sys.platform == "win32" else ""
    engine = ROOT / "engine" / "target" / "release" / f"snappy-engine{exe}"
    if not engine.exists():
        raise SystemExit("build the engine first: dev.py build")
    for name, path in release.addon_files().items():
        (addon / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, addon / name)
    for path in (engine, *release.libraries(target)):
        shutil.copy2(path, packs / path.name)


def _unpack(packed: Path, addon: Path, packs: Path, target: str) -> None:
    for pattern, folder in (("*.ankiaddon", addon), (f"snappy-engine-*-{target}.zip", packs)):
        files = list(packed.glob(pattern))
        if len(files) != 1:
            raise SystemExit(f"{packed} should have one {pattern}")
        with zipfile.ZipFile(files[0]) as pack:
            pack.extractall(folder)
    for program in packs.glob("snappy-engine*"):
        program.chmod(0o755)


def main(python: str, target: str, fresh: bool, packed: Path | None) -> None:
    if fresh:
        shutil.rmtree(BASE, ignore_errors=True)
    addon = BASE / "addons21" / PACKAGE
    packs = addon / "user_files" / "engine" / f"{release.constant('ENGINE_VERSION')}-{target}"
    packs.mkdir(parents=True, exist_ok=True)
    if packed:
        _unpack(packed, addon, packs, target)
    else:
        _copy_built(addon, packs, target)
    env = {
        **os.environ,
        "ANKI_SINGLE_INSTANCE_KEY": "snappy-try",
    }  # else it would only bring the user's own to the front
    env.pop("SNAPPY_TEST_MODE", None)
    clips = [str(CLIPS / name) for name in ("forvo_Vertrag.ogg", "addressable-timecode.mp3")]
    subprocess.run([python, "-c", _START, str(BASE), *clips], env=env)
