"""Recording the user's voice over a graph (F-REC-01..03, F-TB-21..24, F-GRA-02).

Ported from the original's e2e/test_editor_voice_recording_comparison_workflow.py, with real speech instead of tones.
The microphone is a stand-in that hands over a prepared clip; the tests after the first are this version's own.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, open_real_graph_editor, shift_drag, wait_for_graph
from tests.e2e.editor_helpers import (
    activate,
    basic_audio_note,
    button_selector,
    open_editor,
    press_shortcut,
    status_js,
    type_into_field,
)
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import (
    run_js,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure, set_repeat, trusted_click

RECORDING = ("record-voice", "play-recording", "share-recording", "show-recording-file")
PANEL = ["aqe:play", "aqe:analyze", "aqe:slower", "aqe:share", "aqe:record-voice", "aqe:play-recording"]


class Microphone:
    """Hears ``voice``: every recording is a copy of it."""

    def __init__(self, voice: Path) -> None:
        self.voice = voice
        self.calls: list[str] = []
        self.path: Path | None = None
        self.refuses: str | None = None
        self.fails: str | None = None
        self.peak: float | None = None

    def __call__(self, path: Path) -> Microphone:
        self.path = path
        return self

    def start(self) -> None:
        if self.refuses is not None:
            raise import_runtime_addon_module(".recording").RecordingError(self.refuses)
        self.calls.append("start")

    def stop(self, done) -> None:
        self.calls.append("stop")
        if self.fails is None:
            assert self.path is not None
            shutil.copy2(self.voice, self.path)
        done(self.fails)

    def cancel(self) -> None:
        self.calls.append("cancel")

    def level(self) -> float | None:
        return self.peak


@pytest.fixture
def microphone(anki_mw, tmp_path, monkeypatch) -> Microphone:
    ffmpeg_convert(SPEECH, tmp_path / "voice.wav", "-af", "atrim=start=0.4:duration=1.6,asetpts=N/SR/TB", "-ac", "1")
    fake = Microphone(tmp_path / "voice.wav")
    monkeypatch.setattr(import_runtime_addon_module(".recording"), "new_recorder", fake)
    dismiss_offer()
    return fake


def dismiss_offer() -> None:
    """The line about an earlier test's recordings (SPEC C27) goes, and those files stay."""
    from PyQt6 import sip

    offers = import_runtime_addon_module(".recordings_offer")
    if offers._shown is not None and not sip.isdeleted(offers._shown):  # it goes with its window
        offers._shown.leave()


def offered(stem: str) -> set[str]:
    """The recordings of the clip ``stem`` that are offered now. Those of another test may be there as well: its page
    can go, and tell so, as late as Python and Qt like."""
    shown = import_runtime_addon_module(".recordings_offer")._shown
    return set() if shown is None else {name for name in shown.names if name.startswith(f"{stem}__aqe_voice_")}


def settle(ms: int = 400) -> None:
    """Time for something to happen that should not."""
    from PyQt6.QtTest import QTest

    QTest.qWait(ms)


def open_target(anki_mw, name: str, seconds: float = 1.0, **config: object):
    """An editor with the recording panel and the graph of a clip that long: (editor, parent)."""
    source = Path(anki_mw.col.media.dir()) / name
    ffmpeg_convert(SPEECH, source, "-af", f"asetpts=N/SR/TB,atrim=end={seconds}")
    editor, parent, _track = open_real_graph_editor(anki_mw, source, visible_editor_buttons=PANEL, **config)
    return editor, parent


def enabled(editor) -> list[str]:
    buttons = {name: button_selector(name) for name in RECORDING}
    state = wait_for_js_condition(
        editor.web,
        f"Object.entries({buttons!r}).filter(([, at]) => !document.querySelector(at).disabled).map(([name]) => name)",
        lambda value: value is not None,
    )
    return list(state)


def record_from(editor, ms: int) -> dict:
    """Place the cursor and press Record: the graph once the recording runs."""
    run_js(editor.web, f"window.__snappyTest.setCursor(0, {ms})")
    trusted_click(editor, button_selector("record-voice"))
    return wait_for_graph(editor, lambda state: (state["take"] or {}).get("phase") == "recording")


