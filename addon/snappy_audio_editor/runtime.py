"""Process-wide state in Anki: the engine client, the dialog host, paths and test-mode timing."""

from __future__ import annotations

import functools
import os
import platform
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from aqt import mw

from .engine_client import EngineClient

ENGINE_VERSION = "0.1.0"
ENGINE_START_DELAY_MS = 300
DIALOG_HOST_DELAY_MS = 3000
TEST_MODE = os.environ.get("SNAPPY_TEST_MODE") == "1"
ADDON_DIR = Path(__file__).resolve().parent
PACKAGE = __name__.split(".")[0]

F = TypeVar("F", bound=Callable[..., Any])

# Main-thread work of the add-on, recorded in test mode for P7: (name, milliseconds).
MAIN_THREAD_WORK: list[tuple[str, float]] = []

_client: EngineClient | None = None
_output_dir: Path | None = None


def main_thread_work(name: str) -> Callable[[F], F]:
    """Record how long a main-thread entry point runs, in test mode only."""

    def decorate(fn: F) -> F:
        if not TEST_MODE:
            return fn

        @functools.wraps(fn)
        def timed(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                MAIN_THREAD_WORK.append((name, (time.perf_counter() - started) * 1000))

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


def web_url(name: str) -> str:
    assert mw is not None
    return f"/_addons/{mw.addonManager.addonFromModule(__name__)}/web/{name}"


def output_dir() -> Path:
    """Where the engine renders; Python then adds the files through Anki's media API."""
    global _output_dir
    if _output_dir is None:
        _output_dir = Path(tempfile.mkdtemp(prefix="snappy-render-"))
    return _output_dir


def run_on_main(fn: Callable[[], None]) -> None:
    assert mw is not None
    mw.taskman.run_on_main(main_thread_work("engine-callback")(fn))


def client() -> EngineClient:
    """The engine client, started now if Anki has not gone idle yet."""
    global _client
    if _client is None:
        _client = EngineClient([str(engine_path())], run_on_main=run_on_main)
        _client.start()
    return _client


@main_thread_work("main_window_did_init")
def on_main_window_did_init() -> None:
    assert mw is not None
    _add_tools_menu()
    mw.progress.single_shot(ENGINE_START_DELAY_MS, _start_engine, False)
    mw.progress.single_shot(DIALOG_HOST_DELAY_MS, _prepare_dialog_host, False)


def _start_engine() -> None:
    client()


def _add_tools_menu() -> None:
    from aqt.qt import QMenu

    assert mw is not None
    menu = QMenu("Snappy Audio Editor", mw)
    action = menu.addAction("Settings")
    assert action is not None
    action.triggered.connect(lambda: open_dialog("Settings"))
    mw.form.menuTools.addMenu(menu)


def open_dialog(view: str) -> Any:
    from . import dialog_host

    return dialog_host.host().open(view)


def _prepare_dialog_host() -> None:
    from . import dialog_host

    dialog_host.host().prepare()


def shutdown() -> None:
    global _client
    if _client is not None:
        _client.stop()
        _client = None
