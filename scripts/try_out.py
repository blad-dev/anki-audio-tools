"""`dev.py try`: a real Anki of its own with the add-on as it is now, to use by hand.

Everything lives in dist/try: profile, notes, media, the add-on's settings. The user's Anki may run beside it, and
nothing of theirs is touched. The folder is kept from one run to the next; `--fresh` starts over.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import release

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "dist" / "try"
CLIPS = ROOT / "tests" / "e2e" / "fixtures" / "audio"
PACKAGE = "1000000003"

# Runs in the Python that has Anki: the profile's collection, with a few notes to try things on.
_NOTES = """
import sys
from pathlib import Path
from anki.collection import Collection
folder, clips = Path(sys.argv[1]), [Path(name) for name in sys.argv[2:]]
folder.mkdir(parents=True)
col = Collection(str(folder / "collection.anki2"))
names = [col.media.add_file(str(clip)) for clip in clips]
notes = [(f"One clip: {name}", f"[sound:{name}]") for name in names]
notes.append(("Several clips in one field", " ".join(f"[sound:{name}]" for name in names)))
notes.append(("Audio on both sides " + f"[sound:{names[0]}]", f"[sound:{names[-1]}]"))
notes.append(("No audio", "Record one here."))
for front, back in notes:
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note["Back"] = front, back
    col.add_note(note, col.decks.id("Default"))
col.close()
"""


def main(python: str, target: str, fresh: bool) -> None:
    exe = ".exe" if sys.platform == "win32" else ""
    engine = ROOT / "engine" / "target" / "release" / f"snappy-engine{exe}"
    if not engine.exists():
        raise SystemExit("build the engine first: dev.py build")
    if fresh:
        shutil.rmtree(BASE, ignore_errors=True)
    profile = BASE / "User 1"
    if not profile.exists():
        clips = [str(CLIPS / name) for name in ("forvo_Vertrag.ogg", "addressable-timecode.mp3")]
        subprocess.run([python, "-c", _NOTES, str(profile), *clips], check=True)
    addon = BASE / "addons21" / PACKAGE
    for name, path in release.addon_files().items():
        (addon / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, addon / name)
    packs = addon / "user_files" / "engine" / f"{release.constant('ENGINE_VERSION')}-{target}"
    packs.mkdir(parents=True, exist_ok=True)
    for path in (engine, *release.libraries(target)):
        shutil.copy2(path, packs / path.name)
    env = {
        **os.environ,
        "ANKI_SINGLE_INSTANCE_KEY": "snappy-try",
    }  # else it would only bring the user's own to the front
    env.pop("SNAPPY_TEST_MODE", None)
    subprocess.run([python, "-c", "import aqt; aqt.run()", "-b", str(BASE), "-p", "User 1"], env=env)
