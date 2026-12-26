"""Process-wide state in Anki: the engine client, the dialog host, paths and test-mode timing."""

from __future__ import annotations

import atexit
import functools
import importlib
import json
import logging
import os
import platform
import shutil
import sys
import sysconfig
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from aqt import mw

from . import _GC_MS, TEST_MODE, record_work
from .l10n import ENGLISH, language, tr

if TYPE_CHECKING:
    from .batch import Tools
    from .diagnostics import Diagnostics
    from .engine_client import EngineClient
    from .engine_setup import EngineSetup
    from .persistent_undo import PersistentUndo

VERSION = "2.0.0b1"
ENGINE_VERSION = "0.1.0"  # and engine.lock.json's
DIAGNOSTICS_DELAY_MS = 200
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
    "stand_in",
    "reviewer",
    "new_editor",
    "editor_session",
    "editor_fields",
    "editor",
    "editor_edits",
    "editor_graph",
    "editor_files",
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
ENGINE_STATUS = {
    "ready": tr("Ready"),
    "missing": tr("Not installed"),
    "mismatch": tr("Made for another version of the add-on"),
    "failed": tr("Stopped repeatedly"),
    "stopped": tr("Stopped"),
}
DIALOG_HOST_DELAY_MS = 3000
ORIGINAL_DELAY_MS = 1000
CLEAN_UP_DELAY_MS = 10_000
ADDON_DIR = Path(__file__).resolve().parent
USER_FILES = ADDON_DIR / "user_files"  # what Anki keeps when the add-on is updated; the rest is gone then
PACKAGE = __name__.split(".")[0]

F = TypeVar("F", bound=Callable[..., Any])

_closed = False  # a profile was closed since Anki started
_client: EngineClient | None = None
_engine_setup: EngineSetup | None = None
_output_dir: Path | None = None
_persistent_undo: PersistentUndo | None = None
_diagnostics: Diagnostics | None = None
_diagnostics_lock = threading.Lock()
logger = logging.getLogger(__name__)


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
    # On Windows the kind of this process, not of the processor: an ARM computer runs Anki for x86-64, and our engine.
    machine = sysconfig.get_platform().removeprefix("win-") if sys.platform == "win32" else platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"{machine}-{sys.platform}"


def engine_path() -> Path:
    override = os.environ.get("SNAPPY_ENGINE_PATH")
    if override:
        return Path(override)
    name = "snappy-engine.exe" if sys.platform == "win32" else "snappy-engine"
    return USER_FILES / "engine" / f"{ENGINE_VERSION}-{target()}" / name


def engine_setup() -> EngineSetup:
    global _engine_setup
    if _engine_setup is None:
        from .engine_setup import EngineSetup

        _engine_setup = EngineSetup(
            engine_path(),
            ADDON_DIR / "engine.lock.json",
            target(),
            engine=client,
            on_note=lambda note: run_on_main(lambda: _on_engine_note(note)),
        )
    return _engine_setup


def engine_note() -> str:
    """Why the engine cannot work yet, for the user; "" when nothing is known against it."""
    return "" if _engine_setup is None else _engine_setup.note


@main_thread_work("engine_note")
def _on_engine_note(note: str) -> None:
    editor = sys.modules.get(f"{__package__}.editor")
    if editor is not None:
        editor.on_engine_note(note)
    settings = sys.modules.get(f"{__package__}.settings_dialog")
    if settings is not None:
        settings.on_engine_status(engine_status())


def config() -> dict[str, Any]:
    assert mw is not None
    return mw.addonManager.getConfig(__name__) or {}


def save_config(new: dict[str, Any]) -> None:
    """Store the settings; what is open goes on with them."""
    assert mw is not None
    before = _review_setting()
    mw.addonManager.writeConfig(__name__, new)
    diagnostics().set_debug(bool(new.get("debug_logging")))
    if _client is not None:
        background_workers()
    from . import editor, reviewer, settings_dialog  # not at Anki's start (P8)

    editor.on_settings_saved()
    settings_dialog.on_settings_saved()
    if _review_setting() != before:
        reviewer.on_setting_changed()


