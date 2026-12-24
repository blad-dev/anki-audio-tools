"""Voice recording without a microphone: names, WAV files, and one recording at a time (F-REC-02)."""

from __future__ import annotations

import array
import wave
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from addon.snappy_audio_editor import recording
from addon.snappy_audio_editor.recording import Format, Patience, Recording, Reminder, take_name, write_wav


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
        self.peak: float | None = None
        self.gone = False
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

    def level(self) -> float | None:
        return self.peak

    def lost(self) -> bool:
        return self.gone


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


@pytest.mark.parametrize(
    ("samples", "kind", "peak"),
    [([0, 8192, -16384], "h", 0.5), ([0, 1 << 29], "i", 0.25), ([0.0, -0.75, 0.5], "f", 0.75), ([3.0], "f", 1.0)],
)
def test_the_loudest_sample_of_each_format(samples: list[float], kind: str, peak: float) -> None:
    sound = array.array(kind, samples).tobytes()  # type: ignore[arg-type]
    fmt = Format(rate=48000, channels=1, sample_bytes=2 if kind == "h" else 4, is_float=kind == "f")
    assert recording.loudest(sound + b"\0", fmt) == peak, "half a sample at the end is not one"
    assert recording.loudest(b"", fmt) is None
    assert recording.loudest(b"\0\0\0", fmt._replace(sample_bytes=3, is_float=False)) is None


@pytest.mark.parametrize(("peak", "shown"), [(1.0, 1.0), (0.1, 0.667), (0.001, 0.0), (0.0, 0.0)])
def test_the_level_shown_is_in_decibels(peak: float, shown: float) -> None:
    assert recording.level_shown(peak) == shown


def test_the_page_hears_how_loud_it_is_until_stop(tmp_path: Path) -> None:
    recorder, timer, heard = FakeRecorder(), FakeTimer(), list[float]()
    running = Recording(tmp_path / "take.wav", recorder, timer, lambda: True, heard.append)
    running.watch()
    recorder.peak = 1.0
    running.watch()
    running.stop(lambda _error: None)
    running.watch()
    assert heard == [1.0]


def test_on_apple_silicon_the_level_comes_from_the_growing_file(tmp_path: Path) -> None:
    path = tmp_path / "take.wav"
    mac = recording.MacRecorder(path, None)
    assert mac.level() is None, "there is no file yet"
    fmt = b"fmt " + (16).to_bytes(4, "little") + b"\1\0\1\0" + bytes(8) + b"\2\0\x10\0"
    head = b"RIFF\0\0\0\0WAVE" + fmt + b"FLLR"
    path.write_bytes(head.ljust(4096, b"\xff"))
    assert mac.level() is None, "and no sound in it"
    with path.open("ab") as file:
        file.write(array.array("h", [0, 16384] * 100).tobytes())
    assert mac.level() == 0.5
    with path.open("ab") as file:
        file.write(array.array("h", [0, -8192] * 100).tobytes())
    assert mac.level() == 0.25, "only what is new"
    assert mac.level() is None


class Asked:
    """What a Reminder does, with its times in minutes: 5, 5 and 10."""

    def __init__(self) -> None:
        self.did: list[str] = []
        self.reminder = Reminder(
            Patience(5, 5, 10), 0, lambda: self.did.append("ask"), lambda: self.did.append("stop"), self.gone
        )

    def gone(self) -> None:
        self.did.append("gone")

    def at(self, *minutes: float) -> list[str]:
        for minute in minutes:
            self.reminder.tick(minute)
        done, self.did[:] = list(self.did), []
        return done


def test_a_long_recording_is_asked_about_and_ends_without_an_answer() -> None:
    asked = Asked()
    assert asked.at(0, 4.9) == []
    assert asked.at(5, 5.1, 9.9) == ["ask"]
    assert asked.at(10, 10.1, 30) == ["gone", "stop"]


def test_who_still_uses_it_is_asked_again_later() -> None:
    asked = Asked()
    asked.at(5)
    asked.reminder.still_used(7)
    assert asked.at(16.9) == ["gone"]
    assert asked.at(17, 21.9) == ["ask"]
    assert asked.at(22) == ["gone", "stop"]


def test_nothing_is_asked_once_the_recording_is_over(tmp_path: Path) -> None:
    asked, recorder, timer = Asked(), FakeRecorder(), FakeTimer()
    now = [0.0]
    recording = Recording(
        tmp_path / "take.wav", recorder, timer, lambda: True, reminder=asked.reminder, clock=lambda: now[0]
    )
    now[0] = 5
    recording.watch()
    assert asked.did == ["ask"]
    recording.stop(lambda _error: None)
    now[0] = 30
    recording.watch()
    assert asked.did == ["ask", "gone"]


