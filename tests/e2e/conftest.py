"""E2E setup in real Anki, ported from the original's e2e/conftest.py.

The add-on is installed into a temporary ANKI_BASE under a numeric id, as AnkiWeb would,
with the engine built by `scripts/dev.py build` in user_files/. SNAPPY_TEST_MODE=1 turns on
window.__snappyTest and the main-thread timing used by the perf tests.
"""

from __future__ import annotations

import atexit
import compileall
import copy
import importlib
import logging
import os
import platform
import shutil
import sys
import time
import traceback
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORDER = ROOT / "e2e-artifacts" / "order.txt"
ADDON_DIR = ROOT / "addon" / "snappy_audio_editor"
ADDON_NUMERIC_ID = "1000000003"
EXE = ".exe" if sys.platform == "win32" else ""
os.environ["SNAPPY_TEST_MODE"] = "1"

sys.path.insert(0, str(ROOT / "scripts"))
release = importlib.import_module("release")
importlib.import_module("anki.collection")
aqt = importlib.import_module("aqt")


def engine_binary() -> Path:
    override = os.environ.get("SNAPPY_ENGINE_BINARY")
    return Path(override) if override else ROOT / "engine" / "target" / "release" / f"snappy-engine{EXE}"


def engine_files() -> list[Path]:
    """The engine, and on Windows its DLLs: what a pack has beside the licenses."""
    return [engine_binary(), *release.libraries(_target())]


def ffmpeg_tool(name: str) -> Path:
    prefix = os.environ.get("SNAPPY_FFMPEG_PREFIX") or release.build_folder(_target()) / "prefix"
    return Path(prefix) / "bin" / f"{name}{EXE}"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    setattr(item, f"rep_{call.when}", outcome.get_result())


def import_runtime_addon_module(module_suffix: str = ""):
    """Import the add-on as Anki loaded it, under its numeric package id."""
    if module_suffix and not module_suffix.startswith("."):
        raise ValueError("module_suffix must be empty or start with '.'")
    return importlib.import_module(f"{ADDON_NUMERIC_ID}{module_suffix}")


def pytest_sessionfinish() -> None:
    """The add-on ends before pytest removes the folder it is in, not at the end of the process."""
    runtime = sys.modules.get(f"{ADDON_NUMERIC_ID}.runtime")
    if runtime is not None and runtime._diagnostics is not None:
        atexit.unregister(runtime._diagnostics.finish)
        runtime._diagnostics.finish()
        runtime._diagnostics.release_files()


# The original's e2e toolbar (its e2e/editor_note_helpers.py): more buttons than a user's default, as text.
E2E_VISIBLE_EDITOR_BUTTONS = (
    "aqe:play",
    "aqe:analyze",
    "aqe:chorusing-previous",
    "aqe:chorusing-next",
    "aqe:show-file",
    "aqe:share",
    "aqe:preset",
    "aqe:convert",
    "aqe:reduce-size",
    "aqe:remove-pauses",
    "aqe:denoise-standard",
    "aqe:pitch-hum",
    "aqe:slower",
    "aqe:faster",
    "aqe:volume-down",
    "aqe:volume-up",
    "aqe:copy-selection",
    "aqe:delete-selection",
    "aqe:delete-rest",
    "aqe:undo",
    "aqe:redo",
    "aqe:settings",
)
E2E_EDITOR_BUTTON_MODES = {
    command: "icon"
    if command
    in {"aqe:record-voice", "aqe:play-recording", "aqe:copy-selection", "aqe:delete-selection", "aqe:delete-rest"}
    else "text"
    for command in (*E2E_VISIBLE_EDITOR_BUTTONS, "aqe:record-voice", "aqe:play-recording")
}


def _canonical_default_config(mw) -> dict[str, object]:
    """The add-on's defaults with what the original e2e suite starts from: its toolbar, Repeat, and no graph or sound
    before a test asks for it. A test sets what a new user has itself."""
    config = copy.deepcopy(mw.addonManager.addonConfigDefaults(ADDON_NUMERIC_ID) or {})
    config["show_graph_by_default"] = False
    config["repeat_playback_by_default"] = True
    config["play_on_open"] = False
    config["visible_editor_buttons"] = list(E2E_VISIBLE_EDITOR_BUTTONS)
    config["editor_button_modes"] = dict(E2E_EDITOR_BUTTON_MODES)
    config["share_agreed"] = ["catbox", "litterbox"]  # else each test's first Share asks (SPEC C36)
    return config


