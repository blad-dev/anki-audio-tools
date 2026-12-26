"""Importing from the original add-on (D14)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from snappy_audio_editor import original_import as imports
from snappy_audio_editor.persistent_undo import Journal
from snappy_audio_editor.presets import read_presets
from snappy_audio_editor.settings import checked, settings_config
from snappy_audio_editor.triggers import read_rules

OURS = json.loads((Path(imports.__file__).parent / "config.json").read_text(encoding="utf-8"))


def addon(folder: Path, name: str, **manifest: str) -> Path:
    made = folder / name
    made.mkdir()
    (made / "__init__.py").touch()
    if manifest:
        (made / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return made


def test_the_original_is_found_by_its_package_or_folder(tmp_path: Path) -> None:
    addon(tmp_path, "1", package="another")
    addon(tmp_path, "2")
    (tmp_path / "2" / "manifest.json").write_text("no json", encoding="utf-8")
    (tmp_path / "files_backup").mkdir()
    assert imports.find_original(tmp_path) is None
    by_package = addon(tmp_path, "3", package="anki_audio_quick_editor")
    assert imports.find_original(tmp_path) == by_package
    (by_package / "__init__.py").unlink()  # what is left of one that was deleted
    by_name = addon(tmp_path, "anki_audio_quick_editor")
    assert imports.find_original(tmp_path) == by_name


def test_what_the_user_never_changed_there_stays_as_it_was_there() -> None:
    """SPEC C56: Play goes on repeating, and no graph shows by itself. Anki stores a setting only once it is saved."""
    defaults = {"repeat": False, "graph": True, "speed": 1.5, "size": 1.0, "buttons": ["ours"], "_config_version": 3}
    original = {"repeat": True, "graph": False, "speed": 1.2, "size": 2.0, "buttons": ["theirs"], "_config_version": 2}
    original["gone"] = 1
    ours = {**defaults, "speed": 1.7}  # changed here before the import
    config = imports.merged_config({"graph": True}, ours, defaults, original)
    assert config == {**ours, "repeat": True, "size": 2.0}


def test_settings_come_over_and_the_rest_keeps_its_defaults() -> None:
    theirs = {
        "_config_version": 2,
        "enabled": True,
        "ffmpeg_path": "/usr/bin/ffmpeg",
        "speed_step": 1.2,
        "visible_editor_buttons": ["aqe:play"],
        "editor_button_modes": {"aqe:play": "text"},
        "audio_processing_presets": [],
    }
    config = imports.merged_config(theirs, OURS)
    assert config.keys() == OURS.keys()
    assert config["_config_version"] == OURS["_config_version"]
    assert config["speed_step"] == 1.2
    assert config["visible_editor_buttons"] == ["aqe:play", "aqe:copy-file", "aqe:loudness"]
    assert config["editor_button_modes"] == {**OURS["editor_button_modes"], "aqe:play": "text"}
    assert config["audio_processing_presets"] == []
    assert config["volume_step_db"] == OURS["volume_step_db"]
    assert OURS["editor_button_modes"]["aqe:play"] == "icon", "the defaults were changed"


def test_the_settings_share_nothing_with_what_they_were_made_from() -> None:
    theirs = {"audio_processing_presets": [{"id": "p"}]}
    config = imports.merged_config(theirs, OURS)
    config["editor_button_modes"]["aqe:play"] = "text"
    config["audio_processing_presets"][0]["id"] = "q"
    assert OURS["editor_button_modes"]["aqe:play"] == "icon" and theirs["audio_processing_presets"] == [{"id": "p"}]


def test_a_setting_of_another_kind_is_passed_on_for_its_reader_to_judge() -> None:
    config = imports.merged_config({"editor_button_modes": "text", "speed_step": {"aqe:play": 1}}, OURS)
    assert (config["editor_button_modes"], config["speed_step"]) == ("text", {"aqe:play": 1})


COPY = "aqe:copy-selection"


NEW = ["aqe:copy-file", "aqe:loudness"]  # SPEC C17, C18


def test_the_buttons_the_original_does_not_have_come_along() -> None:
    def buttons(*theirs: str) -> list[str]:
        config = {"_config_version": 3, "visible_editor_buttons": list(theirs)}
        return imports.merged_config(config, OURS)["visible_editor_buttons"]

    assert buttons("aqe:play", "aqe:delete-rest") == ["aqe:play", "aqe:delete-rest", COPY, *NEW]
    assert buttons("aqe:delete-selection") == ["aqe:delete-selection", COPY, *NEW]
    assert buttons("aqe:play") == ["aqe:play", *NEW]
    assert buttons() == [], "its user wants no toolbar"


@pytest.mark.parametrize("version", [None, 1])
def test_settings_older_than_the_delete_buttons_get_them(version: int | None) -> None:
    config = imports.merged_config({"_config_version": version, "visible_editor_buttons": ["aqe:play"]}, OURS)
    assert config["visible_editor_buttons"] == ["aqe:play", "aqe:delete-selection", "aqe:delete-rest", COPY, *NEW]
    without = imports.merged_config({"_config_version": version}, OURS)
    assert without["visible_editor_buttons"] == OURS["visible_editor_buttons"]


def rule(name: str) -> dict[str, Any]:
    return {
        "id": name,
        "name": name,
        "enabled": True,
        "event": "add",
        "note_type": {"id": 1, "name": "Basic"},
        "source_field": "Front",
        "action_type": "operation",
        "operation": "convert",
        "parameters": {"target_format": "mp3"},
    }


@pytest.mark.parametrize("enabled", [True, False])
def test_what_its_triggers_did_is_not_done_again(tmp_path: Path, enabled: bool) -> None:
    # A rule that is off keeps its history too: turned on later, it leaves alone what it has done.
    original, artifacts = addon(tmp_path, "original"), tmp_path / "ours"
    config = {"audio_trigger_rules": [{**rule("mp3"), "enabled": enabled}]}
    theirs = {
        '[7,"mp3","Front"]': {
            "status": "succeeded",
            "last_handled_field_filename": "a.mp3",
            "action_fingerprint": "theirs",
            "generation_token": "x",
            "updated_at": "2026-01-02T03:04:05+00:00",
        },
        '[8,"mp3","Front"]': {"status": "failed", "action_fingerprint": "theirs"},
        '[9,"gone","Front"]': {"status": "succeeded", "last_handled_field_filename": "b.mp3"},
        "no key": {"status": "succeeded"},
        '[11,["mp3"],"Front"]': {"status": "succeeded"},
        '[10,"mp3","Front"]': "no entry",
    }
    source = original / "aqe_artifacts" / "trigger_state" / "0123456789abcdef.json"
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps(theirs), encoding="utf-8")
    imports.import_trigger_state(original, artifacts, config)
    (found,) = (artifacts / "trigger_state").iterdir()
    assert found.name == source.name
    entries = json.loads(found.read_text(encoding="utf-8"))
    assert list(entries) == ['[7,"mp3","Front"]']
    assert entries['[7,"mp3","Front"]'] == {
        "status": "succeeded",
        "last_handled_field_filename": "a.mp3",
        "action_fingerprint": read_rules({"audio_trigger_rules": [rule("mp3")]})[0].fingerprint,
        "last_error": None,
        "updated_at": "2026-01-02T03:04:05+00:00",
    }


def test_the_triggers_of_every_profile_come_over_beside_what_ours_did(tmp_path: Path) -> None:
    original, artifacts = addon(tmp_path, "original"), tmp_path / "ours"
    source = original / "aqe_artifacts" / "trigger_state"
    source.mkdir(parents=True)
    key, other = '[7,"mp3","Front"]', '[8,"mp3","Front"]'
    for name in ("1.json", "2.json"):
        found = {key: {"status": "succeeded", "last_handled_field_filename": f"{name}.mp3"}}
        (source / name).write_text(json.dumps(found), encoding="utf-8")
    (source / "3.json").write_text("[1]", encoding="utf-8")
    ours = artifacts / "trigger_state" / "2.json"
    ours.parent.mkdir(parents=True)
    ours.write_text(json.dumps({key: {"status": "failed"}, other: {"status": "failed"}}), encoding="utf-8")
    imports.import_trigger_state(original, artifacts, {"audio_trigger_rules": [rule("mp3")]})
    first, second = (json.loads(path.read_text(encoding="utf-8")) for path in sorted(ours.parent.iterdir()))
    assert first[key]["last_handled_field_filename"] == "1.json.mp3"
    assert second == {key: {"status": "failed"}, other: {"status": "failed"}}  # ours is the newer


def test_nothing_to_import_makes_no_files(tmp_path: Path) -> None:
    original = addon(tmp_path, "original")
    imports.import_trigger_state(original, tmp_path / "ours", {})
    assert not (tmp_path / "ours").exists()
    assert imports.undo_history(original) is None
    history = original / "user_files" / "persistent_undo.sqlite3"
    history.mkdir(parents=True)
    assert imports.undo_history(original) is None  # no file
    history.rmdir()
    history.touch()
    assert imports.undo_history(original) == history


def row(note: int, old: str, new: str) -> dict[str, Any]:
    texts = ("collection_id", "operation_type", "old_field_html", "new_field_html", "old_state_json", "new_state_json")
    more = ("old_media_sha256", "new_media_sha256", "status_summary")
    numbers = ("field_index", "old_media_size", "new_media_size", "created_at_ms")
    return {**dict.fromkeys((*texts, *more), "x"), **dict.fromkeys(numbers, 0), "note_id": note} | {
        "old_filename": old,
        "new_filename": new,
    }


def test_its_undo_history_is_older_than_ours(tmp_path: Path) -> None:
    theirs, ours = Journal(tmp_path / "theirs.sqlite3"), Journal(tmp_path / "ours.sqlite3")
    theirs.append(row(1, "a", "b"))
    undone = theirs.append(row(1, "b", "c"))
    theirs.mark_undone([undone], 5)
    theirs.append(row(1, "b", "d"))
    theirs.close()
    for old, new in (("d", "e"), ("e", "f"), ("f", "g"), ("g", "h")):
        ours.append(row(1, old, new))
    ours.copy_from(tmp_path / "theirs.sqlite3")
    found = ours.recent_undoable("x", 1, 0, limit=100)
    assert [(r.old_filename, r.new_filename) for r in found] == [
        ("g", "h"),
        ("f", "g"),
        ("e", "f"),
        ("d", "e"),
        ("b", "d"),
        ("a", "b"),
    ]
    ours.append(row(1, "h", "i"))
    assert ours.recent_undoable("x", 1, 0, limit=1)[0].new_filename == "i"
    ours.close()


def test_its_undo_history_can_come_over_again(tmp_path: Path) -> None:
    """From Settings, after the user worked with both: nothing twice, and the latest edit first."""
    theirs, ours = Journal(tmp_path / "theirs.sqlite3"), Journal(tmp_path / "ours.sqlite3")
    theirs.append({**row(1, "a", "b"), "created_at_ms": 1})
    ours.copy_from(tmp_path / "theirs.sqlite3")
    ours.append({**row(1, "b", "c"), "created_at_ms": 2})
    theirs.append({**row(1, "c", "d"), "created_at_ms": 3})
    theirs.close()
    for _ in range(2):
        ours.copy_from(tmp_path / "theirs.sqlite3")
        found = ours.recent_undoable("x", 1, 0, limit=100)
        assert [(r.old_filename, r.new_filename) for r in found] == [("c", "d"), ("b", "c"), ("a", "b")]
    ours.append({**row(1, "d", "e"), "created_at_ms": 4})
    assert ours.recent_undoable("x", 1, 0, limit=1)[0].new_filename == "e"
    ours.close()


def test_a_broken_undo_history_leaves_ours_alone(tmp_path: Path) -> None:
    (tmp_path / "theirs.sqlite3").write_text("no database, but long enough to be looked at" * 40, encoding="utf-8")
    ours = Journal(tmp_path / "ours.sqlite3")
    ours.append(row(1, "a", "b"))
    with pytest.raises(Exception, match="not a database"):
        ours.copy_from(tmp_path / "theirs.sqlite3")
    assert len(ours.recent_undoable("x", 1, 0, limit=9)) == 1
    ours.append(row(1, "b", "c"))
    ours.close()


def test_presets_and_rules_made_here_since_stay_beside_the_originals() -> None:
    """The original can be installed long after this add-on."""
    [shipped] = OURS["audio_processing_presets"]

    def preset(id_: str, name: str) -> dict[str, Any]:
        return {**shipped, "id": id_, "name": name}

    changed = {**shipped, "name": "Shipped, changed there"}
    ours = {
        **OURS,
        "audio_processing_presets": [
            shipped,
            preset("mine", "Same name"),
            preset("also mine", "same name 2"),
            preset("both", "Mine"),
            preset("third", "Taken"),
        ],
        "audio_trigger_rules": [{"id": "rule", "name": "Rule"}],
    }
    theirs = {
        "audio_processing_presets": [
            changed,
            preset("theirs", "same NAME"),
            preset("both", "Theirs"),
            preset("taken", "taken"),
            preset("taken 2", "Taken 2"),
        ],
        "audio_trigger_rules": [],
    }

    config = imports.merged_config(theirs, ours, OURS)

    names = [(item["id"], item["name"]) for item in config["audio_processing_presets"]]
    assert names == [
        (shipped["id"], "Shipped, changed there"),
        ("theirs", "same NAME"),
        ("taken", "taken"),
        ("taken 2", "Taken 2"),
        ("mine", "Same name 2"),
        ("also mine", "same name 2 2"),
        ("both", "Mine"),
        ("third", "Taken 3"),
    ]
    assert len(read_presets(config)) == 8
    assert config["audio_trigger_rules"] == [{"id": "rule", "name": "Rule"}]
    assert ours["audio_processing_presets"][1]["name"] == "Same name"


def test_what_needs_the_originals_de_reverb_stays_there() -> None:
    """Its 1.9 release candidates have that function, this add-on has not. One such preset hid all the others, and one
    such rule kept Settings from being saved."""
    [shipped] = OURS["audio_processing_presets"]
    dry = {"id": "dry", "operation": "dereverb", "parameters": {"dereverb_algorithm": "cathar", "dereverb_mix": 0.5}}
    room = {**shipped, "id": "room", "name": "Less room", "steps": [*shipped["steps"], dry]}

    def rule(name: str, **action: Any) -> dict[str, Any]:
        return {
            "id": name,
            "name": name,
            "enabled": True,
            "event": "add",
            "note_type": {"id": 1, "name": "Basic"},
            "source_field": "Front",
            "target_field": None,
            "parameters": {},
            **action,
        }

    theirs = {
        "_config_version": 3,
        "visible_editor_buttons": ["aqe:play", "aqe:dereverb", "aqe:slower"],
        "audio_processing_presets": [shipped, room],
        "audio_trigger_rules": [
            rule("faster", action_type="operation", operation="faster"),
            rule("dry", action_type="operation", operation="dereverb"),
            rule("clean", action_type="preset", preset_id=shipped["id"]),
            rule("room", action_type="preset", preset_id="room"),
        ],
    }

    config = imports.merged_config(theirs, OURS, OURS)

    assert [preset.id for preset in read_presets(config)] == [shipped["id"]]
    assert [item["id"] for item in config["audio_trigger_rules"]] == ["faster", "clean"]
    shown: dict[str, Any] = {**settings_config(config)}
    assert checked(shown) == shown, "Settings could not save what was imported"
    assert len(theirs["audio_processing_presets"]) == 2