def _review_setting() -> bool:
    return bool(config().get("enable_reviewer_editor"))


def web_url(name: str) -> str:
    """The script ``name``, in the user's language: each has a build of its own."""
    assert mw is not None
    folder = "" if language() == ENGLISH else f"{language()}/"
    return f"/_addons/{mw.addonManager.addonFromModule(__name__)}/web/{folder}{name}"


def diagnostics() -> Diagnostics:
    """The logs and what else a support report needs (F-RUN-02)."""
    global _diagnostics
    with _diagnostics_lock:
        if _diagnostics is None:
            from .diagnostics import Diagnostics

            started = Diagnostics(ADDON_DIR, PACKAGE)
            started.start(debug=bool(config().get("debug_logging")))
            atexit.register(started.finish)
            _diagnostics = started
            logger.info(
                "version %s, engine %s, %s, %s",
                VERSION,
                ENGINE_VERSION,
                target(),
                release_info() or "no release_info.json",
            )
        return _diagnostics


@main_thread_work("diagnostics_start")
def _start_diagnostics() -> None:
    """On a thread of its own: it reads and writes files, and a slow disk once took 49 ms (P7)."""
    threading.Thread(target=diagnostics, name="snappy-diagnostics", daemon=True).start()


def log_path() -> Path:
    return diagnostics().log_path