def finish(editor) -> dict:
    trusted_click(editor, button_selector("record-voice"))
    return wait_for_graph(editor, lambda state: (state["take"] or {}).get("phase") == "ready", timeout=15.0)


def test_editor_voice_recording_comparison_workflow(anki_mw, microphone, monkeypatch) -> None:
    revealed: list[Path] = []
    uploaded: list[tuple[Path, str]] = []
    monkeypatch.setattr(import_runtime_addon_module(".file_reveal"), "reveal", revealed.append)

    def upload(path: Path, target: str) -> str:
        uploaded.append((path, target))
        return f"https://example.test/{target}/{path.name}"

    monkeypatch.setattr(import_runtime_addon_module(".file_sharing"), "upload_file", upload)
    editor, parent = open_target(anki_mw, "editor_voice_recording_target.wav")
    try:
        panel = wait_for_js_condition(
            editor.web,
            f"""
            (() => {{
              const record = document.querySelector({button_selector("record-voice")!r});
              const panel = record.closest('.sae-panel'), style = getComputedStyle(panel);
              return {{
                role: panel.getAttribute('role'), name: panel.getAttribute('aria-label'),
                label: panel.firstElementChild.textContent, radius: style.borderRadius, border: style.borderTopWidth,
                icons: Array.from(panel.querySelectorAll('[data-sae-command]'), (node) => !!node.querySelector('svg')),
              }};
            }})()
            """,
            lambda value: value is not None,
        )
        title = "Record / Play yours"
        assert panel == {
            "role": "group", "name": title, "label": title, "radius": "9px", "border": "0px", "icons": [True] * 4
        }  # fmt: skip
        assert enabled(editor) == ["record-voice"]

        state = record_from(editor, 900)
        target_ms = state["targetDurationMs"]
        assert state["take"]["startMs"] == 900 and state["take"]["pitchPaths"] == 0
        running = wait_for_graph(editor, lambda s: s["cursorMs"] > target_ms + 100)
        assert running["durationMs"] >= running["cursorMs"] and running["viewportStartMs"] > 0
        assert running["viewportEndMs"] >= running["cursorMs"]
        scroller = "document.querySelector('[data-testid=sae-time-scrollbar-scroll-0]')"
        wait_for_js_condition(
            editor.web,
            f"((bar) => [bar.parentElement.hidden, bar.scrollWidth > bar.clientWidth, bar.scrollLeft > 0])({scroller})",
            lambda value: value == [False, True, True],
        )

        ready = finish(editor)
        assert microphone.calls == ["start", "stop"] and microphone.path is not None
        assert ready["take"]["src"] == microphone.path.name and ready["take"]["pitchPaths"] > 0
        # The voice speaks at 900 ms already: the take's goes there too, and with it the silence before it (SPEC C23).
        assert 700 < ready["take"]["startMs"] < 900
        assert ready["take"]["endMs"] == pytest.approx(ready["take"]["startMs"] + 1600, abs=30)
        assert ready["durationMs"] == ready["take"]["endMs"]
        assert ready["targetDurationMs"] == target_ms and ready["cursorMs"] == 900
        assert ready["status"].startswith("Drag your line")
        assert enabled(editor) == list(RECORDING)

        label = f"document.querySelector({button_selector('play-recording')!r}).getAttribute('aria-label')"
        trusted_click(editor, button_selector("play-recording"))
        wait_for_graph(editor, lambda s: s["take"]["playback"] == "playing" and s["cursorMs"] > 1000)
        wait_for_js_condition(editor.web, label, lambda value: value == "Pause yours")
        trusted_click(editor, button_selector("play-recording"))
        paused = wait_for_graph(editor, lambda s: s["take"]["playback"] == "paused")
        assert paused["cursorMs"] > 900
        wait_for_js_condition(editor.web, label, lambda value: value == "Play yours")
        trusted_click(editor, button_selector("play-recording"))
        ended = wait_for_graph(editor, lambda s: s["take"]["playback"] == "stopped", timeout=10.0)
        assert ended["cursorMs"] == 900

        trusted_click(editor, button_selector("show-recording-file"))
        wait_for_condition(lambda: revealed == [microphone.path], timeout=5.0, message="Show yours showed no file")
        trusted_click(editor, button_selector("share-recording"))
        wait_for_condition(
            lambda: uploaded == [(microphone.path, "litterbox")], timeout=5.0, message="Share yours uploaded no file"
        )
        wait_for_graph(editor, lambda s: s["status"].startswith("Copied Litterbox link for"))
        assert enabled(editor) == list(RECORDING)
    finally:
        editor.set_note(None)
        parent.close()


