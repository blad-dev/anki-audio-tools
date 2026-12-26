"""What a user of the original add-on brings along (D14): settings, presets, triggers, undo history; pure.

Only reads the original's folder: its settings are in Anki's `meta.json`, the rest in formats this add-on kept."""

from __future__ import annotations

import copy
import json
import logging
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import Any

from .jobs import TRANSFORMS
from .persistent_undo import DB_FILENAME
from .presets import KEY as PRESETS
from .triggers import FOLDER as TRIGGER_STATE
from .triggers import KEY as RULES
from .triggers import OPERATIONS, read_rules

PACKAGE = "anki_audio_quick_editor"
ARTIFACTS = "aqe_artifacts"
BUTTONS = "visible_editor_buttons"
# Its configs before version 2 did not know these two buttons, and showed them once they were updated.
BUTTONS_OF_VERSION_2 = ("aqe:delete-selection", "aqe:delete-rest")
logger = logging.getLogger(__name__)


def find_original(addons: Path) -> Path | None:
    return next(folders_of(PACKAGE, addons), None)


def folders_of(package: str, addons: Path) -> Iterator[Path]:
    """Where the add-on ``package`` is installed; from AnkiWeb, a number is the folder's name."""
    for folder in sorted(addons.iterdir()):
        if not (folder / "__init__.py").is_file():
            continue
        if folder.name == package or _read(folder / "manifest.json").get("package") == package:
            yield folder


def merged_config(
    theirs: dict[str, Any],
    ours: dict[str, Any],
    defaults: dict[str, Any] | None = None,
    their_defaults: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``ours`` with every setting the user changed in the original, and with its default for those changed nowhere
    (C56). What it no longer has is left out (C1, C5); what is no value of its setting is passed over where the setting
    is read. The question can come after weeks: presets and rules made here since, which are not among the ``defaults``,
    stay beside the original's."""
    theirs, config = copy.deepcopy((theirs, ours))
    for key, value in (their_defaults or {}).items():
        if key == "_config_version" or not isinstance(value, bool | int | float | str):
            continue
        if key in ours and ours[key] == (defaults or {}).get(key):
            config[key] = value
    _leave_what_only_it_can(theirs)
    for key in ours.keys() & theirs.keys() - {"_config_version"}:
        value = theirs[key]
        config[key] = {**config[key], **value} if isinstance(value, dict) and isinstance(config[key], dict) else value
    for key in (PRESETS, RULES):
        if isinstance(theirs.get(key), list) and isinstance(ours.get(key), list):
            made = copy.deepcopy(ours[key])
            config[key] = _beside(theirs[key], made, (ours if defaults is None else defaults).get(key) or [])
    buttons = config.get(BUTTONS)
    version = theirs.get("_config_version")
    if BUTTONS in theirs and isinstance(buttons, list) and not (isinstance(version, int) and version >= 2):
        buttons += [button for button in BUTTONS_OF_VERSION_2 if button not in buttons]
    if BUTTONS in theirs and isinstance(buttons, list) and buttons:  # what the original lacks (SPEC C14, C17, C18)
        if any(button in buttons for button in BUTTONS_OF_VERSION_2):
            buttons.append("aqe:copy-selection")
        buttons += ["aqe:copy-file", "aqe:loudness"]
    return config


def _leave_what_only_it_can(theirs: dict[str, Any]) -> None:
    """Without the presets and rules that use a function this add-on does not have: De-reverb, which the original got
    in 1.9.0rc4. One such preset would hide all the others, and one such rule would keep Settings from being saved."""

    def lacks(operation: object, known: Collection[str]) -> bool:
        return isinstance(operation, str) and operation not in known

    def dicts(items: object) -> list[dict[str, Any]]:
        return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []

    presets = [
        preset
        for preset in dicts(theirs.get(PRESETS))
        if any(lacks(step.get("operation"), TRANSFORMS) for step in dicts(preset.get("steps")))
    ]
    ids = [preset.get("id") for preset in presets]
    rules = [
        rule
        for rule in dicts(theirs.get(RULES))
        if (rule.get("action_type") == "operation" and lacks(rule.get("operation"), OPERATIONS))
        or (rule.get("action_type") == "preset" and rule.get("preset_id") in ids)
    ]
    for key, left in ((PRESETS, presets), (RULES, rules)):
        if left:
            logger.warning("not imported, unknown functions: %s", [item.get("name") for item in left])
            theirs[key] = [item for item in theirs[key] if item not in left]


def _beside(theirs: list[Any], ours: list[Any], defaults: list[Any]) -> list[Any]:
    """``theirs``, then what the user made here. The same id twice is the one made here; the same name gets a number."""
    made = [item for item in ours if isinstance(item, dict) and item not in defaults]
    ids = {item.get("id") for item in made}
    kept = [item for item in theirs if not (isinstance(item, dict) and item.get("id") in ids)]
    names = {str(item.get("name")).casefold() for item in kept if isinstance(item, dict)}
    for item in made:
        name, number = item.get("name"), 2
        while isinstance(name, str) and str(item["name"]).casefold() in names:
            item["name"] = f"{name} {number}"
            number += 1
        names.add(str(item.get("name")).casefold())
    return kept + made


def undo_history(original: Path) -> Path | None:
    path = original / "user_files" / DB_FILENAME
    return path if path.is_file() else None


def import_trigger_state(original: Path, folder: Path, config: dict[str, Any]) -> None:
    """What its rules have done is not done again: the entries are the same but for the fingerprint, which says what
    the rule does. ``config`` has the imported rules; one that is off may be turned on later."""
    rules = [{**rule, "enabled": True} for rule in config.get(RULES) or [] if isinstance(rule, dict)]
    fingerprints = {rule.id: rule.fingerprint for rule in read_rules({**config, RULES: rules})}
    for source in (original / ARTIFACTS / TRIGGER_STATE).glob("*.json"):
        found = {}
        for key, entry in _read(source).items():
            fingerprint = fingerprints.get(_rule_of(key) or "")
            if fingerprint is not None and isinstance(entry, dict) and entry.get("status") == "succeeded":
                found[key] = {
                    "status": "succeeded",
                    "last_handled_field_filename": entry.get("last_handled_field_filename"),
                    "action_fingerprint": fingerprint,
                    "last_error": None,
                    "updated_at": entry.get("updated_at"),
                }
        if found:
            target = folder / TRIGGER_STATE / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps({**found, **_read(target)}, indent=2, sort_keys=True), encoding="utf-8")


def _rule_of(key: str) -> str | None:
    try:
        _note, rule, _field = json.loads(key)
    except (TypeError, ValueError):
        return None
    return rule if isinstance(rule, str) else None


def _read(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}
