"""Recording the user's voice over a graph (F-REC-01..03, F-TB-21..24, F-GRA-02).

Ported from the original's e2e/test_editor_voice_recording_comparison_workflow.py, with real speech instead of tones.
The microphone is a stand-in that hands over a prepared clip; the tests after the first are this version's own.
"""

from __future__ import annotations

import json
import shutil
import time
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
        self.gone = False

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

    def lost(self) -> bool:
        return self.gone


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


def test_a_recording_the_page_knows_nothing_of_ends(anki_mw, microphone) -> None:
    """On a slow computer a Stop pressed before could end it on the page alone. It ran on, and nothing could stop it."""
    editor, parent = open_target(anki_mw, "editor_voice_recording_unknown.wav")
    try:
        name = "document.querySelector('.sae-controls').dataset.saeSource"
        command = f"{{ cmd: 'record', note: __snappy.note, ord: 0, file: 0, settings: {{}}, name: {name} }}"
        run_js(editor.web, f"pycmd('snappy:' + JSON.stringify({command}))")
        wait_for_condition(lambda: microphone.calls == ["start", "cancel"], timeout=5.0, message="it runs on")
        assert import_runtime_addon_module(".recording").active() is None
        record_from(editor, 0)
        assert microphone.calls == ["start", "cancel", "start"]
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
        state = wait_for_graph(other, lambda s: s["status"].startswith("A recording is running in another window."))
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


def test_a_take_whose_pitch_cannot_be_found_is_kept_all_the_same(anki_mw, microphone, monkeypatch) -> None:
    """The engine crashed, say: what the user said is there, to hear and to share, without a line."""
    from PyQt6.QtCore import QTimer

    client = import_runtime_addon_module(".runtime").client()
    request = client.request
    editor, parent = open_target(anki_mw, "editor_voice_recording_no_pitch.wav")

    def fails(method, params, callback, **more):
        if method != "analyze" or "__aqe_voice_" not in params["path"]:
            return request(method, params, callback=callback, **more)
        reply = {"error": {"code": "AQE-GRAPH-001", "message": "The engine stopped."}}
        QTimer.singleShot(0, lambda: callback(reply))
        return 0

    try:
        record_from(editor, 0)
        monkeypatch.setattr(client, "request", fails)
        trusted_click(editor, button_selector("record-voice"))
        state = wait_for_graph(editor, lambda s: s["statusKind"] == "error", timeout=10.0)
        assert state["status"] == "AQE-RECORDING-001: The engine stopped."
        assert state["take"]["phase"] == "ready" and state["take"]["attempts"] == [1]
        assert enabled(editor) == list(RECORDING)
        assert microphone.path is not None and microphone.path.exists()
    finally:
        editor.set_note(None)
        parent.close()


def test_a_microphone_that_goes_away_ends_the_recording_with_a_word(anki_mw, microphone) -> None:
    editor, parent = open_target(anki_mw, "editor_voice_recording_unplugged.wav")
    try:
        record_from(editor, 0)
        microphone.gone = True
        state = wait_for_graph(editor, lambda s: (s["take"] or {}).get("phase") == "ready", timeout=10.0)
        assert microphone.calls == ["start", "stop"]
        text = "The microphone stopped by itself. What it recorded until then is kept."
        assert wait_for_graph(editor, lambda s: s["status"] == text, timeout=5.0)["take"]["attempts"] == [1] and state
    finally:
        editor.set_note(None)
        parent.close()


def test_a_silent_take_says_why_it_has_no_line(anki_mw, microphone) -> None:
    ffmpeg_convert(SPEECH, microphone.voice, "-af", "volume=0,atrim=end=1", "-ac", "1")
    editor, parent = open_target(anki_mw, "editor_voice_recording_silent.wav")
    try:
        record_from(editor, 0)
        state = finish(editor)
        assert state["status"] == "No voice was heard. Check the microphone."
    finally:
        editor.set_note(None)
        parent.close()


def test_record_in_a_second_window_says_where_the_microphone_is(anki_mw, microphone) -> None:
    one, first = open_target(anki_mw, "editor_voice_recording_window_one.wav")
    two, second = open_target(anki_mw, "editor_voice_recording_window_two.wav")
    try:
        run_js(one.web, f"document.querySelector({json.dumps(button_selector('record-voice'))}).click()")
        wait_for_graph(one, lambda s: (s["take"] or {}).get("phase") == "recording", timeout=10.0)
        run_js(two.web, f"document.querySelector({json.dumps(button_selector('record-voice'))}).click()")
        text = "A recording is running in another window. Stop it there first."
        wait_for_graph(two, lambda s: s["status"] == text, timeout=5.0)
    finally:
        for editor, parent in ((one, first), (two, second)):
            editor.set_note(None)
            parent.close()