def test_a_recording_that_fails_says_why_and_the_editor_goes_on(anki_mw, microphone) -> None:
    editor, parent = open_target(anki_mw, "editor_voice_recording_fails.wav")
    try:
        microphone.refuses = "Unable to initialize voice recorder: No audio input device is available."
        trusted_click(editor, button_selector("record-voice"))
        state = wait_for_graph(editor, lambda s: s["statusKind"] == "error")
        assert state["status"] == f"AQE-RECORDING-001: {microphone.refuses}" and state["take"] is None
        microphone.refuses = None
        microphone.fails = "Voice recording failed: IOError"
        record_from(editor, 0)
        trusted_click(editor, button_selector("record-voice"))
        state = wait_for_graph(editor, lambda s: s["statusKind"] == "error")
        assert state["status"] == "AQE-RECORDING-001: Voice recording failed: IOError"
        assert enabled(editor) == ["record-voice"]
        # A take the engine cannot read.
        microphone.fails = None
        microphone.voice.write_bytes(b"no sound")
        record_from(editor, 0)
        trusted_click(editor, button_selector("record-voice"))
        state = wait_for_graph(editor, lambda s: s["statusKind"] == "error", timeout=15.0)
        assert state["status"].startswith("AQE-RECORDING-001: ") and enabled(editor) == ["record-voice"]
        assert microphone.path is not None and not microphone.path.exists()
    finally:
        editor.set_note(None)
        parent.close()


def test_leaving_the_note_or_closing_the_editor_ends_the_recording(anki_mw, microphone) -> None:
    recording = import_runtime_addon_module(".recording")
    editor, parent = open_target(anki_mw, "editor_voice_recording_left.wav")
    try:
        record_from(editor, 0)
        editor.set_note(basic_audio_note(anki_mw, "editor_voice_recording_left.wav"), focusTo=0)
        wait_for_condition(lambda: microphone.calls == ["start", "cancel"], timeout=5.0, message="it went on")
        assert recording.active() is None
        click_graph_and_wait(editor)
        record_from(editor, 0)
    finally:
        editor.set_note(None)
        parent.close()
    wait_for_condition(lambda: microphone.calls == ["start", "cancel"] * 2, timeout=5.0, message="it went on")
    assert recording.active() is None


def test_a_second_editor_waits_for_the_first_ones_recording(anki_mw, microphone) -> None:
    editor, parent = open_target(anki_mw, "editor_voice_recording_two.wav")
    other, other_parent = open_editor(anki_mw, basic_audio_note(anki_mw, "editor_voice_recording_two.wav"))
    try:
        click_graph_and_wait(other)
        record_from(editor, 0)
        run_js(other.web, f"document.querySelector({button_selector('record-voice')!r}).click()")
        state = wait_for_graph(other, lambda s: s["status"] == "Still processing. Please wait.")
        assert state["take"] is None and enabled(other) == ["record-voice"]
        assert microphone.calls == ["start"]
        finish(editor)
    finally:
        for each, window in ((other, other_parent), (editor, parent)):
            each.set_note(None)
            window.close()


