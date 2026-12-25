"""The states of the UI, each in light and dark mode; conftest.py says how the pictures are taken and compared.

A test walks through the states of one window. States that need the engine, the network or a microphone are reached
with the message Python would send, so that a picture depends on the page alone; the e2e tests check who sends it.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWebEngineCore import QWebEngineSettings
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

from tests.e2e import reviewer_helpers
from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, shift_drag, wait_for_graph
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait, wait_for_track
from tests.e2e.helpers import (
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js_condition,
    wait_for_selector,
)
from tests.e2e.playback_helpers import configure, wait_for_playback
from tests.screenshots.conftest import APPROVE, APPROVED, POPOVER, THEMES, TOOLBAR, Camera, painted, taken

POPOVERS = (
    "play",
    "graph",
    "share",
    "preset",
    "convert",
    "reduce-size",
    "remove-pauses",
    "denoise",
    "pitch-hum",
    "speed",
    "volume",
    "record-voice",
)
GROUPS = [{"name": "Basic", "fields": ["Front", "Back"]}, {"name": "Sentences", "fields": ["Text", "Audio", "Graph"]}]
NOTE_TYPES = [{"id": index, **group} for index, group in enumerate(GROUPS, 1)]
ABOUT = {
    "version": "1.2.3",
    "addon_id": "1000000003",
    "collection": True,
    "folder": "/home/user/Anki2/addons21/1000000003",
    "log_file": "/home/user/Anki2/addons21/1000000003/user_files/logs/addon.log",
    "commit": "0123456789abcdef",
    "commit_message": "What the release changed",
    "engine_status": "Ready",
    "platform": "x86_64-linux",
    "engine_folder": "/home/user/Anki2/addons21/1000000003/user_files/engine/1.2.3-x86_64-linux",
}


def test_id(name: str) -> str:
    return f'[data-testid="{name}"]'


test_id.__test__ = False  # type: ignore[attr-defined]


def defaults(anki_mw) -> dict[str, Any]:
    """The config a new user has, not the e2e suite's toolbar."""
    return copy.deepcopy(anki_mw.addonManager.addonConfigDefaults(ADDON_NUMERIC_ID))


def every_button(anki_mw, mode: str) -> dict[str, Any]:
    buttons = list(defaults(anki_mw)["editor_button_modes"])
    return {"visible_editor_buttons": buttons, "editor_button_modes": dict.fromkeys(buttons, mode)}


def clip(anki_mw, name: str) -> str:
    """Two seconds of a recorded word, as a file without a codec's delay."""
    ffmpeg_convert(SPEECH, Path(anki_mw.col.media.dir()) / name, "-af", "asetpts=N/SR/TB,atrim=end=2")
    return name


@contextmanager
def editor_page(anki_mw, camera: Camera, *files: str, **config: object) -> Iterator[Any]:
    """An editor on a note with ``files`` in one field, and the config of a new user but for ``config``. A graph
    is drawn when the test asks for it."""
    configure(anki_mw, **{**defaults(anki_mw), "show_graph_by_default": False, **config})
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, *(clip(anki_mw, name) for name in files)))
    parent.resize(900, 900)
    editor.widget.resize(900, 900)
    try:
        wait_for_selector(editor.web, TOOLBAR, timeout=10.0)
        camera.prepare(editor.web, alone=True)
        yield editor
    finally:
        parent.close()


def receive(editor, **event: object) -> None:
    """What Python sends the first field."""
    message = {"ord": 0, **event}
    run_js(editor.web, f"__snappy.receive({{note: __snappy.note, ...{json.dumps(message)}}})")


def click(web, selector: str) -> None:
    """A click without the mouse, which would leave the pointer over the control."""
    wait_for_selector(web, selector, timeout=5.0)
    run_js(web, f"document.querySelector({json.dumps(selector)}).click()")


def mouse_away(web) -> None:
    QTest.mouseMove(web.focusProxy(), QPoint(1, 890))
    wait_for_js_condition(web, "!document.querySelector('.sae-controls :hover')", timeout=5.0)


@contextmanager
def popover(editor, kind: str) -> Iterator[None]:
    toggle = f'[data-sae-menu="{kind}"]'
    click(editor.web, toggle)
    wait_for_js_condition(editor.web, f"!!document.querySelector('{toggle}[aria-expanded=true]')", timeout=5.0)
    wait_for_selector(editor.web, ".sae-menu", timeout=5.0)
    yield
    click(editor.web, toggle)
    wait_for_js_condition(editor.web, "!document.querySelector('.sae-menu')", timeout=5.0)