def _save_config_through_runtime_path(config: dict[str, object]) -> None:
    aqt.mw.addonManager.writeConfig(ADDON_NUMERIC_ID, copy.deepcopy(config))


def _process_events_until(predicate, timeout_s: float, message: str) -> None:
    from PyQt6.QtWidgets import QApplication

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    pytest.fail(message)


# Startup timings for P8, filled while Anki starts.
STARTUP: dict[str, float] = {}


def _start_anki_runtime() -> None:
    from aqt.addons import AddonManager
    from aqt.profiles import ProfileManager

    load_addons = AddonManager.loadAddons

    def _timed_load_addons(self) -> None:
        started = time.perf_counter()
        load_addons(self)
        STARTUP["load_addons_ms"] = (time.perf_counter() - started) * 1000

    def _skip_lang_dialog(self, idx: int) -> None:
        del idx
        self.meta["defaultLang"] = "en_US"
        self.meta["check_for_updates"] = False  # an older Anki would tell of its newer version

    startup_argv = ["anki"]
    with (
        patch.object(ProfileManager, "setDefaultLang", _skip_lang_dialog),
        patch.object(aqt.AnkiApp, "secondInstance", lambda self: False),
        patch.object(AddonManager, "loadAddons", _timed_load_addons),
        patch.object(sys, "argv", startup_argv.copy()),
    ):
        aqt._run(exec=False, argv=startup_argv)


def _check_build() -> None:
    missing = [
        str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
        for path in (ADDON_DIR / "web" / "editor-core.js", engine_binary(), ffmpeg_tool("ffmpeg"))
        if not path.exists()
    ]
    if missing:
        pytest.fail("E2E needs a build first (python3 scripts/dev.py build): missing " + ", ".join(missing))


@pytest.fixture(scope="session")
def anki_base(tmp_path_factory):
    _check_build()
    base = tmp_path_factory.mktemp("anki_base")
    addon_dir = base / "addons21" / ADDON_NUMERIC_ID
    shipped = release.addon_files() | {"web/editor-test.js": ADDON_DIR / "web" / "editor-test.js"}
    for name, path in shipped.items():
        (addon_dir / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, addon_dir / name)
    engine_dir = addon_dir / "user_files" / "engine" / f"{_engine_version()}-{_target()}"
    engine_dir.mkdir(parents=True)
    for path in engine_files():
        shutil.copy2(path, engine_dir / path.name)
    compileall.compile_dir(addon_dir, quiet=1)  # as on every start after the first
    os.environ["ANKI_BASE"] = str(base)
    yield base


