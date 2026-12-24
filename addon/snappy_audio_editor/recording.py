"""Recording the user's voice to a WAV file (F-REC-02): with Qt, or with Anki's own recorder on Apple silicon.

``start`` begins the one recording the whole app may have; everything here runs on the main thread except writing the
file. Qt is imported on first use: the rest is unit tested without it.
"""

from __future__ import annotations

import array
import contextlib
import ctypes
import importlib
import logging
import math
import platform
import re
import sys
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple, Protocol, cast

from .errors import AudioEditorError

log = logging.getLogger(__name__)

LEAD_IN_S = 0.3  # left out of the take: the click on Record, and the noise devices make as they start
PADDING_MS = 500  # goes on after Stop, so that the last word is whole
DEAF_MS = 2000  # without a new sample: the microphone is gone, though Qt 6.12 does not say so
WATCH_MS = 60  # and how often the page learns how loud the microphone is
QUIETEST_DB = -60
MAC_HEAD, MAC_TAIL = 4096, 16384  # bytes: Apple puts filler before the sound, up to the first of them
WAV_FLOAT = 3
FLOATS_AT_ONCE = 4096  # converted without letting the main thread run

MINUTE = 60.0  # seconds
REMIND = "recording_reminder"
# The settings of a Patience, in minutes: lowest, highest and default.
PATIENCE = {
    "recording_reminder_minutes": (1.0, 120.0, 5.0),
    "recording_stop_minutes": (1.0, 120.0, 5.0),
    "recording_reminder_again_minutes": (1.0, 120.0, 10.0),
}

Done = Callable[[str | None], None]  # gets why the recording failed, or None


class RecordingError(AudioEditorError):
    """The recording could not start; the text is for the user."""


class Format(NamedTuple):
    rate: int
    channels: int
    sample_bytes: int
    is_float: bool


class Recorder(Protocol):
    """Writes what the microphone hears to the path it was made with."""

    def start(self) -> None: ...
    def stop(self, done: Done) -> None: ...
    def cancel(self) -> None: ...
    def level(self) -> float | None:
        """The loudest sample since the last call, 0 to 1; None without a new one, or when nobody can tell."""

    def lost(self) -> bool:  # the microphone went away by itself; what it delivered until then can still be written
        ...


class Patience(NamedTuple):
    """Seconds until a recording is asked about, then until it ends without an answer; and after an answer."""

    ask: float
    stop: float
    again: float


class Reminder:
    """Asks whether a long recording is still wanted, and ends it when nobody answers (SPEC C40)."""

    def __init__(
        self,
        patience: Patience,
        now: float,
        ask: Callable[[], None],
        stop: Callable[[], None],
        gone: Callable[[], None],
    ) -> None:
        self._patience = patience
        self._ask, self._stop, self._gone = ask, stop, gone
        self._due = now + patience.ask
        self._asking = False

    def tick(self, now: float) -> None:
        if now < self._due:
            return
        if self._asking:
            self.end()
            self._stop()
        else:
            self._asking, self._due = True, now + self._patience.stop
            self._ask()

    def still_used(self, now: float) -> None:
        self._close()
        self._due = now + self._patience.again

    def end(self) -> None:
        """The recording is over, or about to be."""
        self._close()
        self._due = math.inf

    def _close(self) -> None:
        if self._asking:
            self._asking = False
            self._gone()