def test_a_take_starts_with_the_words_voice_and_can_be_dragged(anki_mw, microphone) -> None:
    """The voice is the clip's own from 400 ms on: recorded at the clip's start, it belongs 400 ms later (SPEC C23)."""
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QWidget

    editor, parent = open_target(anki_mw, "editor_voice_recording_aligned.wav", 2.0)
    try:
        activate(editor)
        microphone.peak = 0.5
        record_from(editor, 0)
        status = "document.querySelector('.sae-status').textContent"
        wait_for_js_condition(editor.web, status, lambda text: text == "Recording...")
        QTest.qWait(400)  # the volume is being drawn meanwhile
        state = finish(editor)
        placed = state["take"]["startMs"]
        assert placed == pytest.approx(400, abs=40)

        # A point of the drawn line: it is where the plot shows the ew-resize cursor.
        find = """
        (() => {
          const plot = document.querySelector('[data-testid="sae-graph-plot-0"]');
          const canvas = plot.querySelector('canvas'), box = canvas.getBoundingClientRect();
          const context = canvas.getContext('2d'), ratio = canvas.width / box.width;
          const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
          const color = getComputedStyle(plot).getPropertyValue('--sae-voice').match(/[0-9a-f]{2}/gi);
          const wanted = color.slice(0, 3).map((value) => parseInt(value, 16));
          const off = (at) => wanted.reduce((sum, value, index) => sum + Math.abs(pixels[at + index] - value), 0);
          const found = [];
          for (let at = 0; at < pixels.length; at += 4)
            if (off(at) < 24 && pixels[at + 3] > 200)
              found.push([(at / 4) % canvas.width, Math.floor(at / 4 / canvas.width)]);
          const [x, y] = found[Math.floor(found.length / 2)] ?? [];
          return found.length ? [box.left + x / ratio, box.top + y / ratio, found.length] : null;
        })()
        """
        plot = "document.querySelector('[data-testid=\"sae-graph-plot-0\"]')"

        def at_the_line() -> tuple[QWidget, QPoint]:
            x, y, _count = wait_for_js_condition(editor.web, find, lambda value: value is not None)
            start = QPoint(round(x), round(y))
            widget = editor.web.childAt(start) or editor.web
            return widget, widget.mapFrom(editor.web, start)

        def on_the_line() -> (
            bool
        ):  # a move that comes before the page has shown the line is lost, and the page can shift
            widget, here = at_the_line()
            QTest.mouseMove(widget, here + QPoint(0, 40))
            QTest.mouseMove(widget, here)
            QTest.qWait(50)
            return wait_for_js(editor.web, f"getComputedStyle({plot}).cursor") == "ew-resize"

        wait_for_condition(on_the_line, message="no ew-resize cursor on the line")
        widget, here = at_the_line()
        before = wait_for_graph(editor, lambda s: True)
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, here)
        QTest.mouseMove(widget, here + QPoint(30, 5))
        QTest.mouseMove(widget, here + QPoint(60, 5))
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, here + QPoint(60, 5))
        wanted = placed + 60 / before["plot"]["width"] * (before["viewportEndMs"] - before["viewportStartMs"])
        after = wait_for_graph(editor, lambda s: abs(s["take"]["startMs"] - wanted) < 15)
        assert after["cursorMs"] == before["cursorMs"] and after["selection"] == before["selection"]

        trusted_click(editor, button_selector("play-recording"))
        playing = wait_for_graph(editor, lambda s: s["take"]["playback"] == "playing" and s["progressMs"] > 0)
        assert playing["progressMs"] >= after["take"]["startMs"]
    finally:
        editor.set_note(None)
        parent.close()


def test_attempts_are_kept_heard_and_removed(anki_mw, microphone, monkeypatch) -> None:
    """SPEC C24: each recording of a graph stays, a number chooses the one that Play yours, Folder and Share mean."""
    revealed: list[Path] = []
    monkeypatch.setattr(import_runtime_addon_module(".file_reveal"), "reveal", revealed.append)
    editor, parent = open_target(anki_mw, "editor_voice_recording_attempts.wav", 2.0)
    try:
        activate(editor)
        paths = []
        for _ in range(3):
            record_from(editor, 0)
            finish(editor)
            paths.append(microphone.path)
        assert len(set(paths)) == 3
        state = wait_for_graph(editor, lambda s: s["take"]["attempts"] == [1, 2, 3])
        assert state["take"]["attempt"] == 3

        trusted_click(editor, '[data-testid="sae-attempt-0-1"]')
        wait_for_graph(editor, lambda s: s["take"]["attempt"] == 1 and s["take"]["src"] == paths[0].name)
        trusted_click(editor, button_selector("play-recording"))
        wait_for_graph(editor, lambda s: s["take"]["playback"] == "playing" and s["progressMs"] > 0)
        trusted_click(editor, '[data-testid="sae-attempt-0-2"]')
        wait_for_graph(editor, lambda s: s["take"]["attempt"] == 2 and s["take"]["playback"] == "playing")
        trusted_click(editor, button_selector("play-recording"))
        trusted_click(editor, button_selector("show-recording-file"))
        wait_for_condition(lambda: revealed == [paths[1]], timeout=5.0, message="Show yours showed another attempt")

        trusted_click(editor, '[data-testid="sae-attempt-remove-0"]')
        state = wait_for_graph(editor, lambda s: s["take"]["attempts"] == [1, 3])
        assert state["take"]["attempt"] == 3
        wait_for_condition(lambda: not paths[1].exists(), timeout=5.0, message="the attempt's file is still there")
        assert paths[0].exists() and paths[2].exists()
    finally:
        editor.set_note(None)
        parent.close()