def test_toolbar(anki_mw, camera) -> None:
    with editor_page(anki_mw, camera, "word.wav") as editor:
        camera.elements(editor.web, "toolbar")
        receive(editor, type="history", file=0, undo=["Faster 1.5x", "Volume +15 dB"], redo=["Denoise"])
        camera.elements(editor.web, "toolbar-history")
        for kind in ("undo", "redo"):
            with popover(editor, kind):
                camera.elements(editor.web, f"popover-{kind}", POPOVER)
        receive(editor, type="status", kind="info", text="Copied https://litter.example/word.mp3")
        camera.elements(editor.web, "toolbar-info")
        receive(editor, type="status", kind="error", text="The audio could not be processed.", code="AQE-RENDER-001")
        camera.elements(editor.web, "toolbar-error")
        receive(editor, type="status", kind="info", text="")
        receive(editor, type="engine", text="Downloading audio engine… 42%")
        camera.elements(editor.web, "toolbar-no-engine")
        receive(editor, type="engine", text="")
        click(editor.web, ".sae-help")
        wait_for_selector(editor.web, ".sae-help-body", timeout=5.0)
        editor.web.setMinimumHeight(1200)  # all of it at once
        wait_for_js_condition(editor.web, "innerHeight === 1200", timeout=5.0)
        camera.elements(editor.web, "help")


@pytest.mark.parametrize("mode", ["text", "icon"])
def test_every_button(anki_mw, camera, mode: str) -> None:
    with editor_page(anki_mw, camera, "word.wav", **every_button(anki_mw, mode)) as editor:
        camera.elements(editor.web, f"every-button-{mode}")


def test_popovers(anki_mw, camera) -> None:
    with editor_page(anki_mw, camera, "word.wav", **every_button(anki_mw, "text")) as editor:
        web = editor.web
        kinds = wait_for_js_condition(
            web, "[...document.querySelectorAll('.sae-split-toggle')].map((node) => node.dataset.saeMenu)"
        )
        assert sorted(kinds) == sorted([*POPOVERS, "undo", "redo"]), "a popover has no picture"
        for kind in POPOVERS:
            with popover(editor, kind):
                camera.elements(web, f"popover-{kind}", POPOVER)
                if kind in ("reduce-size", "remove-pauses"):
                    run_js(web, "document.querySelector('.sae-menu .sae-advanced').open = true")
                    if kind == "reduce-size":
                        wait_for_js_condition(web, "/Hz/.test(document.querySelector('.sae-source-info')?.textContent)")
                    camera.elements(web, f"popover-{kind}-advanced", POPOVER)
                if kind == "remove-pauses":
                    click(web, '.sae-menu [data-sae-detector="silero_vad"]')
                    camera.elements(web, f"popover-{kind}-silero", POPOVER)
                if kind == "denoise":
                    click(web, '.sae-menu [data-sae-choice="dpdfnet"]')
                    camera.elements(web, f"popover-{kind}-dpdfnet", POPOVER)


def test_tooltips(anki_mw, camera) -> None:
    with editor_page(anki_mw, camera, "word.wav") as editor:
        for name, command, disabled in (("", "graph", False), ("-disabled", "undo", True)):
            trusted_pointer_to_selector(editor.web, button_selector(command), click=False, disabled=disabled)
            wait_for_selector(editor.web, ".sae-tooltip:not([hidden])", timeout=5.0)
            button = f".sae-tooltip,{button_selector(command)}"
            camera.elements(editor.web, f"tooltip{name}", button)
        mouse_away(editor.web)


def test_files(anki_mw, camera) -> None:
    with editor_page(anki_mw, camera, "first.wav", "a_long_name_of_the_second_clip.wav") as editor:
        camera.elements(editor.web, "files")
        toggle = '[data-sae-menu="file"]'
        click(editor.web, toggle)
        wait_for_selector(editor.web, ".sae-menu", timeout=5.0)
        camera.elements(editor.web, "popover-file", f".sae-menu,.sae-menu-arrow,{toggle}")


