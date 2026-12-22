"""Voice recording without a microphone: names, WAV files, and one recording at a time (F-REC-02)."""

from __future__ import annotations

import array
import wave
from collections.abc import Callable
from pathlib import Path

import pytest

from addon.snappy_audio_editor import recording
from addon.snappy_audio_editor.recording import Format, Recording, take_name, write_wav


@pytest.mark.parametrize(
    ("source", "stem"),
    [
        ("forvo_Vertrag.ogg", "forvo_Vertrag"),
        ("Straße & mehr.mp3", "Stra_e_mehr"),
        ("音声.mp3", "recording"),
        ("a" * 60 + ".wav", "a" * 48),
    ],
)
def test_a_take_is_named_after_its_clip(source: str, stem: str) -> None:
    assert take_name(source, now_ns=42) == f"{stem}__aqe_voice_42.wav"


def _read(path: Path) -> tuple[int, int, int, list[int]]:
    with wave.open(str(path)) as wav:
        samples = array.array("h", wav.readframes(wav.getnframes()))
        return wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), list(samples)


def test_the_first_300_ms_are_not_part_of_the_take(tmp_path: Path) -> None:
    samples = array.array("h", range(1000))
    write_wav(tmp_path / "take.wav", samples.tobytes(), Format(rate=1000, channels=2, sample_bytes=2, is_float=False))
    assert _read(tmp_path / "take.wav") == (1000, 2, 2, list(range(600, 1000)))


def test_float_samples_become_16_bit_ones(tmp_path: Path) -> None:
    samples = array.array("f", [0.9] * 3 + [0.0, 1.0, -1.0, 0.5, 7.0, -7.0] * 3000)
    write_wav(tmp_path / "take.wav", samples.tobytes(), Format(rate=10, channels=1, sample_bytes=4, is_float=True))
    assert _read(tmp_path / "take.wav") == (10, 1, 2, [0, 32767, -32767, 16383, 32767, -32767] * 3000)


class FakeRecorder:
    def __init__(self, fails: str | None = None) -> None:
        self.calls: list[str] = []
        self.fails = fails
        self.done: Callable[[str | None], None] = lambda _error: None

    def start(self) -> None:
        self.calls.append("start")
        if self.fails:
            raise recording.RecordingError(self.fails)

    def stop(self, done: Callable[[str | None], None]) -> None:
        self.calls.append("stop")
        self.done = done

    def cancel(self) -> None:
        self.calls.append("cancel")


class FakeTimer:
    def __init__(self) -> None:
        self.running = False

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False


@pytest.fixture(autouse=True)
def _no_recording_left() -> object:
    yield
    recording.shutdown()


def _start(tmp_path: Path, wanted: Callable[[], bool] = lambda: True) -> tuple[Recording, FakeRecorder, FakeTimer]:
    recorder, timer = FakeRecorder(), FakeTimer()
    return Recording(tmp_path / "take.wav", recorder, timer, wanted), recorder, timer


def test_a_recording_is_the_only_one_until_its_file_is_there(tmp_path: Path) -> None:
    take, recorder, timer = _start(tmp_path)
    assert recording.active() is take and timer.running
    heard: list[str | None] = []
    take.stop(heard.append)
    take.stop(heard.append)  # a second press while it stops
    assert recorder.calls == ["start", "stop"] and recording.active() is take and heard == []
    recorder.done(None)
    assert heard == [None] and recording.active() is None and not timer.running


def test_a_recorder_that_does_not_start_leaves_none_behind(tmp_path: Path) -> None:
    timer = FakeTimer()
    with pytest.raises(recording.RecordingError, match="no microphone"):
        Recording(tmp_path / "take.wav", FakeRecorder(fails="no microphone"), timer, lambda: True)
    assert recording.active() is None and not timer.running


def test_a_cancelled_recording_leaves_no_file_and_says_nothing(tmp_path: Path) -> None:
    take, recorder, timer = _start(tmp_path)
    heard: list[str | None] = []
    take.stop(heard.append)
    take.cancel()
    (tmp_path / "take.wav").write_bytes(b"written meanwhile")
    recorder.done(None)
    assert heard == [] and not (tmp_path / "take.wav").exists()
    assert recorder.calls == ["start", "stop", "cancel"] and recording.active() is None and not timer.running


def test_a_recording_whose_editor_went_away_ends_by_itself(tmp_path: Path) -> None:
    open_ = [True]
    take, recorder, _timer = _start(tmp_path, lambda: open_[0])
    take.watch()
    assert recording.active() is take
    open_[0] = False
    take.watch()
    assert recorder.calls == ["start", "cancel"] and recording.active() is None


def test_anki_closing_ends_the_recording(tmp_path: Path) -> None:
    _take, recorder, _timer = _start(tmp_path)
    recording.shutdown()
    recording.shutdown()
    assert recorder.calls == ["start", "cancel"] and recording.active() is None


def test_cancelling_a_finished_take_takes_its_file_away(tmp_path: Path) -> None:
    take, recorder, _timer = _start(tmp_path)
    take.stop(lambda _error: None)
    (tmp_path / "take.wav").write_bytes(b"take")
    recorder.done(None)
    take.cancel()
    assert not (tmp_path / "take.wav").exists() and "cancel" not in recorder.calls