def test_compare_plays_the_selected_part_of_the_speaker_and_then_of_the_attempt(anki_mw, microphone) -> None:
    """SPEC C26, with real sound in both turns."""
    editor, parent = open_target(anki_mw, "editor_voice_recording_compare.wav", 2.0)
    try:
        activate(editor)
        set_repeat(editor, True)
        record_from(editor, 0)
        start = finish(editor)["take"]["startMs"]
        shift_drag(editor, 0.3, 0.6)
        part = wait_for_graph(editor, lambda s: s["selection"] and s["selection"]["startMs"] > 0)["selection"]
        run_js(
            editor.web,
            """
            window.__heard = [];
            const play = HTMLMediaElement.prototype.play;
            HTMLMediaElement.prototype.play = function () {
              const at = [this.src.includes('__aqe_voice_'), this.currentTime * 1000];
              const pause = () => { window.__heard.push([...at, this.currentTime * 1000]); };
              this.addEventListener('pause', pause, { once: true });
              return play.call(this);
            };
            """,
        )
        trusted_click(editor, '[data-testid="sae-compare-0"]')
        heard = wait_for_js_condition(editor.web, "window.__heard", lambda value: len(value) == 2, timeout=10.0)
        assert [mine for mine, _from, _to in heard] == [False, True]
        for (_mine, begin, end), offset in zip(heard, (0, start), strict=True):
            assert begin + offset == pytest.approx(part["startMs"], abs=30)
            # How exactly a part ends is what the audible tests hear; a slow Mac was 152 ms late, and the clip goes on.
            assert part["endMs"] - 150 < end + offset < part["endMs"] + 400
        wait_for_graph(editor, lambda s: not s["take"]["comparing"] and s["take"]["playback"] == "stopped")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_forgotten_recording_asks_and_then_ends_by_itself(anki_mw, microphone, monkeypatch) -> None:
    """SPEC C40, with minutes of 0.3 s."""
    monkeypatch.setattr(import_runtime_addon_module(".recording"), "MINUTE", 0.3)
    questions = import_runtime_addon_module(".recording_question")
    alerted: list[object] = []  # the window's button in the taskbar
    monkeypatch.setattr(questions, "QApplication", SimpleNamespace(alert=alerted.append))
    shown = lambda: questions._shown  # noqa: E731
    editor, parent = open_target(anki_mw, "editor_voice_recording_forgotten.wav", recording_reminder_again_minutes=4)
    try:
        activate(editor)
        record_from(editor, 0)
        wait_for_condition(lambda: shown() is not None, message="nothing was asked")
        assert shown().isVisible() and shown().window() is parent.window()
        assert alerted == [editor.parentWindow]
        line = shown()
        line.used.click()
        assert shown() is None and not line.isVisible() and microphone.calls == ["start"]
        wait_for_condition(lambda: shown() is not None, message="it did not ask again")
        assert microphone.calls == ["start"]
        # Nobody answers: it ends as with Stop, and the take is there.
        wait_for_graph(editor, lambda s: (s["take"] or {}).get("phase") == "ready", timeout=10.0)
        assert shown() is None and microphone.calls == ["start", "stop"] and microphone.path.is_file()
        wait_for_js_condition(editor.web, status_js(), lambda text: "stopped by itself" in str(text))

        record_from(editor, 0)
        wait_for_condition(lambda: shown() is not None, message="nothing was asked")
        shown().stop.click()
        wait_for_graph(editor, lambda s: (s["take"] or {}).get("phase") == "ready", timeout=10.0)
        assert shown() is None and microphone.calls == ["start", "stop"] * 2

        record_from(editor, 0)
        wait_for_condition(lambda: shown() is not None, message="nothing was asked")
        editor.set_note(None)
        wait_for_condition(lambda: shown() is None, message="the question outlived its recording")

        configure(anki_mw, recording_reminder=False)
        editor.set_note(basic_audio_note(anki_mw, "editor_voice_recording_forgotten.wav"))
        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        record_from(editor, 0)
        settle(2000)
        assert shown() is None and microphone.calls[-1] == "start"
    finally:
        editor.set_note(None)
        parent.close()