def test_graph(anki_mw, camera) -> None:
    config = {"selection_marker_shift_buttons_enabled": True, "repeat_playback_by_default": False}
    with editor_page(anki_mw, camera, "word.wav", **config) as editor:
        web = editor.web
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        camera.elements(web, "graph")
        run_js(web, "__snappyTest.setCursor(0, 600)")
        wait_for_graph(editor, lambda state: abs(state["cursorMs"] - 600) < 1)
        camera.elements(web, "graph-cursor")
        shift_drag(editor, 0.25, 0.75)
        wait_for_graph(editor, lambda state: state["selection"] is not None and state["markersMs"])
        camera.elements(web, "graph-selection")
        click(web, button_selector("chorusing-back"))
        camera.elements(web, "graph-practice")
        run_js(web, "__snappyTest.setViewport(0, 500, 1100)")
        wait_for_graph(editor, lambda state: state["viewportStartMs"] == 500)
        camera.elements(web, "graph-zoomed")


def test_recording(anki_mw, camera, monkeypatch, tmp_path) -> None:
    voice = tmp_path / "voice.wav"
    ffmpeg_convert(SPEECH, voice, "-af", "atrim=start=0.4:duration=1.2,asetpts=N/SR/TB", "-ac", "1")

    class Microphone:
        def __init__(self, path: Path) -> None:
            self.path = path

        def start(self) -> None:
            pass

        def stop(self, done) -> None:
            shutil.copy2(voice, self.path)
            done(None)

        def cancel(self) -> None:
            pass

        def lost(self) -> bool:
            return False

        def level(self) -> None:
            return None

    monkeypatch.setattr(import_runtime_addon_module(".recording"), "new_recorder", Microphone)
    config = {**every_button(anki_mw, "icon"), "repeat_playback_by_default": False}
    with editor_page(anki_mw, camera, "word.wav", **config) as editor:
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        run_js(editor.web, "__snappyTest.setCursor(0, 500)")
        for picture in ("recorded", "recorded-again"):
            for phase in ("recording", "ready"):
                click(editor.web, button_selector("record-voice"))
                wait_for_graph(editor, lambda s, phase=phase: (s["take"] or {}).get("phase") == phase, timeout=15.0)
            camera.elements(editor.web, picture)
            run_js(editor.web, "__snappyTest.setCursor(0, 900)")
    offers = import_runtime_addon_module(".recordings_offer")
    wait_for_condition(lambda: offers._shown is not None, timeout=5.0, message="no offer to trash the recordings")
    camera.widget(offers._shown, "recordings-offer")
    offers._shown.leave()


def test_playing(anki_mw, camera) -> None:
    with editor_page(anki_mw, camera, "word.wav") as editor:
        gesture = QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture
        editor.web.settings().setAttribute(gesture, False)
        click(editor.web, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        camera.elements(editor.web, "playing")
        click(editor.web, button_selector("play"))


@pytest.mark.allow_native_playback(reviewer=True)
def test_reviewer(anki_mw, camera, monkeypatch) -> None:
    monkeypatch.setattr(
        reviewer_helpers, "real_mp3", lambda mw, name: Path(mw.col.media.dir()) / clip(mw, name)
    )  # fmt: skip
    configure(anki_mw, **{**defaults(anki_mw), "show_graph_by_default": False, "enable_reviewer_editor": True})
    anki_mw.resize(900, 900)
    anki_mw.show()
    css = ".card{font-family:arial;font-size:20px;text-align:center}"
    try:
        reviewer, *_ = reviewer_helpers.prepare_reviewer(anki_mw, "word.wav", css=css)
        web = reviewer.web
        reviewer_helpers.show_answer(reviewer)
        wait_for_selector(web, TOOLBAR, timeout=10.0)
        camera.prepare(web, alone=True)
        camera.elements(web, "reviewer")
        with popover(reviewer, "remove-pauses"):
            camera.elements(web, "reviewer-popover", POPOVER)
        click(web, button_selector("graph", 1))
        wait_for_track(reviewer, ord_=1)
        camera.elements(web, "reviewer-graph")
        reviewer_helpers.leave_review(anki_mw)

        answer = "{{FrontSide}}<hr id=answer>{{aqe-audio-panel:Back}}"
        reviewer, *_ = reviewer_helpers.prepare_reviewer(anki_mw, "word.wav", css=css, answer=answer)
        reviewer_helpers.show_answer(reviewer)
        wait_for_selector(web, ".sae-review-open", timeout=10.0)
        camera.prepare(web, alone=True)
        camera.elements(web, "reviewer-trigger", ".sae-review-open")
        reviewer_helpers.leave_review(anki_mw)
    finally:
        anki_mw.hide()


def test_templates(anki_mw, camera, monkeypatch) -> None:
    from aqt.clayout import CardLayout

    window = CardLayout(anki_mw, anki_mw.col.new_note(anki_mw.col.models.by_name("Basic")))
    window.resize(1000, 700)
    try:
        for name in ("snappyTemplateHint", "snappyTemplateAdd"):
            widget = window.findChild(object, name)
            wait_for_condition(widget.isVisible, timeout=5.0, message=f"no {name}")
            camera.widget(widget, f"templates-{name.removeprefix('snappyTemplate').lower()}")

        def shown(dialog: QDialog) -> int:
            dialog.show()
            camera.widget(dialog, "templates-field")
            dialog.close()
            return 0

        monkeypatch.setattr(QDialog, "exec", shown)
        window.findChild(object, "snappyTemplateAdd").click()
    finally:
        monkeypatch.setattr(window.change_tracker, "changed", lambda: False)
        window.reject()


def test_first_start(anki_mw, camera) -> None:
    first_start, second_copy = import_runtime_addon_module(".first_start"), import_runtime_addon_module(".second_copy")
    later = import_runtime_addon_module(".settings_dialog").IMPORT_QUESTION
    for name, ask in (
        ("first-start-import", lambda: first_start.ask(first_start.IMPORT, lambda _yes: None)),
        ("first-start-turn-off", lambda: first_start.ask(first_start.TURN_OFF, lambda _yes: None)),
        ("settings-import-question", lambda: first_start.ask(later, lambda _yes: None)),
        ("second-copy", lambda: second_copy._ask(["1234567890", "snappy_audio_editor"])),
    ):
        ask()
        box = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())
        camera.widget(box, name)
        box.close()