def release_info() -> dict[str, str]:
    """Which commit this copy was built from; a copy run from the source has no such file."""
    try:
        found = json.loads((ADDON_DIR / "release_info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(key): str(value) for key, value in found.items()} if isinstance(found, dict) else {}


def page_error(page: str, command: dict[str, Any]) -> None:
    logger.error("a page's error (%s): %s\n%s", page, command.get("text"), command.get("stack"))


def output_dir() -> Path:
    """Where the engine renders; Python then adds the files through Anki's media API."""
    global _output_dir
    if _output_dir is None or not _output_dir.is_dir():  # the system may clean up while Anki stays open for days
        _output_dir = Path(tempfile.mkdtemp(prefix="snappy-render-"))
    return _output_dir


def remove_output_dir() -> None:
    global _output_dir
    folder, _output_dir = _output_dir, None
    if folder is not None:
        shutil.rmtree(folder, ignore_errors=True)


def run_on_main(fn: Callable[[], None]) -> None:
    """On the main thread, and never before the caller there goes on: Anki's own runs it at once in that case, so that
    the answer to a request came before its number, and with the client's lock held."""
    assert mw is not None
    work = main_thread_work("engine-callback")(fn)
    if threading.current_thread() is threading.main_thread():
        from aqt.qt import QTimer

        QTimer.singleShot(0, work)
    else:
        mw.taskman.run_on_main(work)


def persistent_undo() -> PersistentUndo:
    """The persistent undo journal (F-HIS-02); its worker thread starts on first use."""
    global _persistent_undo
    if _persistent_undo is None:
        from .persistent_undo import DB_FILENAME, PersistentUndo

        def post(fn: Callable[[], None]) -> None:
            assert mw is not None
            mw.taskman.run_on_main(main_thread_work("persistent-undo-callback")(fn))

        _persistent_undo = PersistentUndo(USER_FILES / DB_FILENAME, post)
    return _persistent_undo


def artifact_root() -> Path:
    """Where Shorten Pauses keeps its runs (F-OPS-11)."""
    from .pause_artifacts import FOLDER

    return ADDON_DIR / FOLDER


def background_workers() -> int:
    """How many files Batch, Export and the engine's background lane work on at once, as Settings has it."""
    from .engine_client import workers_for  # not at Anki's start (P8)

    workers = workers_for(config(), os.cpu_count() or 1)
    if _client is not None:
        _client.set_background_workers(workers)
    return workers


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
        from .engine_client import EngineClient  # not at Anki's start (P8)

        _client = EngineClient(
            [str(engine_path())],
            run_on_main=run_on_main,
            on_state=_on_engine_state,
            on_failure=lambda *failure: diagnostics().job_failed(*failure),
            background_workers=background_workers(),
        )
        _client.start()
    return _client


def engine_status() -> str:
    """How the engine is, in a few words."""
    return engine_note() or ENGINE_STATUS.get(client().state, tr("Starting"))


def _on_engine_state(state: str) -> None:
    logger.info("the engine: %s", state)
    settings = sys.modules.get(f"{__package__}.settings_dialog")
    if settings is not None and _client is not None:
        settings.on_engine_status(engine_status())


def on_main_window_did_init() -> None:
    assert mw is not None
    _add_tools_menu()
    mw.progress.single_shot(DIAGNOSTICS_DELAY_MS, _start_diagnostics, False)
    mw.progress.single_shot(ENGINE_START_DELAY_MS, _import_engine, False)
    mw.progress.single_shot(EDITOR_IMPORT_DELAY_MS, _import_editor, False)
    mw.progress.single_shot(DIALOG_HOST_DELAY_MS, _prepare_dialog_host, False)
    mw.progress.single_shot(ORIGINAL_DELAY_MS, _look_for_original, False)
    mw.progress.single_shot(CLEAN_UP_DELAY_MS, clean_up_artifacts, False)


@main_thread_work("engine_import")
def _import_engine() -> None:
    """What the engine client needs, as a step of its own (P7)."""
    assert mw is not None
    from . import contracts, errors  # noqa: F401

    mw.progress.single_shot(0, _start_engine, False)


@main_thread_work("engine_start")
def _start_engine() -> None:
    if engine_path().is_file() or engine_setup().ensure():  # its modules are loaded only when they are needed
        client()


@main_thread_work("editor_import")
def _import_editor() -> None:
    """The editor code while Anki is idle instead of at the first note: 4-7 ms in all, so a module at a time (P7)."""
    assert mw is not None
    name = next((name for name in EDITOR_MODULES if f"{__package__}.{name}" not in sys.modules), None)
    if name is not None:
        importlib.import_module(f".{name}", __package__)
        mw.progress.single_shot(EDITOR_IMPORT_STEP_MS, _import_editor, False)


@main_thread_work("look_for_original")
def _look_for_original() -> None:
    from .first_start import look_for_original
    from .second_copy import look_for_second_copy

    look_for_original()
    look_for_second_copy()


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
    action = menu.addAction(tr("Settings"))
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


def release_files() -> None:
    """Before Anki replaces or deletes the add-on's folder: Windows deletes no file in use. What is needed again
    starts again."""
    shutdown()
    if _diagnostics is not None:
        _diagnostics.release_files()


def on_profile_did_open() -> None:
    """Another profile: a download that closing the last one ended goes on. The first profile's start does its own."""
    if _closed and mw is not None:
        mw.progress.single_shot(ENGINE_START_DELAY_MS, _start_engine, False)


def _go_on_with_engine() -> None:
    """The user cancelled quitting: the download that it ended goes on."""
    if _engine_setup is None and mw is not None and mw.col is not None:
        _start_engine()


def shutdown(*, anki_asks: bool = False) -> None:
    """Stop all that runs; what is needed again starts again. With ``anki_asks``, Anki is about to close its windows
    and stays open if the user cancels that."""
    global _client, _closed, _engine_setup, _persistent_undo
    _closed = True
    if _engine_setup is not None:
        _engine_setup.close()
        _engine_setup = None
        if anki_asks and mw is not None:
            mw.progress.single_shot(ENGINE_START_DELAY_MS, _go_on_with_engine, False)
    editors = sys.modules.get(f"{__package__}.editor")
    if editors is not None:
        editors.stop_all()
    dialogs = sys.modules.get(f"{__package__}.dialog_host")
    if dialogs is not None:
        dialogs.host().shutdown(anki_asks=anki_asks)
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
    remove_output_dir()