def test_a_recording_keeps_its_stop_when_the_sound_is_told_again_as_it_starts(anki_mw, microphone) -> None:
    """While somebody types, Anki's page may say the field once more just then: the microphone ran on without a Stop."""
    editor, parent = open_target(anki_mw, "editor_voice_recording_told_again.wav")
    try:
        activate(editor)
        record = json.dumps(button_selector("record-voice"))
        run_js(
            editor.web,
            f"(() => {{ document.querySelector({record}).click(); const {{ note }} = __snappy;"
            " const files = [document.querySelector('.sae-controls').dataset.saeSource];"
            " __snappy.receive({ type: 'source', note, ord: 0, files }); })()",
        )
        wait_for_condition(lambda: microphone.calls == ["start"], timeout=5.0)
        wait_for_graph(editor, lambda state: (state["take"] or {}).get("phase") == "recording", timeout=5.0)
        settle(300)
        run_js(editor.web, f"document.querySelector({record}).click()")
        wait_for_graph(editor, lambda state: (state["take"] or {}).get("phase") == "ready", timeout=10.0)
        assert microphone.calls == ["start", "stop"]
    finally:
        editor.set_note(None)
        parent.close()


def test_leaving_the_note_offers_to_trash_its_recordings(anki_mw, microphone) -> None:
    """SPEC C27: nothing happens without a word; the trash is Anki's own, and what a note uses stays."""
    offers = import_runtime_addon_module(".recordings_offer")
    media = anki_mw.col.media
    shown = lambda: offers._shown  # noqa: E731

    def record(editor, times: int) -> list[Path]:
        paths = []
        for _ in range(times):
            record_from(editor, 0)
            finish(editor)
            paths.append(microphone.path)
        return paths

    stem = "editor_voice_recording_left"
    editor, parent = open_target(anki_mw, f"{stem}.wav")
    try:
        activate(editor)
        first, second = record(editor, 2)
        editor.set_note(editor.note)  # the same note again
        settle()
        assert not offered(stem)

        other = basic_audio_note(anki_mw, f"{stem}.wav")
        other["Back"] = f"[sound:{second.name}]"
        anki_mw.col.update_note(other)
        editor.set_note(other)
        wait_for_condition(lambda: offered(stem), timeout=5.0, message="nothing was offered")
        assert shown().isVisible() and shown().window() is parent.window()
        assert offered(stem) == {first.name, second.name}
        assert first.exists() and second.exists()
        shown().trash.click()
        wait_for_condition(lambda: not first.exists(), timeout=5.0, message="the recording is still there")
        assert second.exists(), "a note uses this one"
        assert not offered(stem)
        assert (Path(media.dir()).parent / "media.trash" / first.name).exists()
        media.restore_trash()
        assert first.exists()

        click_graph_and_wait(editor, lambda state: state["pitchPaths"] > 0)
        [third] = record(editor, 1)
    finally:
        editor.set_note(None)
        parent.close()
    wait_for_condition(lambda: offered(stem), timeout=5.0, message="the closed window offered nothing")
    assert shown().window() is anki_mw and offered(stem) == {third.name}
    shown().keep.click()
    assert not offered(stem) and third.exists()