# Dialogs


def fit(dialog, width: int) -> None:
    """As tall as what it shows, so that one picture has all of it."""
    dialog.setMinimumSize(0, 0)
    height = 200
    for _ in range(5):
        dialog.resize(width, height)
        wait_for_js_condition(dialog, f"innerWidth === {width} && innerHeight === {height}", timeout=5.0)
        painted(dialog)
        content = wait_for_js_condition(dialog, "Math.ceil(document.documentElement.scrollHeight)", timeout=5.0)
        if content == height:
            return
        height = content
    pytest.fail("the page grows with its window")


@contextmanager
def settings(anki_mw, camera: Camera, monkeypatch, **config: object) -> Iterator[Any]:
    module = import_runtime_addon_module(".settings_dialog")
    monkeypatch.setattr(module, "about", lambda: ABOUT)
    monkeypatch.setattr(module, "note_types", lambda _col: NOTE_TYPES)
    configure(anki_mw, **{**defaults(anki_mw), **config})
    dialog = open_settings_dialog(anki_mw)
    wait_for_selector(dialog, test_id("button-settings-settings"), timeout=5.0)  # General's last card comes later
    camera.prepare(dialog.web)
    try:
        yield dialog
    finally:
        dialog.close()


def tab(dialog, name: str) -> None:
    click(dialog, test_id(f"settings-tab-{name}"))
    wait_for_js_condition(
        dialog, f"document.querySelector('{test_id(f'settings-tab-{name}')}').getAttribute('aria-selected') === 'true'"
    )


def shoot(camera: Camera, dialog, name: str, width: int = 900) -> None:
    fit(dialog, width)
    camera.page(dialog.web, name)


def test_settings_general(anki_mw, camera, monkeypatch) -> None:
    with settings(anki_mw, camera, monkeypatch) as dialog:
        run_js(dialog, "for (const node of document.querySelectorAll('details')) node.open = true")
        shoot(camera, dialog, "settings-general")
        dialog.send({"type": "settings-error", "code": "AQE-SETTINGS-001", "text": "The settings could not be saved."})
        wait_for_selector(dialog, test_id("save-error"))
        dialog.resize(900, 640)
        wait_for_js_condition(dialog, "innerHeight === 640")
        run_js(dialog, "scrollTo(0, 0)")
        camera.page(dialog.web, "settings-error")


def test_settings_hidden_warning(anki_mw, camera, monkeypatch) -> None:
    buttons = [name for name in defaults(anki_mw)["visible_editor_buttons"] if name != "aqe:settings"]
    with settings(anki_mw, camera, monkeypatch, visible_editor_buttons=buttons) as dialog:
        warning = test_id("settings-hidden-warning")
        # The photographs' places only: they are large, and each JPEG decoder rounds in its own way.
        run_js(
            dialog,
            "document.getElementById('shot-style').textContent +="
            " '.sae-warning img{background:#888!important;object-position:-9999px!important}'",
        )
        for name in ("", "-expanded"):
            if name:
                click(dialog, test_id("settings-hidden-warning-thumbnail"))
                wait_for_selector(dialog, test_id("settings-hidden-warning-expanded-image"))
            loaded = f"[...document.querySelectorAll('{warning} img')].every((node) => node.naturalWidth > 0)"
            wait_for_js_condition(dialog, loaded, timeout=5.0)
            fit(dialog, 900)
            camera.elements(dialog.web, f"settings-hidden-warning{name}", warning)


