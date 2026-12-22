"""Process-wide state in Anki: the engine client, the dialog host, paths and test-mode timing."""

from __future__ import annotations

import functools
import importlib
import os
import platform
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from aqt import mw

from . import _GC_MS, TEST_MODE, record_work
from .engine_client import EngineClient

if TYPE_CHECKING:
    from .batch import Tools
    from .persistent_undo import PersistentUndo

ENGINE_VERSION = "0.1.0"
ENGINE_START_DELAY_MS = 300
EDITOR_IMPORT_DELAY_MS = 350
EDITOR_IMPORT_STEP_MS = 10
# editor.py, the Batch window and what they import, each after the modules it needs itself.
EDITOR_MODULES = (
    "records",
    "sound_refs",
    "operations",
    "field_session",
    "toolbar",
    "models",
    "pause_artifacts",
    "jobs",
    "presets",
    "editor_mount",
    "graph_prefetch",
    "file_reveal",
    "file_sharing",
    "persistent_undo",
    "recording",
    "review_targets",
    "reviewer",
    "editor",
    "batch",
    "run_dialog",
    "batch_dialog",
    "export",
    "export_dialog",
    "triggers",
    "trigger_hooks",
    "settings",
    "settings_dialog",
)
DIALOG_HOST_DELAY_MS = 3000
CLEAN_UP_DELAY_MS = 10_000
ADDON_DIR = Path(__file__).resolve().parent
PACKAGE = __name__.split(".")[0]

F = TypeVar("F", bound=Callable[..., Any])

_client: EngineClient | None = None
_output_dir: Path | None = None
_persistent_undo: PersistentUndo | None = None


def main_thread_work(name: str) -> Callable[[F], F]:
    """Record how long a main-thread entry point runs, in test mode only."""

    def decorate(fn: F) -> F:
        if not TEST_MODE:
            return fn

        @functools.wraps(fn)
        def timed(*args: Any, **kwargs: Any) -> Any:
            started, gc_started, cpu_started = time.perf_counter(), _GC_MS[0], time.thread_time()
            try:
                return fn(*args, **kwargs)
            finally:
                record_work(name, started, gc_started, cpu_started)

        return timed  # type: ignore[return-value]

    return decorate


def target() -> str:
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"{machine}-{sys.platform}"


def engine_path() -> Path:
    override = os.environ.get("SNAPPY_ENGINE_PATH")
    if override:
        return Path(override)
    name = "snappy-engine.exe" if sys.platform == "win32" else "snappy-engine"
    return ADDON_DIR / "user_files" / "engine" / f"{ENGINE_VERSION}-{target()}" / name


def config() -> dict[str, Any]:
    assert mw is not None
    return mw.addonManager.getConfig(__name__) or {}


def web_url(name: str) -> str:
    assert mw is not None
    return f"/_addons/{mw.addonManager.addonFromModule(__name__)}/web/{name}"


def log_path() -> Path:
    return ADDON_DIR / "snappy_audio_editor.log"


def output_dir() -> Path:
    """Where the engine renders; Python then adds the files through Anki's media API."""
    global _output_dir
    if _output_dir is None:
        _output_dir = Path(tempfile.mkdtemp(prefix="snappy-render-"))
    return _output_dir


def run_on_main(fn: Callable[[], None]) -> None:
    assert mw is not None
    mw.taskman.run_on_main(main_thread_work("engine-callback")(fn))


def persistent_undo() -> PersistentUndo:
    """The persistent undo journal (F-HIS-02); its worker thread starts on first use."""
    global _persistent_undo
    if _persistent_undo is None:
        from .persistent_undo import DB_FILENAME, PersistentUndo

        def post(fn: Callable[[], None]) -> None:
            assert mw is not None
            mw.taskman.run_on_main(main_thread_work("persistent-undo-callback")(fn))

        _persistent_undo = PersistentUndo(ADDON_DIR / "user_files" / DB_FILENAME, post)
    return _persistent_undo


def artifact_root() -> Path:
    """Where Shorten Pauses keeps its runs (F-OPS-11)."""
    from .pause_artifacts import FOLDER

    return ADDON_DIR / FOLDER


