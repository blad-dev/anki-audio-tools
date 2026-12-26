"""One function for each picture; conftest.py says how to take them."""

from __future__ import annotations

import copy
import shutil
import subprocess  # nosec B404
import time
import wave
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest

from tests.e2e.browser_helpers import browser_dialog, choose, test_id
from tests.e2e.conftest import ADDON_NUMERIC_ID, ROOT, import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, shift_drag, wait_for_graph
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, sound_filename
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import run_js, wait_for_condition, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure, stop_audio, trusted_click

IMAGES = ROOT / "docs" / "images"
CLEAN = "*{caret-color:transparent!important} ::-webkit-scrollbar{display:none}"
STYLE = f"document.head.append(Object.assign(document.createElement('style'), {{textContent: {CLEAN!r}}}))"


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
    configure(
        anki_mw, **{**defaults(anki_mw), "show_graph_by_default": False, "repeat_playback_by_default": False, **config}
    )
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
            STYLE,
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


@pytest.fixture
def voices(monkeypatch, tmp_path) -> None:
    """Instead of a microphone: the same word, spoken a little higher and slower; the second attempt comes closer."""
    ffmpeg_convert(SPEECH, tmp_path / "same.wav", "-af", "atrim=start=0.3,asetpts=N/SR/TB", "-ac", "1")
    spoken = []
    for higher, tempo in ((1.12, 0.8), (1.07, 0.86)):
        with wave.open(str(tmp_path / "same.wav")) as same, wave.open(str(tmp_path / "higher.wav"), "wb") as raised:
            raised.setparams(same.getparams())
            raised.setframerate(round(same.getframerate() * higher))
            raised.writeframes(same.readframes(same.getnframes()))
        spoken.append(tmp_path / f"voice{len(spoken)}.wav")
        ffmpeg_convert(tmp_path / "higher.wav", spoken[-1], "-af", f"atempo={tempo}")

    class Microphone:
        def __init__(self, path: Path) -> None:
            self.path = path

        def start(self) -> None:
            pass

        def stop(self, done) -> None:
            shutil.copy2(spoken.pop(0), self.path)
            done(None)

        def cancel(self) -> None:
            pass

        def lost(self) -> bool:
            return False

        def level(self) -> None:
            return None

    monkeypatch.setattr(import_runtime_addon_module(".recording"), "new_recorder", Microphone)


def test_recording(anki_mw, theme: str, voices) -> None:
    buttons = [*defaults(anki_mw)["visible_editor_buttons"], "aqe:record-voice"]
    with note_editor(anki_mw, visible_editor_buttons=buttons) as editor:
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        for phase in ("recording", "ready") * 2:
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


POINTER = """
(() => {
  document.getElementById('demo-pointer')?.remove();  // the window of the other theme's film is the same one
  const node = document.body.appendChild(document.createElement('div'));
  node.id = 'demo-pointer';
  node.style.cssText = 'position:fixed;left:0;top:0;z-index:99999;pointer-events:none;width:20px;height:28px';
  node.innerHTML = '<svg viewBox="0 0 20 28" width="20" height="28"><path d="M2 2v20l5-5 3.5 8 3.5-1.5L10.5 16H18z"'
    + ' fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
})()
"""