def test_always_moves_recordings_to_the_trash_without_asking_again(anki_mw, microphone) -> None:
    """SPEC C30."""
    from aqt.utils import closeTooltip

    offers = import_runtime_addon_module(".recordings_offer")
    config = import_runtime_addon_module(".runtime").config

    stem = "editor_voice_recording_always"

    def recorded() -> Path:
        editor, parent = open_target(anki_mw, f"{stem}.wav")
        activate(editor)
        record_from(editor, 0)
        finish(editor)
        editor.set_note(None)
        parent.close()
        assert microphone.path is not None
        return microphone.path

    try:
        first = recorded()
        wait_for_condition(lambda: offered(stem), timeout=5.0, message="nothing was offered")
        offers._shown.always.click()
        wait_for_condition(lambda: not first.exists(), timeout=5.0, message="the recording is still there")
        assert config()["recordings_after_note"] == "trash"
        second = recorded()
        wait_for_condition(lambda: not second.exists(), timeout=5.0, message="the second one is still there")
        assert not offered(stem)
        configure(anki_mw, recordings_after_note="keep")
        third = recorded()
        settle()
        assert third.exists() and not offered(stem)
    finally:
        closeTooltip()  # Anki's own, with what was moved
        settle()
        configure(anki_mw, recordings_after_note="ask")


def test_practice_with_the_keyboard_alone(anki_mw, microphone) -> None:
    """SPEC C31, C34, C35: the shortcut starts and ends a recording, then both voices play by themselves."""
    editor, parent = open_target(anki_mw, "editor_voice_recording_keys.wav", 2.0, compare_after_recording=True)
    try:
        type_into_field(editor, "mine", 1)
        press_shortcut(editor, "S")
        wait_for_graph(editor, lambda state: (state["take"] or {}).get("phase") == "recording")
        press_shortcut(editor, "S")
        take = wait_for_graph(editor, lambda s: (s["take"] or {}).get("playback") == "playing", timeout=15.0)["take"]
        assert take["comparing"]
        assert take["closeness"] > 90  # the stand-in's microphone hears the speaker
        wait_for_graph(editor, lambda s: not s["take"]["comparing"] and s["take"]["playback"] == "stopped")
        press_shortcut(editor, "L")
        wait_for_graph(editor, lambda state: state["take"]["comparing"])
        press_shortcut(editor, "L")
        wait_for_graph(editor, lambda state: not state["take"]["comparing"])
        trusted_pointer_to_selector(editor.web, '[data-testid="sae-compare-0"]', click=False)
        tip = "document.querySelector('.sae-tooltip:not([hidden])')?.textContent || ''"
        wait_for_js_condition(editor.web, tip, lambda text: "(Ctrl+Shift+L)" in text or "(⌘⇧L)" in text)
    finally:
        configure(anki_mw, compare_after_recording=False)
        editor.set_note(None)
        parent.close()


def test_a_recording_copied_into_a_field_belongs_to_the_note(anki_mw, microphone) -> None:
    """SPEC C33: it stays when the attempt is removed and the note left; Remove again takes it back out."""
    editor, parent = open_target(anki_mw, "editor_voice_recording_kept.wav")
    note = editor.note
    copy = '[data-testid="sae-attempt-copy-0"]'

    def copied_to(index: int) -> None:
        trusted_click(editor, copy)
        trusted_click(editor, f'.sae-menu [data-sae-to="{index}"]')

    try:
        activate(editor)
        record_from(editor, 0)
        finish(editor)
        take = microphone.path
        assert take is not None
        copied_to(1)
        wait_for_condition(lambda: f"[sound:{take.name}]" in note["Back"], timeout=5.0, message="not copied")
        trusted_click(editor, '[data-testid="sae-remove-copy-0"]')
        wait_for_condition(lambda: take.name not in note["Back"], timeout=5.0, message="not taken out again")
        assert take.exists()
        wait_for_graph(editor, lambda state: (state["take"] or {}).get("phase") == "ready")
        copied_to(0)
        wait_for_condition(lambda: f"[sound:{take.name}]" in note["Front"], timeout=5.0, message="not beside its own")
        trusted_click(editor, '[data-testid="sae-attempt-remove-0"]')
        wait_for_graph(editor, lambda state: state["take"] is None)
        settle()
        assert take.exists(), "the note uses it"
    finally:
        editor.set_note(None)
        parent.close()
    settle()
    assert not offered("editor_voice_recording_kept") and take.exists()