def background_workers() -> int:
    """How many files Batch, Export and the engine's background lane work on at once: half the cores, at most 4
    (owner, 2026-12-22, after measuring 1, 4 and 8)."""
    return min(4, max(1, (os.cpu_count() or 1) // 2))


def batch_tools(config: dict[str, Any]) -> Tools:
    """What Batch and the triggers work with, for a thread of theirs."""
    from .batch import Tools
    from .pause_artifacts import new_run

    assert mw is not None and mw.col is not None
    media, artifacts = mw.col.media, artifact_root()
    return Tools(
        config=config,
        media_dir=Path(media.dir()),
        output_dir=output_dir(),
        artifact_dir=lambda name: new_run(artifacts, name),
        call=client().call,
        add_media=lambda path: media.add_file(str(path)),
    )


@main_thread_work("clean_up_artifacts")
def clean_up_artifacts() -> None:
    """Delete old Shorten Pauses runs, off the main thread; at most once a day (SPEC C3)."""
    from .pause_artifacts import start_clean_up

    start_clean_up(artifact_root())


def client() -> EngineClient:
    """The engine client, started now if Anki has not gone idle yet."""
    global _client
    if _client is None:
        _client = EngineClient([str(engine_path())], run_on_main=run_on_main, background_workers=background_workers())
        _client.start()
    return _client


def on_main_window_did_init() -> None:
    assert mw is not None
    _add_tools_menu()
    mw.progress.single_shot(ENGINE_START_DELAY_MS, _start_engine, False)
    mw.progress.single_shot(EDITOR_IMPORT_DELAY_MS, _import_editor, False)
    mw.progress.single_shot(DIALOG_HOST_DELAY_MS, _prepare_dialog_host, False)
    mw.progress.single_shot(CLEAN_UP_DELAY_MS, clean_up_artifacts, False)


@main_thread_work("engine_start")
def _start_engine() -> None:
    client()


@main_thread_work("editor_import")
def _import_editor() -> None:
    """The editor code while Anki is idle instead of at the first note: 4-7 ms in all, so a module at a time (P7)."""
    assert mw is not None
    name = next((name for name in EDITOR_MODULES if f"{__package__}.{name}" not in sys.modules), None)
    if name is not None:
        importlib.import_module(f".{name}", __package__)
        mw.progress.single_shot(EDITOR_IMPORT_STEP_MS, _import_editor, False)


def _add_tools_menu() -> None:
    from aqt.qt import QMenu

    def reviewer() -> Any:
        from . import reviewer

        return reviewer

    assert mw is not None
    menu = QMenu("Snappy Audio Editor", mw)
    toggle = menu.addAction("")  # its text comes with the menu: Anki's start waits for nothing it does not need (P8)
    assert toggle is not None
    menu.aboutToShow.connect(lambda: reviewer().refresh(toggle))
    toggle.triggered.connect(lambda: reviewer().toggle())
    menu.addSeparator()
    action = menu.addAction("Settings")
    assert action is not None
    action.triggered.connect(lambda: open_settings())
    mw.form.menuTools.addMenu(menu)
    mw.addonManager.setConfigAction(__name__, open_settings)


def open_settings() -> bool:
    from .settings_dialog import open_settings

    open_settings()
    return True  # to Anki's Config button (F-ENT-03): done, no JSON editor


@main_thread_work("dialog_host.prepare")
def _prepare_dialog_host() -> None:
    from . import dialog_host

    dialog_host.host().prepare()


def shutdown() -> None:
    global _client, _persistent_undo
    dialogs = sys.modules.get(f"{__package__}.dialog_host")
    if dialogs is not None:
        dialogs.host().shutdown()
    triggers = sys.modules.get(f"{__package__}.trigger_hooks")
    if triggers is not None:
        triggers.shutdown()
    recording = sys.modules.get(f"{__package__}.recording")
    if recording is not None:
        recording.shutdown()
    if _persistent_undo is not None:
        _persistent_undo.close()
        _persistent_undo = None
    if _client is not None:
        _client.stop()
        _client = None