def test_settings_presets(anki_mw, camera, monkeypatch) -> None:
    presets = defaults(anki_mw)["audio_processing_presets"]
    graph = {**presets[0]["graph"], "enabled": True}
    presets.append({"id": "second", "name": "Slower, with a graph", "steps": [], "graph": graph})
    parameters = {
        "slower": {"speed_step": 1.25},
        "convert": {"target_format": "mp3"},
        "volume_up": {"volume_step_db": 6},
        "denoise": {"denoise_algorithm": "dpdfnet", "dpdfnet_attn_limit_db": 12},
    }
    for operation, values in parameters.items():
        presets[1]["steps"].append({"id": operation, "operation": operation, "parameters": values})
    with settings(anki_mw, camera, monkeypatch, audio_processing_presets=presets) as dialog:
        tab(dialog, "presets")
        shoot(camera, dialog, "settings-presets")
        click(dialog, test_id("preset-list-second"))
        shoot(camera, dialog, "settings-presets-graph")
        click(dialog, test_id("preset-add"))
        shoot(camera, dialog, "settings-presets-invalid")
    with settings(anki_mw, camera, monkeypatch, audio_processing_presets=[]) as dialog:
        tab(dialog, "presets")
        shoot(camera, dialog, "settings-presets-none")


def test_settings_triggers(anki_mw, camera, monkeypatch) -> None:
    with settings(anki_mw, camera, monkeypatch) as dialog:
        tab(dialog, "triggers")
        wait_for_selector(dialog, f"{test_id('trigger-add')}:not(:disabled)", timeout=5.0)
        shoot(camera, dialog, "settings-triggers-none")
        dialog.send({"type": "original-found"})
        wait_for_selector(dialog, f"{test_id('settings-import')}:not([hidden])")
        shoot(camera, dialog, "settings-import")
        run_js(dialog, f"document.querySelector('{test_id('settings-import')}').hidden = true")
        click(dialog, test_id("trigger-add"))
        shoot(camera, dialog, "settings-triggers")
        choose(dialog, "trigger-action-type", "preset")
        shoot(camera, dialog, "settings-triggers-preset")


def test_settings_shortcuts(anki_mw, camera, monkeypatch) -> None:
    with settings(anki_mw, camera, monkeypatch) as dialog:
        click(dialog, test_id("settings-tab-shortcuts"))
        shoot(camera, dialog, "settings-shortcuts")


def test_settings_diagnostics(anki_mw, camera, monkeypatch) -> None:
    with settings(anki_mw, camera, monkeypatch) as dialog:
        tab(dialog, "diagnostics")
        shoot(camera, dialog, "settings-diagnostics")
        report = {"collection": {"decks": 3, "cards": 120}, "engine": {"state": "Ready", "checks": {"ffmpeg": "ok"}}}
        dialog.send({"type": "diagnostics", "job": "health-check", "text": "Everything works.", "report": report})
        text = "The support report file was not found."
        dialog.send({"type": "diagnostics", "job": "support-report", "text": text, "code": "AQE-FILE-001"})
        wait_for_js_condition(dialog, f"document.body.textContent.includes({json.dumps(text)})", timeout=5.0)
        shoot(camera, dialog, "settings-diagnostics-report")


class Nobody:
    """Answers none of a dialog's commands: the test sends the events."""

    running = False

    def on_command(self, dialog, command) -> None:
        pass

    def on_close(self) -> None:
        pass


@contextmanager
def run_window(camera: Camera, view: dict[str, Any], ready: str) -> Iterator[Any]:
    module = import_runtime_addon_module(".dialog_host")
    dialog = module.host().open("Snappy Audio Editor", view, Nobody())
    try:
        wait_for_selector(dialog, test_id(ready), timeout=10.0)
        camera.prepare(dialog.web)
        yield dialog
    finally:
        dialog.close()


def choose(dialog, name: str, value: str) -> None:
    run_js(
        dialog,
        f"""(() => {{
          const node = document.querySelector({json.dumps(test_id(name))});
          node.value = {json.dumps(value)};
          node.dispatchEvent(new Event('change', {{ bubbles: true }}));
        }})()""",
    )
    wait_for_js_condition(dialog, f"document.querySelector({json.dumps(test_id(name))})?.value === {json.dumps(value)}")