def test_a_cancelled_recording_takes_its_question_away(tmp_path: Path) -> None:
    asked = Asked()
    recording = Recording(tmp_path / "take.wav", FakeRecorder(), FakeTimer(), lambda: True, reminder=asked.reminder)
    assert asked.at(5) == ["ask"]
    recording.cancel()
    assert asked.did == ["gone"] and asked.at(5, 30) == ["gone"]


@pytest.mark.parametrize("unusable", [None, True, "7", float("nan")])
def test_an_unusable_time_of_the_reminder_is_its_default(unusable: object) -> None:
    config = {
        "recording_reminder_minutes": unusable,
        "recording_stop_minutes": 0,
        "recording_reminder_again_minutes": 7,
    }
    assert recording.patience(config) == Patience(300, 60, 420)


def test_a_microphone_that_goes_away_is_told_at_once_and_only_once(tmp_path: Path) -> None:
    recorder, told = FakeRecorder(), list[str]()
    running = Recording(tmp_path / "take.wav", recorder, FakeTimer(), lambda: True, lost=lambda: told.append("lost"))
    running.watch()
    assert told == []
    recorder.gone = True
    running.watch()
    running.watch()
    assert told == ["lost"]


def test_the_length_of_a_take_is_read_from_its_file(tmp_path: Path) -> None:
    samples = array.array("h", [0] * 2 * 1300)
    write_wav(tmp_path / "take.wav", samples.tobytes(), Format(rate=1000, channels=2, sample_bytes=2, is_float=False))
    assert recording.length_ms(tmp_path / "take.wav") == 1000
    (tmp_path / "noise.wav").write_bytes(b"no sound")
    assert recording.length_ms(tmp_path / "noise.wav") == 0
    assert recording.length_ms(tmp_path / "missing.wav") == 0


class GoneDevice:
    """What Qt 6.9 leaves of the device once the sound server is gone."""

    def readAll(self) -> object:  # noqa: N802
        raise RuntimeError("wrapped C/C++ object of type QIODevice has been deleted")


def _qt_recorder(path: Path, device: object, state: str, error: str) -> recording.QtRecorder:
    multimedia = pytest.importorskip("PyQt6.QtMultimedia")
    made: Any = recording.QtRecorder.__new__(recording.QtRecorder)
    made._path, made._device, made._padding = path, device, None
    made._sound, made._measured, made._quiet = bytearray(b"\x01\x00" * 2000), 0, 0
    made._format = Format(rate=1000, channels=1, sample_bytes=2, is_float=False)
    made._source = SimpleNamespace(
        state=lambda: getattr(multimedia.QAudio.State, state),
        error=lambda: getattr(multimedia.QAudio.Error, error),
        stop=lambda: None,
    )
    return made


def test_what_a_dead_sound_server_delivered_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import aqt

    def at_once(work: Callable[[], object], done: Callable[[object], None], **_more: object) -> None:
        work()
        done(SimpleNamespace(exception=lambda: None))

    monkeypatch.setattr(aqt, "mw", SimpleNamespace(taskman=SimpleNamespace(run_in_background=at_once)))
    recorder, heard = _qt_recorder(tmp_path / "take.wav", GoneDevice(), "StoppedState", "FatalError"), []
    assert recorder.lost()
    recorder._end(heard.append)
    assert heard == [None] and recording.length_ms(tmp_path / "take.wav") == 1700


def test_a_microphone_that_delivers_nothing_for_two_seconds_is_gone(tmp_path: Path) -> None:
    """Qt 6.12 calls it active for ever. Before its first sound it has all the time: a headset takes a while."""
    recorder: Any = _qt_recorder(tmp_path / "take.wav", object(), "ActiveState", "NoError")
    looks = 2000 // recording.WATCH_MS

    told: list[str] = []
    recorder._source.start = lambda: SimpleNamespace(readyRead=SimpleNamespace(connect=lambda _read: None))
    recorder._sound = bytearray()
    running = Recording(recorder._path, recorder, FakeTimer(), lambda: True, lost=lambda: told.append("lost"))

    def look(times: int, new: bytes = b"") -> bool:
        for _ in range(times):
            recorder._sound += new
            running.watch()
        return bool(told)

    assert not look(3 * looks)
    assert not look(3 * looks, b"\x01\x00")
    assert not look(looks)
    assert look(3)


def test_what_apples_recorder_wrote_before_it_failed_is_kept(tmp_path: Path) -> None:
    path, heard = tmp_path / "take.wav", []
    recorder = recording.MacRecorder(path, SimpleNamespace(end_wav_record=lambda: None))
    recorder._failed("The device went away.")
    recorder.stop(heard.append)
    write_wav(path, b"\x01\x00" * 2000, Format(rate=1000, channels=1, sample_bytes=2, is_float=False))
    recorder.stop(heard.append)
    assert heard == ["The device went away.", None]