class Film:
    """Pictures of ``web`` with the time each is seen; a drawn pointer shows what is clicked."""

    def __init__(self, web, folder: Path) -> None:
        self.web, self.folder = web, folder
        self.frames: list[tuple[Path, int]] = []  # and hundredths of a second
        self.at = (430.0, 500.0)
        run_js(web, POINTER)

    def shoot(self, hundredths: int, width: int = 960) -> None:
        run_js(
            self.web,
            f"document.getElementById('demo-pointer').style.transform = 'translate({self.at[0]}px,{self.at[1]}px)'",
        )
        QTest.qWait(30)
        path = self.folder / f"{len(self.frames):04}.png"
        self.web.grab().scaledToWidth(width, Qt.TransformationMode.SmoothTransformation).save(str(path))
        self.frames.append((path, hundredths))

    def place(self, selector: str, x: float = 0.5, y: float = 0.5) -> tuple[float, float]:
        box = f"document.querySelector({selector!r}).getBoundingClientRect()"
        return tuple(
            wait_for_js(self.web, f"(b => [b.left + b.width * {x}, b.top + b.height * {y}])({box})")  # type: ignore[return-value]
        )

    def go(self, to: tuple[float, float], steps: int = 16, each: Callable[[float], None] | None = None) -> None:
        """The pointer glides there in ``steps`` pictures, 25 a second."""
        start = self.at
        for step in range(1, steps + 1):
            part = step / steps
            eased = part * part * (3 - 2 * part)
            self.at = (start[0] + (to[0] - start[0]) * eased, start[1] + (to[1] - start[1]) * eased)
            if each is not None:
                each(eased)
            self.shoot(4)

    def click(self, selector: str, pause: int = 25) -> None:
        self.go(self.place(selector))
        self.shoot(pause)
        run_js(self.web, f"document.querySelector({selector!r}).click()")

    def follow(self, going_on: Callable[[], bool], longest_s: float = 15.0) -> None:
        """What moves by itself, as fast as it does."""
        end = time.monotonic() + longest_s
        while going_on() and time.monotonic() < end:
            began = time.monotonic()
            self.shoot(1)
            QTest.qWait(70)  # about eight pictures a second: the file stays small
            path, _ = self.frames[-1]
            self.frames[-1] = (path, max(2, round((time.monotonic() - began) * 100)))

    def save(self, target: Path) -> None:
        arguments = [word for path, delay in self.frames for word in ("-delay", str(delay), str(path))]
        subprocess.run(["convert", *arguments, "-loop", "0", "-quality", "70", str(target)], check=True)  # nosec B603


def test_demo(anki_mw, theme: str, tmp_path) -> None:
    """The moving picture: play, select a part, copy it beside the word."""
    plot = '[data-testid="sae-graph-plot-0"]'
    copy_button = '.sae-selection-toolbar [data-sae-command="copy-selection"]'
    with note_editor(anki_mw) as editor:
        web = editor.web
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        film = Film(web, tmp_path)
        film.shoot(0)
        film.frames.clear()
        QTest.qWait(600)  # until all of it is on the screen
        film.shoot(90)
        film.go(film.place(button_selector("play")))
        film.shoot(25)
        # Played at a quarter of the speed and shown four times as fast, the cursor moves evenly.
        trusted_click(editor, button_selector("play"))
        QTest.mouseMove(web.focusProxy(), QPoint(1, 1))
        run_js(web, "window.__snappyTest.audio(0).playbackRate = 0.25")
        shown, until = 0.0, time.monotonic() + 20
        while time.monotonic() < until:
            state = wait_for_graph(editor, lambda _state: True)
            now = state["progressMs"]
            if now < shown or now > state["durationMs"] - 60:
                break
            if now - shown >= 40:
                film.shoot(round((now - shown) / 10))
                shown = now
            QTest.qWait(10)
        assert shown > 1000, "it did not play"
        stop_audio(editor)
        run_js(web, "window.__snappyTest.setCursor(0, 0)")
        film.shoot(60)
        film.go(film.place(plot, 0.22, 0.6), 20)
        film.shoot(25)
        film.go(film.place(plot, 0.62, 0.6), 34, lambda part: shift_drag(editor, 0.22, 0.22 + 0.4 * max(part, 0.02)))
        film.shoot(90)
        film.go(film.place(copy_button))
        film.shoot(30)
        run_js(web, f"document.querySelector({copy_button!r}).click()")
        status = "document.querySelector('.sae-status').textContent"
        wait_for_js_condition(web, status, lambda text: text.startswith("Copied"))
        QTest.qWait(400)  # the field has grown by the new sound
        film.at = film.place(copy_button)
        film.shoot(350)
        film.save(IMAGES / f"demo-{theme}.webp")


