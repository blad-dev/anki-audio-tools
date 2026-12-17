"""The pre-warmed hidden window for Settings, Batch and Export (D12, SPEC §5.3, P10).

One hidden QDialog with an AnkiWebView loads dialogs.js while Anki is idle. Opening a view
shows it. If it is already in use, a second one is built cold and a new hidden one is
prepared at the next idle time. M0 has no views yet: the window is empty.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from aqt import mw
from aqt.qt import QDialog, Qt, QUrl, QVBoxLayout
from aqt.webview import AnkiWebView

from . import runtime

TITLE = "Snappy Audio Editor"


class HostDialog(QDialog):
    """The window, built in short steps (P7: no step blocks the main thread > 4 ms)."""

    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle(TITLE)
        self.resize(720, 560)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.web: AnkiWebView | None = None
        self.loaded = False
        self.in_use = False
        self.opened_at: float | None = None
        # A web view's first navigation costs Qt 3-4 ms of main-thread work, the page after it
        # about 1 ms: so about:blank first, as its own step, and the page once that has loaded.
        self._steps: list[Callable[[], bool]] = [self._build_web, self._create_window, self._start_page, self._load]

    def build_next(self) -> str:
        """Run the next build step on the main thread: "next", "wait" (for a load) or "done"."""
        if not self._steps:
            return "done"
        step = self._steps.pop(0)
        waits = runtime.main_thread_work(f"dialog_host{step.__name__}")(step)()
        return "wait" if waits else "next" if self._steps else "done"

    def stop_building(self) -> None:
        self._steps.clear()

    def _build_web(self) -> bool:
        self.web = AnkiWebView(parent=self)
        self._layout.addWidget(self.web)
        self.web.set_bridge_command(self._on_bridge, self)
        return False

    def _create_window(self) -> bool:
        self.winId()  # the native window now, so opening only shows it
        return False

    def _start_page(self) -> bool:
        assert self.web is not None
        self.web.page().loadFinished.connect(self._on_blank_loaded, Qt.ConnectionType.SingleShotConnection)
        self.web.load(QUrl("about:blank"))
        return True

    def _on_blank_loaded(self, _ok: bool) -> None:
        if self._steps:
            host().schedule_build(self)

    def _load(self) -> bool:
        assert self.web is not None
        self.web.stdHtml(
            "<main id='sae-dialog'></main>",
            js=[],  # no jQuery: the views are plain TypeScript
            head=f"<script src='{runtime.web_url('dialogs.js')}'></script>",
            context=self,
        )
        self.web.evalWithCallback("1", lambda _value: setattr(self, "loaded", True))
        return False

    def _on_bridge(self, message: str) -> Any:
        return None

    def run_js(self, expr: str, callback: Callable[[Any], None] | None = None) -> None:
        if self.web is None:  # still being built: no page yet
            if callback is not None:
                callback(None)
            return
        if callback is None:
            self.web.eval(expr)
        else:
            self.web.evalWithCallback(expr, callback)

    def done(self, result: int) -> None:
        self.in_use = False
        super().done(result)
        host().release(self)


class DialogHost:
    def __init__(self) -> None:
        self._ready: HostDialog | None = None

    def prepare(self) -> None:
        """Build the hidden window in idle steps if none is waiting."""
        if self._ready is None:
            self._ready = HostDialog()
            self.schedule_build(self._ready)

    def schedule_build(self, dialog: HostDialog) -> None:
        assert mw is not None
        mw.progress.single_shot(0, lambda: self._build_step(dialog), False)

    def _build_step(self, dialog: HostDialog) -> None:
        if dialog.build_next() == "next":
            self.schedule_build(dialog)

    def is_ready(self) -> bool:
        return self._ready is not None and self._ready.loaded

    def open(self, view: str) -> HostDialog:
        dialog = self._ready
        self._ready = None
        if dialog is None:
            dialog = HostDialog()  # cold: shown now, its page follows in idle steps (≤ 150 ms)
            self.schedule_build(dialog)
        dialog.in_use = True
        dialog.opened_at = time.perf_counter()
        dialog.setWindowTitle(f"{TITLE} — {view}")
        dialog.show()
        dialog.raise_()
        assert mw is not None
        mw.progress.single_shot(runtime.DIALOG_HOST_DELAY_MS, self.prepare, False)
        return dialog

    def release(self, dialog: HostDialog) -> None:
        dialog.stop_building()
        if dialog.web is not None:
            dialog.web.cleanup()
        dialog.deleteLater()


_host: DialogHost | None = None


def host() -> DialogHost:
    global _host
    if _host is None:
        _host = DialogHost()
    return _host