def finished(dialog, *, failures: int, text: str, **end: object) -> None:
    """A run from Start to its end."""
    lines = ["Note 1: word.mp3 -> word__aqe_1.mp3", "Note 2: no audio in the field"]
    click(dialog, test_id("batch-start"))
    progress = {"processed": 2, "total": 2, "failures": failures, "lines": lines, "text": "2 of 2"}
    dialog.send({"type": "progress", **progress})
    dialog.send({"type": "end", "text": text, "again": False, **end})
    said = f"document.querySelector('{test_id('run-status')}').textContent.includes({json.dumps(text)})"
    wait_for_js_condition(dialog, said, timeout=5.0)


def batch_view(anki_mw) -> dict[str, Any]:
    config = defaults(anki_mw)
    config["audio_processing_presets"][0]["graph"]["enabled"] = True
    return import_runtime_addon_module(".batch_dialog").view(config, 2, GROUPS)


def test_batch(anki_mw, camera) -> None:
    with run_window(camera, batch_view(anki_mw), "batch-operation") as dialog:
        operations = wait_for_js_condition(
            dialog, f"[...document.querySelector('{test_id('batch-operation')}').options].map((one) => one.value)"
        )
        same = {"faster": "slower", "volume_up": "volume_down"}  # the same form
        for operation in (one for one in operations if one not in same):
            choose(dialog, "batch-operation", operation)
            run_js(dialog, "for (const node of document.querySelectorAll('details')) node.open = true")
            shoot(camera, dialog, f"batch-{operation.replace('_', '-')}", 720)
        choose(dialog, "batch-operation", "slower")
        finished(dialog, failures=0, text="Batch finished: 1 changed, 1 skipped, 0 failed.")
        shoot(camera, dialog, "batch-finished", 720)


def test_batch_failed(anki_mw, camera) -> None:
    with run_window(camera, batch_view(anki_mw), "batch-operation") as dialog:
        choose(dialog, "batch-operation", "slower")
        finished(dialog, failures=1, text="Batch operation failed: the disk is full", code="AQE-BATCH-001")
        shoot(camera, dialog, "batch-failed", 720)


def test_batch_warning(anki_mw, camera) -> None:
    with run_window(camera, batch_view(anki_mw), "batch-operation") as dialog:
        choose(dialog, "batch-operation", "preset")
        choose(dialog, "batch-audio-target-field", "Text")
        warning = {"field": "Text", "notes": 312, "total": 500, "example": "der Vertrag", "on": True}
        dialog.send({"type": "batch-warning", **warning})
        wait_for_js_condition(dialog, f"Boolean(document.querySelector('{test_id('batch-warning')}'))", timeout=5.0)
        shoot(camera, dialog, "batch-warning", 720)


def test_export(anki_mw, camera) -> None:
    view = {"view": "export", "groups": GROUPS, "chosen": [{"name": "Sentences", "fields": ["Audio"]}]}
    with run_window(camera, view, "audio-export-controls") as dialog:
        shoot(camera, dialog, "export", 720)
        click(dialog, test_id("audio-export-mode-combined_mp3"))
        dialog.send({"type": "destination", "path": "/home/user/Documents/anki-audio-export.mp3"})
        wait_for_js_condition(dialog, f"!document.querySelector('{test_id('batch-start')}').disabled", timeout=5.0)
        shoot(camera, dialog, "export-combined", 720)
        finished(dialog, failures=0, text="Exported 2 files.")
        shoot(camera, dialog, "export-finished", 720)


def test_every_approved_picture_is_of_a_state_that_exists(request) -> None:
    """Last: a state that is gone, or got another name, leaves its picture behind. Needs the whole suite's run."""
    here = sys.modules[__name__]
    tests = {name for name in vars(here) if name.startswith("test_") and name != "test_id"}
    items = [item for item in request.session.items if item.module is here]
    if {item.originalname for item in items} != tests or request.session.testsfailed:
        pytest.skip("not the whole suite ran")
    for theme in THEMES:
        left = {path.stem: path for path in (APPROVED / theme).glob("*.png")}
        gone = sorted(left.keys() - taken[theme])
        if APPROVE:
            for name in gone:
                left[name].unlink()
        else:
            assert not gone, f"approved pictures of no state ({theme}); dev.py screenshots --approve deletes them"
