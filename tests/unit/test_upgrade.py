"""Suite #9 (SPEC §8.4): the settings of every release of the original come over (data/original_configs.json).

Its undo history had one format from the first (v1.6), its presets and rules one from v1.8: test_original_import.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from snappy_audio_editor import original_import as imports
from snappy_audio_editor.settings import BUTTONS, MODES, checked, settings_config

OURS = json.loads((Path(imports.__file__).parent / "config.json").read_text(encoding="utf-8"))
PAST = json.loads((Path(__file__).parent / "data" / "original_configs.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("version", PAST)
def test_the_settings_of_every_past_version_come_over(version: str) -> None:
    theirs: dict[str, Any] = PAST[version]
    config = imports.merged_config(theirs, OURS)
    assert config.keys() == OURS.keys()
    shown: dict[str, Any] = {**settings_config(config)}
    assert checked(shown) == shown, "Settings could not save what was imported"
    kept = shown.keys() & theirs.keys() - {BUTTONS, MODES}
    assert {key: shown[key] for key in kept} == {key: theirs[key] for key in kept}
    # an old button order is ours now, a button that is no more is gone, and version 2's two buttons were added
    known = {button for button in theirs[BUTTONS] if button in OURS[MODES]} if BUTTONS in theirs else set(OURS[BUTTONS])
    added: set[str] = set(imports.BUTTONS_OF_VERSION_2) if theirs["_config_version"] < 2 else set()
    if (known | added) & set(imports.BUTTONS_OF_VERSION_2):
        added.add("aqe:copy-selection")  # ours, beside them (SPEC C14)
    if known | added:
        added |= {"aqe:copy-file", "aqe:loudness"}  # ours too (SPEC C17, C18)
    assert set(shown[BUTTONS]) == known | added
    assert shown[MODES] == OURS[MODES] | {
        key: mode for key, mode in theirs.get(MODES, {}).items() if key in OURS[MODES]
    }