def test_edits(anki_mw, theme: str, tmp_path) -> None:
    """The moving picture of a chain of edits: only the word is kept, then slower; and undone."""
    with note_editor(anki_mw) as editor:
        note, web = editor.note, editor.web
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        film = Film(web, tmp_path)

        def drawn() -> None:
            wait_for_graph(editor, lambda s: s["hasTrack"] and s["sourceFilename"] == sound_filename(note.fields[0]))
            stop_audio(editor)
            film.shoot(70)

        def edit(selector: str) -> None:
            before = sound_filename(note.fields[0])
            film.click(selector)
            wait_for_condition(lambda: sound_filename(note.fields[0]) != before, timeout=20.0, message=selector)
            drawn()

        plot = '[data-testid="sae-graph-plot-0"]'
        film.shoot(0)
        film.frames.clear()
        QTest.qWait(600)
        film.shoot(60)
        film.go(film.place(plot, 0.2, 0.6), 14)
        film.go(film.place(plot, 0.7, 0.6), 24, lambda part: shift_drag(editor, 0.2, 0.2 + 0.5 * max(part, 0.02)))
        film.shoot(40)
        edit('.sae-selection-toolbar [data-sae-command="delete-rest"]')
        edit(button_selector("slower"))
        edit(button_selector("undo"))
        edit(button_selector("undo"))
        film.shoot(100)
        film.save(IMAGES / f"edits-{theme}.webp")


def test_compare(anki_mw, theme: str, voices, tmp_path) -> None:
    """The moving picture of an own recording: the line over the speaker's, its closeness, and both heard in turn."""
    with note_editor(anki_mw) as editor:
        web = editor.web
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        film = Film(web, tmp_path)
        film.shoot(0)
        film.frames.clear()
        QTest.qWait(600)
        film.shoot(50)
        film.click(button_selector("record-voice"))
        wait_for_graph(editor, lambda s: (s["take"] or {}).get("phase") == "recording", timeout=15.0)
        end = time.monotonic() + 0.8
        film.follow(lambda: time.monotonic() < end)
        film.click(button_selector("record-voice"), 5)
        wait_for_graph(editor, lambda s: (s["take"] or {}).get("phase") == "ready", timeout=15.0)
        film.shoot(100)
        compare = '[data-testid="sae-compare-0"]'
        film.go(film.place(compare))
        film.shoot(25)
        trusted_click(editor, compare)  # the page plays only what a user has clicked
        wait_for_graph(editor, lambda s: s["take"]["comparing"])
        film.follow(lambda: wait_for_graph(editor, lambda _state: True)["take"]["comparing"])
        QTest.qWait(300)
        film.shoot(150)
        film.save(IMAGES / f"compare-{theme}.webp")


def test_batch(anki_mw, theme: str, tmp_path) -> None:
    """The moving picture of Batch: the same loudness for all the selected notes."""
    configure(anki_mw, **defaults(anki_mw))
    media, notes = Path(anki_mw.col.media.dir()), []
    for number in range(1, 61):
        ffmpeg_convert(SPEECH, media / f"word_{number:02}.mp3", "-af", f"volume={(number * 7) % 13 - 9}dB")
        notes.append(basic_audio_note(anki_mw, f"word_{number:02}.mp3"))
    with browser_dialog(anki_mw, *notes) as dialog:
        dialog.resize(760, 520)
        run_js(dialog.web, STYLE)
        film = Film(dialog.web, tmp_path)
        film.shoot(0)
        film.frames.clear()
        QTest.qWait(600)
        film.shoot(80)
        film.go(film.place(test_id("batch-operation")))
        film.shoot(20)
        choose(dialog, "batch-operation", "loudness")
        film.shoot(90)
        film.click(test_id("batch-start"))
        controller = dialog.controller
        film.follow(lambda: not controller.finished)
        film.shoot(300)
        film.save(IMAGES / f"batch-{theme}.webp")