def test_recording_is_said_only_once_the_words_count(anki_mw, microphone) -> None:
    """The first 0.3 s are left out of the take: who is told "Recording..." then would lose the first sound."""
    editor, parent = open_target(anki_mw, "editor_voice_recording_lead_in.wav")
    started: list[float] = []
    start = microphone.start
    microphone.start = lambda: (started.append(time.monotonic()), start())  # type: ignore[method-assign]
    said = import_runtime_addon_module(".editor_graph")
    send, told = said.send, []

    def spy(editor, event) -> None:
        if event.get("state") == "recording" and "level" not in event:
            told.append(time.monotonic())
        send(editor, event)

    said.send = spy
    try:
        record_from(editor, 0)
        assert told[0] - started[0] >= 0.29
        finish(editor)
    finally:
        said.send = send
        editor.set_note(None)
        parent.close()


def test_a_window_closed_as_the_recording_starts_is_no_error(anki_mw, microphone) -> None:
    """The word that it records comes 0.3 s later; pytest-qt fails the test for an error in the event loop."""
    from PyQt6.QtTest import QTest

    editor, parent = open_target(anki_mw, "editor_voice_recording_closed.wav")
    run_js(editor.web, f"document.querySelector({button_selector('record-voice')!r}).click()")
    wait_for_condition(lambda: microphone.calls == ["start"], timeout=10.0)
    editor.set_note(None)
    editor.cleanup()
    parent.close()
    QTest.qWait(600)


def test_a_sound_replaced_a_moment_ago_is_not_recorded_against_the_old_graph(anki_mw, microphone) -> None:
    editor, parent = open_target(anki_mw, "editor_voice_recording_old.wav")
    media = Path(anki_mw.col.media.dir())
    shutil.copy2(media / "editor_voice_recording_old.wav", media / "editor_voice_recording_new.wav")
    try:
        type_into_field(editor, "[sound:editor_voice_recording_new.wav]")
        trusted_click(editor, button_selector("record-voice"))
        wait_for_graph(editor, lambda s: s["statusKind"] == "error", timeout=5.0)
        assert microphone.calls == []
        assert wait_for_js(editor.web, f"document.querySelector({button_selector('record-voice')!r}).disabled") is False
    finally:
        editor.set_note(None)
        parent.close()


def _browser_with_two(anki_mw, name: str):
    import aqt
    from PyQt6.QtTest import QTest

    ffmpeg_convert(SPEECH, Path(anki_mw.col.media.dir()) / name, "-af", "asetpts=N/SR/TB,atrim=end=1")
    notes = [basic_audio_note(anki_mw, name) for _ in range(2)]
    query = " or ".join(f"nid:{note.id}" for note in notes)
    browser = aqt.dialogs.open("Browser", anki_mw, search=(query,))
    card = notes[0].cards()[0].id
    QTest.qWait(500)
    browser.table.select_single_card(card)
    ready = f"!!document.querySelector({button_selector('record-voice')!r})"
    wait_for_condition(lambda: browser.editor.note is not None, timeout=10.0)
    wait_for_js_condition(browser.editor.web, ready, bool, timeout=10.0)
    return browser, card


def _there_and_back(browser, card: int) -> None:
    """Several cards selected: the editor has no note. Then the same card again."""
    from PyQt6.QtTest import QTest

    browser.table.select_all()
    wait_for_condition(lambda: browser.editor.note is None, timeout=5.0)
    QTest.qWait(1000)  # what came to an end meanwhile found nobody
    browser.table.select_single_card(card)
    wait_for_condition(lambda: browser.editor.note is not None, timeout=5.0)


def _free(editor) -> None:
    session_of = import_runtime_addon_module(".editor_session").session_of
    wait_for_condition(lambda: not session_of(editor).busy, timeout=5.0)
    slower = f"document.querySelector({button_selector('slower')!r})?.disabled"
    wait_for_js_condition(editor.web, slower, lambda disabled: disabled is False, timeout=5.0)


def test_several_cards_selected_during_a_recording_lock_nothing(anki_mw, microphone) -> None:
    import aqt

    configure(anki_mw, visible_editor_buttons=PANEL)
    browser, card = _browser_with_two(anki_mw, "editor_voice_recording_gap.wav")
    try:
        editor = browser.editor
        click_graph_and_wait(editor)
        run_js(editor.web, f"document.querySelector({button_selector('record-voice')!r}).click()")
        wait_for_graph(editor, lambda s: (s["take"] or {}).get("phase") == "recording", timeout=10.0)
        _there_and_back(browser, card)
        _free(editor)
        assert microphone.calls == ["start", "cancel"]
        status = "document.querySelector('.sae-status')?.textContent"
        ended = "The note was loaded again, and that ended the recording."
        wait_for_js_condition(editor.web, status, lambda text: text == ended, timeout=5.0)
    finally:
        browser.close()
        wait_for_condition(lambda: aqt.dialogs._dialogs["Browser"][1] is None, timeout=5.0)