def _engine_version() -> str:
    for line in (ADDON_DIR / "runtime.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("ENGINE_VERSION = "):
            return line.split('"')[1]
    raise AssertionError("ENGINE_VERSION not found")


def _target() -> str:
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"{machine}-{sys.platform}"


@pytest.fixture(scope="session")
def qapp(anki_base):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtWidgets import QApplication

    original_event = aqt.AnkiApp.event

    def _event_without_file_open(self, event):
        if event is not None and event.type() == QEvent.Type.FileOpen:
            return True
        return original_event(self, event)

    with patch.object(aqt.AnkiApp, "event", _event_without_file_open):
        app = QApplication.instance()
        if app is None or not isinstance(app, aqt.AnkiApp):
            _start_anki_runtime()
            app = QApplication.instance()
        if app is None or not isinstance(app, aqt.AnkiApp):
            raise RuntimeError("E2E tests require a real aqt.AnkiApp")
        yield app
        runtime = sys.modules.get(f"{ADDON_NUMERIC_ID}.runtime")
        if runtime is not None:
            runtime.shutdown()
        app.closeAllWindows()
        for widget in app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        app.sendPostedEvents()
        app.processEvents()
        app.quit()


@pytest.fixture(scope="session")
def anki_app(anki_base, qapp):
    _process_events_until(
        lambda: aqt.mw is not None and aqt.mw.col is not None,
        timeout_s=20.0,
        message="Anki did not finish initializing within 20s",
    )
    # Hidden before its page knew its size, the page stays 0x0 and nothing on a card can be clicked.
    widths: list[int] = []
    _process_events_until(
        lambda: aqt.mw.web.page().runJavaScript("innerWidth", widths.append) or any(widths),
        timeout_s=60.0,
        message="Anki's main window did not get its size within 60s",
    )
    aqt.mw.hide()
    import_runtime_addon_module("")
    aqt.mw.addonManager.writeConfig(ADDON_NUMERIC_ID, _canonical_default_config(aqt.mw))
    yield aqt.mw


@pytest.fixture(scope="session")
def anki_mw(anki_app):
    return anki_app


@pytest.fixture(scope="session")
def e2e_process_baseline(anki_mw):
    """Desktop state that must survive every randomized E2E item."""
    from PyQt6.QtWidgets import QApplication

    return {"clipboard": QApplication.clipboard().text(), "theme": anki_mw.pm.theme()}


@pytest.fixture(autouse=True)
def _restore_canonical_config(anki_mw, request):
    if request.node.get_closest_marker("preserve_e2e_config") is not None:
        yield
        return
    baseline = _canonical_default_config(anki_mw)
    _save_config_through_runtime_path(baseline)
    yield
    _save_config_through_runtime_path(baseline)


def _assert_window_leak_policy(request, leaked) -> None:
    sentinel = request.node.get_closest_marker("isolation_sentinel")
    if sentinel is None:
        assert not leaked, "E2E item leaked visible top-level windows: " + ", ".join(
            f"{kind}({title!r})" for kind, title in leaked
        )
        return
    expected_titles = [arg for arg in sentinel.args if isinstance(arg, str)]
    assert [title for _kind, title in leaked] == expected_titles


@pytest.fixture(autouse=True)
def _isolate_process_global_state(anki_mw, request):
    from aqt import gui_hooks
    from PyQt6 import sip
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QWidget

    # After a test's key press Qt may take Ctrl or Shift for held: Anki's browser then adds rows instead of choosing.
    QTest.keyRelease(QWidget(), Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
    clipboard = QApplication.clipboard()
    clipboard_text = clipboard.text()
    original_theme = anki_mw.pm.theme()
    baseline_widgets = {id(widget) for widget in QApplication.topLevelWidgets()}
    baseline_theme_hooks = {id(callback) for callback in gui_hooks.theme_did_change._hooks}
    yield

    clipboard.setText(clipboard_text)
    if anki_mw.pm.theme() != original_theme:
        anki_mw.set_theme(original_theme)
    if anki_mw.state != "deckBrowser":
        anki_mw.moveToState("deckBrowser")
    # Anki closes its progress window a moment after the work.
    deadline = time.monotonic() + 5
    while anki_mw.progress.busy() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    left = [
        widget for widget in QApplication.topLevelWidgets() if id(widget) not in baseline_widgets and widget.isVisible()
    ]
    leaked = [(type(widget).__name__, widget.windowTitle()) for widget in left]
    for widget in left:
        widget.close()
        widget.deleteLater()
    QApplication.processEvents()
    newly_dead_theme_hooks = []
    for callback in list(gui_hooks.theme_did_change._hooks):
        owner = getattr(callback, "__self__", None)
        if owner is not None and sip.isdeleted(owner):
            if id(callback) not in baseline_theme_hooks:
                newly_dead_theme_hooks.append(callback)
            gui_hooks.theme_did_change.remove(callback)
    report = getattr(request.node, "rep_call", None)
    if report is not None and report.passed:
        _assert_window_leak_policy(request, leaked)
        assert not newly_dead_theme_hooks, "E2E item left theme hooks bound to deleted WebViews: " + ", ".join(
            repr(callback) for callback in newly_dead_theme_hooks
        )


@pytest.fixture(autouse=True)
def _fail_on_unexpected_error_channels(request):
    from PyQt6.QtCore import QtMsgType, qInstallMessageHandler

    from tests.e2e.harness_error_policy import unexpected_messages

    python_errors: list[str] = []
    qt_errors: list[str] = []

    class _ErrorHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.levelno >= logging.ERROR and record.name.startswith(ADDON_NUMERIC_ID):
                python_errors.append(f"{record.name}: {record.getMessage()}")

    def qt_message_handler(message_type, _context, message) -> None:
        if message_type in {QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg}:
            qt_errors.append(str(message))
        if message_type == QtMsgType.QtFatalMsg:  # Qt ends the process now: nothing else would tell why
            with ORDER.open("a", encoding="utf-8") as order:
                order.write(f"Qt: {message}\n")
                traceback.print_stack(file=order)

    handler = _ErrorHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    previous_qt_handler = qInstallMessageHandler(qt_message_handler)
    yield
    qInstallMessageHandler(previous_qt_handler)
    root_logger.removeHandler(handler)

    report = getattr(request.node, "rep_call", None)
    if report is not None and not report.passed:
        return
    allowed = tuple(
        pattern
        for marker in request.node.iter_markers("allow_error_log")
        for pattern in marker.args
        if isinstance(pattern, str)
    )
    unexpected = unexpected_messages([*python_errors, *(f"Qt critical: {m}" for m in qt_errors)], allowed)
    assert not unexpected, (
        "Unexpected E2E error channel output. Fix the failure or add a narrow allow_error_log regex:\n"
        + "\n".join(unexpected)
    )


@pytest.fixture(autouse=True)
def _guard_unfaked_native_playback(monkeypatch, request):
    """Editor playback is HTML <audio> (F-PLY-01, F-PLY-06): the add-on never drives Anki's native player.

    Anki's own calls (it stops the player on every main-window state change) pass through. A test marked
    ``allow_native_playback(*operations)`` may use the player itself, and must use exactly those operations.
    ``allow_native_playback(reviewer=True)``: Anki's reviewer autoplays card audio; those calls are swallowed
    (no sound in tests) and not counted, and the add-on still must not call the player. When the add-on has the
    reviewer show an answer again, the reviewer may give the player nothing to play, but no sound.
    """
    from aqt.sound import av_player

    marker = request.node.get_closest_marker("allow_native_playback")
    reviewer = marker is not None and bool(marker.kwargs.get("reviewer"))
    used: list[str] = []
    operations = {
        "start": "play_tags",
        "seek": "seek_relative",
        "pause": "toggle_pause",
        "stop": "stop_and_clear_queue",
    }
    addon_dir = f"{os.sep}addons21{os.sep}{ADDON_NUMERIC_ID}{os.sep}"
    for operation, name in operations.items():
        original = getattr(av_player, name)

        def guarded(*args, operation=operation, name=name, original=original, **kwargs):
            frame = sys._getframe()  # not traceback's stack, which reads files: the speed suite measures this
            while frame is not None and addon_dir not in frame.f_code.co_filename:
                frame = frame.f_back
            from_addon = frame is not None
            if marker is not None and not reviewer:
                used.append(operation)
                return None
            silent = reviewer and operation == "start" and args == ([],)
            if from_addon and not silent:
                pytest.fail(f"The add-on called av_player.{name}(); editor playback must use browser audio.")
            return None if reviewer else original(*args, **kwargs)

        monkeypatch.setattr(av_player, name, guarded)
    yield
    if marker is not None and not reviewer:
        expected = [value for value in marker.args if isinstance(value, str)]
        assert used == expected, f"native playback operations: expected {expected}, observed {used}"


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """A modal exec() would wait forever for a click; fail instead."""
    from PyQt6.QtWidgets import QDialog, QMessageBox

    def refuse(self, *_args):
        pytest.fail(f"Unexpected modal dialog: {type(self).__name__} {self.windowTitle()!r}")

    monkeypatch.setattr(QDialog, "exec", refuse)
    monkeypatch.setattr(QMessageBox, "exec", refuse)
    # Settings closed over changes (SPEC C25): a test that only wants the window gone.
    monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_more: QMessageBox.StandardButton.Discard)


def pytest_sessionstart() -> None:
    ORDER.unlink(missing_ok=True)


def pytest_runtest_logstart(nodeid: str) -> None:
    """The order of the tests so far, for a run whose process dies: it prints neither the test nor the seed."""
    ORDER.parent.mkdir(exist_ok=True)
    with ORDER.open("a", encoding="utf-8") as order:
        order.write(f"{nodeid}\n")


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    """The order is random; a failure that depends on it comes back with the same seed."""
    if exitstatus and (seed := config.getoption("randomly_seed", None)) is not None:
        terminalreporter.write_line(f"order: -p randomly --randomly-seed={seed}")


if sys.platform == "darwin":
    import ctypes
    import ctypes.util

    _objc = ctypes.CDLL(ctypes.util.find_library("objc"))
    _objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
    _objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(item, nextitem):
        """macOS lets go of what a window drew with once Qt's event loop has gone round. Anki runs that loop, and the
        tests do not: after about 100 of them the graphics driver of GitHub's Macs ended the process."""
        pool = _objc.objc_autoreleasePoolPush()
        try:
            return (yield)
        finally:
            _objc.objc_autoreleasePoolPop(pool)
