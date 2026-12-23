"""One function for each picture; conftest.py says how to take them."""

from __future__ import annotations

import copy
import shutil
import subprocess  # nosec B404
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QRect
from PyQt6.QtTest import QTest

from tests.e2e.conftest import ADDON_NUMERIC_ID, ROOT, import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, shift_drag, wait_for_graph
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.editor_helpers import button_selector, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import run_js, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure, stop_audio, trusted_click

IMAGES = ROOT / "docs" / "images"
CLEAN = "*{caret-color:transparent!important} ::-webkit-scrollbar{display:none}"


@pytest.fixture(params=["light", "dark"])
def theme(request, anki_mw) -> str:
    from aqt.theme import Theme

    anki_mw.set_theme(Theme[request.param.upper()])
    IMAGES.mkdir(parents=True, exist_ok=True)
    return str(request.param)


def defaults(anki_mw) -> dict[str, Any]:
    return copy.deepcopy(anki_mw.addonManager.addonConfigDefaults(ADDON_NUMERIC_ID))


@contextmanager
def note_editor(anki_mw, height: int = 560, **config: object) -> Iterator[Any]:
    """The editor on a card of a German word, as a user has it."""
    configure(anki_mw, **{**defaults(anki_mw), "repeat_playback_by_default": False, **config})
    ffmpeg_convert(SPEECH, Path(anki_mw.col.media.dir()) / "der_Vertrag.mp3", "-b:a", "192k")
    note = anki_mw.col.new_note(anki_mw.col.models.by_name("Basic"))
    note["Front"], note["Back"] = "der Vertrag [sound:der_Vertrag.mp3]", "contract"
    anki_mw.col.add_note(note, anki_mw.col.decks.id("German"))
    editor, parent = open_editor(anki_mw, note)
    parent.resize(860, height)
    editor.widget.resize(860, height)
    try:
        wait_for_js_condition(editor.web, "!!document.querySelector('.sae-controls')", bool, timeout=10.0)
        run_js(
            editor.web,
            f"document.head.append(Object.assign(document.createElement('style'), {{textContent: {CLEAN!r}}}))",
        )
        yield editor
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()
        anki_mw.col.remove_notes([note.id])  # the next one would be its duplicate


def save(web, name: str, theme: str, selector: str | None = None) -> None:
    """``web`` as it looks now, or the box around what ``selector`` finds."""
    QTest.qWait(450)
    picture = web.grab()
    if selector is not None:
        boxes = f"[...document.querySelectorAll({selector!r})].map((node) => node.getBoundingClientRect())"
        box = wait_for_js(
            web,
            f"(() => {{ const all = {boxes}; const of = (side) => all.map((box) => box[side]);"
            " return [Math.min(...of('left')), Math.min(...of('top')),"
            " Math.max(...of('right')), Math.max(...of('bottom'))]; })()",
        )
        left, top, right, bottom = (round(value * 2) for value in box)
        picture = picture.copy(QRect(left, top, right - left, bottom - top))
    target = IMAGES / f"{name}-{theme}.png"
    assert picture.save(str(target))
    if quantize := shutil.which("convert"):  # a third of the size, and no difference to see
        subprocess.run([quantize, str(target), "-strip", "+dither", "-colors", "192", f"PNG8:{target}"], check=True)  # nosec B603


def test_editor(anki_mw, theme: str) -> None:
    with note_editor(anki_mw) as editor:
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        shift_drag(editor, 0.22, 0.62)
        save(editor.web, "editor", theme)


def test_copy_menu(anki_mw, theme: str) -> None:
    with note_editor(anki_mw) as editor:
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        shift_drag(editor, 0.22, 0.62)
        run_js(
            editor.web,
            "(() => { const plot = document.querySelector('[data-testid=\"sae-graph-plot-0\"]');"
            " const b = plot.getBoundingClientRect();"
            " plot.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true,"
            " clientX: b.left + b.width * 0.35, clientY: b.top + 60 })); })()",
        )
        save(editor.web, "menu", theme)


def test_recording(anki_mw, theme: str, monkeypatch, tmp_path) -> None:
    # The same word, spoken a little higher and slower.
    ffmpeg_convert(SPEECH, tmp_path / "same.wav", "-af", "atrim=start=0.3,asetpts=N/SR/TB", "-ac", "1")
    with wave.open(str(tmp_path / "same.wav")) as same, wave.open(str(tmp_path / "higher.wav"), "wb") as higher:
        higher.setparams(same.getparams())
        higher.setframerate(round(same.getframerate() * 1.07))
        higher.writeframes(same.readframes(same.getnframes()))
    voice = tmp_path / "voice.wav"
    ffmpeg_convert(tmp_path / "higher.wav", voice, "-af", "atempo=0.86")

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

        def level(self) -> None:
            return None

    monkeypatch.setattr(import_runtime_addon_module(".recording"), "new_recorder", Microphone)
    buttons = [*defaults(anki_mw)["visible_editor_buttons"], "aqe:record-voice"]
    with note_editor(anki_mw, visible_editor_buttons=buttons) as editor:
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        for phase in ("recording", "ready"):
            run_js(editor.web, f"document.querySelector({button_selector('record-voice')!r}).click()")
            wait_for_graph(editor, lambda s, phase=phase: (s["take"] or {}).get("phase") == phase, timeout=15.0)
        save(editor.web, "recording", theme, ".sae-graph")


@pytest.mark.parametrize("tab", ["general", "presets"])
def test_settings(anki_mw, theme: str, tab: str) -> None:
    configure(anki_mw, **defaults(anki_mw))
    dialog = open_settings_dialog(anki_mw)
    try:
        dialog.resize(900, 640)
        run_js(dialog.web, f"document.querySelector('[data-testid=\"settings-tab-{tab}\"]').click()")
        QTest.qWait(200)
        run_js(dialog.web, "document.querySelector('.sae-tabs').scrollIntoView()")
        save(dialog.web, f"settings-{tab}", theme)
    finally:
        dialog.close()


def test_demo(anki_mw) -> None:
    """The moving picture: play, select a part, copy it beside the word."""
    from aqt.theme import Theme

    anki_mw.set_theme(Theme.DARK)
    IMAGES.mkdir(parents=True, exist_ok=True)
    frames = IMAGES / "frames"
    shutil.rmtree(frames, ignore_errors=True)
    frames.mkdir()
    shots: list[Path] = []

    def film(web, ms: int) -> None:
        for _ in range(ms // 80):
            shots.append(frames / f"{len(shots):04}.png")
            web.grab().scaledToWidth(1000).save(str(shots[-1]))
            QTest.qWait(45)

    with note_editor(anki_mw) as editor:
        web = editor.web
        film(web, 800)
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        film(web, 800)
        trusted_click(editor, button_selector("play"))
        film(web, 2600)
        for step in range(1, 9):
            shift_drag(editor, 0.22, 0.22 + 0.05 * step)
            film(web, 80)
        film(web, 800)
        run_js(web, "document.querySelector('.sae-selection-toolbar [data-sae-command=\"copy-selection\"]').click()")
        wait_for_js_condition(
            web, "document.querySelector('.sae-status').textContent", lambda t: t.startswith("Copied")
        )
        film(web, 2400)
    subprocess.run(  # nosec B603
        ["convert", "-delay", "8", "-loop", "0", *map(str, shots), "-quality", "70", str(IMAGES / "demo.webp")],
        check=True,
    )
    shutil.rmtree(frames)