def test_several_cards_selected_during_an_edit_lock_nothing(anki_mw, monkeypatch) -> None:
    import aqt
    from PyQt6.QtCore import QTimer

    configure(anki_mw, visible_editor_buttons=PANEL)
    client = import_runtime_addon_module(".runtime").client()
    request = client.request

    def late(method, params, callback, **more):
        """The result comes while several cards are selected."""
        return request(method, params, callback=lambda reply: QTimer.singleShot(500, lambda: callback(reply)), **more)

    monkeypatch.setattr(client, "request", late)
    browser, card = _browser_with_two(anki_mw, "editor_edit_gap.wav")
    try:
        run_js(browser.editor.web, f"document.querySelector({button_selector('slower')!r}).click()")
        session_of = import_runtime_addon_module(".editor_session").session_of
        wait_for_condition(lambda: session_of(browser.editor).busy, timeout=5.0)
        _there_and_back(browser, card)
        _free(browser.editor)
    finally:
        browser.close()
        wait_for_condition(lambda: aqt.dialogs._dialogs["Browser"][1] is None, timeout=5.0)


def _quit_and_keep_anki_open(anki_mw, monkeypatch) -> None:
    """Anki tells the add-ons that it closes, and then a window asks and the user cancels."""
    monkeypatch.setattr(anki_mw, "unloadCollection", lambda _done: None)
    anki_mw.unloadProfile(lambda: None)


def test_quitting_that_is_cancelled_leaves_no_recording_locked(anki_mw, microphone, monkeypatch) -> None:
    editor, parent = open_target(anki_mw, "editor_voice_recording_quit.wav")
    try:
        record_from(editor, 0)
        _quit_and_keep_anki_open(anki_mw, monkeypatch)
        _free(editor)
        assert microphone.calls == ["start", "cancel"]
        record_from(editor, 0)
        assert finish(editor)["take"]["phase"] == "ready"
    finally:
        editor.set_note(None)
        parent.close()


@pytest.mark.parametrize("command", ["slower", "graph"])
def test_quitting_that_is_cancelled_leaves_no_work_locked(anki_mw, monkeypatch, command) -> None:
    configure(anki_mw, visible_editor_buttons=PANEL)
    name = f"editor_quit_{command}.wav"
    ffmpeg_convert(SPEECH, Path(anki_mw.col.media.dir()) / name, "-af", "asetpts=N/SR/TB,atrim=end=1")
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, name))
    client = import_runtime_addon_module(".runtime").client()
    try:
        there = f"!!document.querySelector({button_selector('slower')!r})"
        wait_for_js_condition(editor.web, there, bool, timeout=10.0)
        with monkeypatch.context() as held:
            asked: list[str] = []
            held.setattr(client, "request", lambda method, _params, **_more: asked.append(method) or 1)
            run_js(editor.web, f"document.querySelector({button_selector(command)!r}).click()")
            wait_for_condition(lambda: bool(asked), timeout=5.0)
            _quit_and_keep_anki_open(anki_mw, held)
        _free(editor)
        click_graph_and_wait(editor)
    finally:
        editor.set_note(None)
        parent.close()


def test_quitting_that_is_cancelled_goes_on_with_the_engines_download(anki_mw, monkeypatch) -> None:
    runtime = import_runtime_addon_module(".runtime")
    setup = import_runtime_addon_module(".engine_setup").EngineSetup
    fetching: list[object] = []

    def fetch(self) -> None:
        fetching.append(self)
        self._closing.wait()
        fetching.remove(self)

    try:
        with monkeypatch.context() as missing:
            missing.setattr(setup, "_fetch", fetch)
            missing.setattr(runtime, "engine_path", lambda: Path("/nowhere/snappy-engine"))
            missing.setattr(runtime, "_engine_setup", None)
            runtime._start_engine()
            wait_for_condition(lambda: len(fetching) == 1, timeout=5.0)
            first = fetching[0]
            _quit_and_keep_anki_open(anki_mw, missing)
            wait_for_condition(lambda: len(fetching) == 1 and fetching[0] is not first, timeout=10.0)
            fetching[0].close()
    finally:
        runtime.shutdown()  # an engine that was looked for there; the next one is the real one
        runtime._on_engine_note("")