class Timer(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...


def take_name(filename: str, now_ns: int | None = None) -> str:
    """The media file of a new take on ``filename``'s graph."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).stem).strip("._") or "recording"
    return f"{stem[:48]}__aqe_voice_{time.time_ns() if now_ns is None else now_ns}.wav"


def write_wav(path: Path, sound: bytes | bytearray, fmt: Format) -> None:
    """Write the take without its lead-in; float samples become 16-bit ones."""
    frame = fmt.channels * fmt.sample_bytes
    start = int(fmt.rate * LEAD_IN_S) * frame
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(fmt.channels)
        wav.setsampwidth(2 if fmt.is_float else fmt.sample_bytes)
        wav.setframerate(fmt.rate)
        if not fmt.is_float:
            wav.writeframes(memoryview(sound)[start:])
            return
        for at in range(start, len(sound) - 3, 4 * FLOATS_AT_ONCE):
            floats = array.array("f", bytes(sound[at : at + 4 * FLOATS_AT_ONCE]))
            wav.writeframes(array.array("h", [int(max(-1.0, min(1.0, value)) * 32767) for value in floats]))


def length_ms(path: Path) -> int:
    """How long a take's file plays; 0 for one that holds no sound."""
    try:
        with path.open("rb") as file:
            head = file.read(MAC_HEAD)
            size = file.seek(0, 2)
    except OSError:
        return 0
    fmt, data = head.find(b"fmt "), head.find(b"data")
    a_second = int.from_bytes(head[fmt + 16 : fmt + 20], "little") if head[:4] == b"RIFF" and 0 < fmt < data else 0
    return 1000 * (size - data - 8) // a_second if a_second else 0


def loudest(sound: bytes | bytearray, fmt: Format) -> float | None:
    """The largest sample, 0 to 1; None for a format the add-on does not measure."""
    kind = "f" if fmt.is_float else {2: "h", 4: "i"}.get(fmt.sample_bytes)
    if kind is None or not sound:
        return None
    samples = array.array(kind, bytes(sound[: len(sound) - len(sound) % fmt.sample_bytes]))
    if not samples:
        return None
    peak = max(max(samples), -min(samples))
    return min(1.0, peak if fmt.is_float else peak / 2.0 ** (8 * fmt.sample_bytes - 1))


def patience(config: dict[str, Any]) -> Patience:
    """As the settings say; a missing or unusable one is its default."""

    def seconds(key: str) -> float:
        low, high, default = PATIENCE[key]
        value = config.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            value = default
        return MINUTE * min(high, max(low, value))

    return Patience(*map(seconds, PATIENCE))


def level_shown(peak: float) -> float:
    """A sample's size as the page draws it: 0 at -60 dB, 1 at full scale."""
    return round(max(0.0, 1 - 20 * math.log10(max(peak, 1e-9)) / QUIETEST_DB), 3)


class Recording:
    """The running recording: the microphone has one at a time, whatever editor it is for."""

    def __init__(
        self,
        path: Path,
        recorder: Recorder,
        timer: Timer,
        wanted: Callable[[], bool],
        heard: Callable[[float], None] = lambda _level: None,
        *,
        lost: Callable[[], None] = lambda: None,
        reminder: Reminder | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        global _active
        self._heard, self._lost = heard, lost
        self.path = path
        self._recorder = recorder
        self._timer = timer  # calls ``watch``
        self._wanted = wanted
        self._stopping = self._finished = self._cancelled = self._told = False
        self._reminder, self._clock = reminder, clock
        recorder.start()
        timer.start()
        _active = self

    def watch(self) -> None:
        """An editor that closed says nothing: its recording must not go on."""
        if not self._wanted():
            self.cancel()
            return
        if not self._stopping and not self._told and self._recorder.lost():
            self._told = True
            self._lost()
        if self._reminder is not None and not self._stopping:
            self._reminder.tick(self._clock())
        if not self._stopping and (peak := self._recorder.level()) is not None:
            self._heard(level_shown(peak))

    def stop(self, done: Done) -> None:
        """End the recording; ``done`` runs on the main thread once the file is there, or never if it is cancelled."""
        if self._stopping or self._cancelled:
            return
        self._stopping = True
        if self._reminder is not None:
            self._reminder.end()

        def finished(error: str | None) -> None:
            if self._cancelled:
                self._remove()  # it was being written
                return
            self._finished = True
            self._release()
            done(error)

        self._recorder.stop(finished)

    def cancel(self) -> None:
        """Nobody will see this take: end it if it still runs and leave no file."""
        if self._cancelled:
            return
        self._cancelled = True
        if self._reminder is not None:
            self._reminder.end()
        if not self._finished:
            self._recorder.cancel()
            self._release()
        self._remove()

    def _release(self) -> None:
        global _active
        self._timer.stop()
        if _active is self:
            _active = None

    def _remove(self) -> None:
        with contextlib.suppress(OSError):
            self.path.unlink(missing_ok=True)


_active: Recording | None = None
_warm = False


def active() -> Recording | None:
    return _active


def shutdown() -> None:
    if _active is not None:
        _active.cancel()


def start(
    path: Path,
    wanted: Callable[[], bool],
    heard: Callable[[float], None],
    lost: Callable[[], None],
    reminder: Reminder | None = None,
) -> Recording:
    """Record to ``path`` while ``wanted`` says so; ``heard`` gets how loud it is, and ``lost`` runs when the microphone
    goes away. Raises RecordingError with the reason when it cannot."""
    from aqt.qt import QTimer, qconnect

    from .runtime import main_thread_work

    timer = QTimer()
    timer.setInterval(WATCH_MS)
    recording = Recording(path, new_recorder(path), timer, wanted, heard, lost=lost, reminder=reminder)
    qconnect(timer.timeout, main_thread_work("recording-watch")(recording.watch))
    return recording


def warm_up() -> None:
    """Have Qt look for the microphone before Record needs it, once.

    Its first look also probes the video hardware, which would hold the page 300 to 400 ms after the click on Record.
    PyQt keeps the GIL meanwhile, so on a worker thread it would hold it as well; ctypes lets go of it. Qt has no public
    call for this: where its own names differ, or on another system, Record waits as it did in the original.
    """
    global _warm
    if _warm or sys.platform != "linux":
        return
    _warm = True
    threading.Thread(target=_find_microphone, name="snappy-microphone", daemon=True).start()


def _find_microphone() -> None:
    try:
        import PyQt6
        from PyQt6 import sip
        from PyQt6.QtCore import QCoreApplication, QObject, QThread

        folder = Path(PyQt6.__file__).parent / "Qt6" / "lib"
        library = ctypes.CDLL(str(folder / "libQt6Multimedia.so.6"))
        integration = library._ZN25QPlatformMediaIntegration8instanceEv
        integration.restype, integration.argtypes = ctypes.c_void_p, []
        devices = library._ZN25QPlatformMediaIntegration12audioDevicesEv
        devices.restype, devices.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        app = QCoreApplication.instance()
        found = integration()
        for pointer in (found, devices(found)):
            made: Any = sip.wrapinstance(pointer, cast("Any", QObject))
            # Made here, it would belong to this thread, which ends now.
            if app is not None and made.thread() is QThread.currentThread():
                made.moveToThread(app.thread())
        importlib.import_module("PyQt6.QtMultimedia")
    except Exception:  # Record then finds the microphone itself
        log.info("could not look for the microphone ahead", exc_info=True)


def new_recorder(path: Path) -> Recorder:
    helper = _macos_helper() if platform.machine() == "arm64" else None
    return QtRecorder(path) if helper is None else MacRecorder(path, helper)


def _macos_helper() -> Any | None:
    try:
        from aqt import _macos_helper as module
    except ImportError:
        return None
    return getattr(module, "macos_helper", None)


class QtRecorder:
    """Keeps what Qt's audio input delivers, and writes it when the recording ends."""

    def __init__(self, path: Path) -> None:
        try:
            from PyQt6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
        except ImportError as exc:
            raise RecordingError(f"Unable to initialize voice recorder: {exc}") from exc
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            raise RecordingError("Unable to initialize voice recorder: No audio input device is available.")
        wanted = QAudioFormat(device.preferredFormat())
        wanted.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(wanted):
            wanted = device.preferredFormat()
        self._path = path
        self._source = QAudioSource(device, wanted)
        self._sound = bytearray()
        self._measured = 0
        self._quiet = 0  # how often in a row ``level`` found nothing new; not the time, as Anki itself may stand still
        self._device: Any | None = None
        self._padding: Any | None = None
        got = self._source.format()
        is_float = got.sampleFormat() == QAudioFormat.SampleFormat.Float
        self._format = Format(got.sampleRate(), got.channelCount(), got.bytesPerSample(), is_float)

    def start(self) -> None:
        from .runtime import main_thread_work

        self._device = self._source.start()
        if self._device is None:
            raise RecordingError("Unable to start audio input.")
        self._device.readyRead.connect(main_thread_work("recording-read")(self._read))

    def _read(self) -> None:
        if self._device is not None:
            with contextlib.suppress(RuntimeError):  # Qt has deleted the device of a sound server that went away
                self._sound += self._device.readAll().data()

    def level(self) -> float | None:
        new, self._measured = self._sound[self._measured :], len(self._sound)
        self._quiet = self._quiet + 1 if self._sound and not new else 0  # a headset takes a while to begin
        return loudest(new, self._format)

    def lost(self) -> bool:
        from PyQt6.QtMultimedia import QAudio

        if self._device is None:
            return False
        return self._quiet * WATCH_MS > DEAF_MS or self._source.state() == QAudio.State.StoppedState

    def stop(self, done: Done) -> None:
        from aqt.qt import QTimer, qconnect

        from .runtime import main_thread_work

        self._padding = QTimer()
        self._padding.setSingleShot(True)
        qconnect(self._padding.timeout, main_thread_work("recording-end")(lambda: self._end(done)))
        self._padding.start(PADDING_MS)

    def _end(self, done: Done) -> None:
        from aqt import mw
        from PyQt6.QtMultimedia import QAudio

        self._read()
        self._device = None
        self._source.stop()
        error = self._source.error()
        if error != QAudio.Error.NoError:
            log.warning("the microphone stopped by itself: %s", error.name)
            if len(self._sound) <= LEAD_IN_S * self._format.rate * self._format.channels * self._format.sample_bytes:
                done(f"Voice recording failed: {error.name}")
                return
        assert mw is not None

        def written(future: Any) -> None:
            exc = future.exception()
            if exc is not None:
                log.warning("writing the recording failed", exc_info=exc)
            done(None if exc is None else f"Unable to write voice recording: {exc}")

        mw.taskman.run_in_background(
            lambda: write_wav(self._path, self._sound, self._format), written, uses_collection=False
        )

    def cancel(self) -> None:
        if self._padding is not None:
            self._padding.stop()
        self._device = None
        self._source.stop()


class MacRecorder:
    """Anki's recorder for Apple silicon, which writes the file itself."""

    def __init__(self, path: Path, helper: Any) -> None:
        self._path = path
        self._helper = helper
        self._error: str | None = None
        self._read = 0

    def _failed(self, message: str) -> None:
        self._error = message

    def start(self) -> None:
        try:
            self._helper.start_wav_record(str(self._path), self._failed)
        except (OSError, RuntimeError) as exc:
            raise RecordingError(f"Unable to start voice recorder: {exc}") from exc
        if self._error is not None:
            raise RecordingError(self._error)

    def lost(self) -> bool:
        return self._error is not None

    def level(self) -> float | None:
        """From the end of the file, which grows while Apple's recorder writes it."""
        try:
            with self._path.open("rb") as file:
                head = file.read(MAC_HEAD)
                size = file.seek(0, 2)
                start = max(self._read, len(head), size - MAC_TAIL)
                self._read = size
                chunk = head.find(b"fmt ")
                if chunk < 0 or chunk + 24 > len(head) or start >= size:
                    return None
                kind, bits = (int.from_bytes(head[chunk + at : chunk + at + 2], "little") for at in (8, 22))
                fmt = Format(0, 1, bits // 8, kind == WAV_FLOAT)
                file.seek(start + (len(head) - start) % 4)  # a whole sample
                return loudest(file.read(), fmt)
        except OSError:
            return None

    def stop(self, done: Done) -> None:
        try:
            self._helper.end_wav_record()
        except (OSError, RuntimeError) as exc:
            done(f"Unable to stop voice recorder: {exc}")
        else:
            done(None if length_ms(self._path) else self._error)

    def cancel(self) -> None:
        with contextlib.suppress(OSError, RuntimeError):
            self._helper.end_wav_record()
