"""Recording the user's voice over a graph (F-REC-01..03, F-TB-21..24, F-GRA-02).

Ported from the original's e2e/test_editor_voice_recording_comparison_workflow.py, with real speech instead of tones.
The microphone is a stand-in that hands over a prepared clip; the tests after the first are this version's own.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, open_real_graph_editor, wait_for_graph
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import run_js, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import trusted_click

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


@pytest.fixture
def microphone(anki_mw, tmp_path, monkeypatch) -> Microphone:
    ffmpeg_convert(SPEECH, tmp_path / "voice.wav", "-af", "atrim=start=0.4:duration=1.6,asetpts=N/SR/TB", "-ac", "1")
    fake = Microphone(tmp_path / "voice.wav")
    monkeypatch.setattr(import_runtime_addon_module(".recording"), "new_recorder", fake)
    return fake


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
        assert abs(ready["take"]["endMs"] - 2500) <= 30 and ready["durationMs"] == ready["take"]["endMs"]
        assert ready["targetDurationMs"] == target_ms and ready["cursorMs"] == 900 and ready["status"] == ""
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