def test_a_note_loaded_again_goes_on_also_after_an_edit_and_in_a_new_window(anki_mw, microphone) -> None:
    """In a window just opened the note comes before the page starts to load, which is no reason to begin anew."""
    configure(anki_mw, visible_editor_buttons=PANEL)
    sessions = import_runtime_addon_module(".editor_session").SESSIONS
    editor, parent = open_target(anki_mw, "editor_voice_recording_again.wav")
    try:
        first = sessions[editor]
        editor.set_note(anki_mw.col.get_note(editor.note.id))
        assert sessions[editor] is first
        trusted_click(editor, button_selector("slower"))
        wait_for_condition(lambda: not first.busy and "again.wav" not in editor.note.fields[0], timeout=10.0)
        stored = lambda: anki_mw.col.get_note(editor.note.id).fields == editor.note.fields  # noqa: E731
        wait_for_condition(lambda: stored() and not any(first.unseen.values()), timeout=5.0)
        editor.set_note(anki_mw.col.get_note(editor.note.id))
        assert sessions[editor] is first
        _free(editor)
    finally:
        editor.set_note(None)
        parent.close()


def test_a_change_of_the_note_from_elsewhere_ends_no_recording(anki_mw, microphone) -> None:
    """A tag, a trigger's result or another window's edit: Anki loads the note again, and the user goes on speaking."""
    import aqt
    from aqt.operations.tag import add_tags_to_notes

    configure(anki_mw, visible_editor_buttons=PANEL)
    name = "editor_voice_recording_note_changed.wav"
    ffmpeg_convert(SPEECH, Path(anki_mw.col.media.dir()) / name)
    note = basic_audio_note(anki_mw, name)
    browser = aqt.dialogs.open("Browser", anki_mw, search=(f"nid:{note.id}",))
    recording_now = lambda state: (state["take"] or {}).get("phase") == "recording"  # noqa: E731

    def change(tag: str) -> None:
        done: list[bool] = []
        operation = add_tags_to_notes(parent=anki_mw, note_ids=[note.id], space_separated_tags=tag)
        operation.success(lambda _out: done.append(True))
        # As Anki's browser does. Its page stores each note 600 ms after loading it, over a tag that comes just then.
        browser.editor.call_after_note_saved(operation.run_in_background)
        wait_for_condition(lambda: bool(done), timeout=10.0)
        settle()

    try:
        wait_for_condition(lambda: browser.table.len() == 1, timeout=10.0)
        browser.table.select_all()
        wait_for_condition(lambda: browser.editor.note is not None, timeout=10.0)
        editor = browser.editor
        click_graph_and_wait(editor)
        record = json.dumps(button_selector("record-voice"))
        press = lambda: run_js(editor.web, f"document.querySelector({record}).click()")  # noqa: E731
        press()
        wait_for_graph(editor, recording_now, timeout=5.0)
        press()
        wait_for_graph(editor, lambda state: state["take"]["phase"] == "ready", timeout=10.0)
        change("one")
        assert wait_for_graph(editor, lambda state: state["take"]["attempts"] == [1], timeout=5.0)["active"]
        press()
        wait_for_graph(editor, recording_now, timeout=5.0)
        change("two")
        assert microphone.calls == ["start", "stop", "start"]
        wait_for_graph(editor, recording_now, timeout=5.0)
        press()
        wait_for_graph(editor, lambda state: state["take"]["attempts"] == [1, 2], timeout=10.0)
        assert editor.note.tags == ["one", "two"]
    finally:
        browser.close()
        wait_for_condition(lambda: aqt.dialogs._dialogs["Browser"][1] is None, timeout=10.0)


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


def test_a_recording_that_is_still_read_goes_to_the_trash_a_moment_later(anki_mw, microphone, monkeypatch) -> None:
    """SPEC C24, C27: Windows moves no file that Anki's media server still sends to the page."""
    from anki.errors import BackendIOError
    from aqt.utils import closeTooltip

    offers = import_runtime_addon_module(".recordings_offer")
    media = anki_mw.col.media
    trash_files, held = media.trash_files, []

    def still_read(names: list[str]) -> None:
        if len(held) < 2:
            held.append(names)
            raise BackendIOError("still read", None, None, None)
        trash_files(names)

    monkeypatch.setattr(media, "trash_files", still_read)
    stem = "editor_voice_recording_held"
    editor, parent = open_target(anki_mw, f"{stem}.wav")
    try:
        activate(editor)
        record_from(editor, 0)
        finish(editor)
        first = microphone.path
        trusted_click(editor, '[data-testid="sae-attempt-remove-0"]')
        wait_for_condition(lambda: not first.exists(), timeout=5.0, message="the attempt taken away is still there")
        assert len(held) == 2

        record_from(editor, 0)
        finish(editor)
        second = microphone.path
        held.clear()
        editor.set_note(None)
    finally:
        parent.close()
    try:
        wait_for_condition(lambda: offered(stem), timeout=5.0, message="nothing was offered")
        offers._shown.trash.click()
        wait_for_condition(lambda: not second.exists(), timeout=5.0, message="the recording is still there")
        assert len(held) == 2
    finally:
        settle()  # Anki's own line, with what was moved, comes after the file has gone
        closeTooltip()
        settle()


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
