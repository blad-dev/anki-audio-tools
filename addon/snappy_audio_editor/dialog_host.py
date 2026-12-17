"""The pre-warmed hidden window for Settings, Batch and Export (D12, SPEC §5.3, P10).

One QDialog with an AnkiWebView is built in idle steps after startup and kept for the whole
session: closing hides it and the page clears its view, so every later open only shows it.
A web view's first page load costs Qt main-thread work: 10-15 ms for the first two of a session
on the reference desktop (XWayland, GPU), < 4 ms after that, 31-41 ms under xvfb in CI. So it
happens once per session, and so does the window's first show (3-4 ms on the desktop, 17 ms under
xvfb), off screen in the last idle step: both are P7 exceptions. If the window is in use, a second one is
built cold and destroyed when it closes. M0 has no views yet: the window is empty.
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

    def __init__(self, *, pre_show: bool = False) -> None:
        super().__init__(mw)
        self.setWindowTitle(TITLE)
        self.resize(720, 560)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.web: AnkiWebView | None = None
        self.loaded = False
        self.in_use = False
        self.session_window = False  # the window kept for the session, not a second one
        self.opened_at: float | None = None
        # A web view's first navigation costs Qt 3-4 ms of main-thread work, the page after it
        # about 1 ms: so about:blank first, as its own step, and the page once that has loaded.
        self._steps: list[Callable[[], bool]] = [self._build_web, self._create_window, self._start_page, self._load]
        if pre_show:  # a window's first show costs Qt 3-17 ms (surfaces, compositor): pay it while idle
            self._steps.append(self._first_show)

    def build_next(self) -> str:
        """Run the next build step on the main thread: "next", "wait" (for a load) or "done"."""
        if not self._steps:
            return "done"
        step = self._steps.pop(0)
        kind = "" if self.session_window else "_extra"  # P7 exempts only the session window's page load
        waits = runtime.main_thread_work(f"dialog_host{kind}{step.__name__}")(step)()
        return "wait" if waits else "next" if self._steps else "done"

    @property
    def built(self) -> bool:
        return self.loaded and not self._steps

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

    def _first_show(self) -> bool:
        if self.isVisible():  # opened meanwhile: the user's show already paid it
            return False
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.show()
        self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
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
        host().closed(self)


class DialogHost:
    def __init__(self) -> None:
        self._kept: HostDialog | None = None  # the session's window

    def prepare(self) -> None:
        """Build the session's window in idle steps, once."""
        if self._kept is None:
            self._kept = HostDialog(pre_show=True)
            self._kept.session_window = True
            self.schedule_build(self._kept)

    def schedule_build(self, dialog: HostDialog) -> None:
        assert mw is not None
        mw.progress.single_shot(0, lambda: self._build_step(dialog), False)

    def _build_step(self, dialog: HostDialog) -> None:
        if dialog.build_next() == "next":
            self.schedule_build(dialog)

    def is_ready(self) -> bool:
        """True when an open would only show a loaded window."""
        return self._kept is not None and self._kept.built and not self._kept.in_use

    def open(self, view: str) -> HostDialog:
        dialog = self._kept
        if dialog is None or dialog.in_use:
            # cold: shown now, its page follows in idle steps (≤ 150 ms)
            dialog = HostDialog()
            if self._kept is None:
                self._kept = dialog
                dialog.session_window = True
            self.schedule_build(dialog)
        dialog.in_use = True
        dialog.opened_at = time.perf_counter()
        dialog.setWindowTitle(f"{TITLE} — {view}")
        dialog.show()
        dialog.raise_()
        return dialog

    def closed(self, dialog: HostDialog) -> None:
        """Keep the session's window (hidden, its page clears its view); destroy any other."""
        if dialog is not self._kept:
            self._destroy(dialog)

    def discard(self) -> None:
        """Destroy the session's window; the next open builds one cold (perf tests)."""
        dialog, self._kept = self._kept, None
        if dialog is not None:
            self._destroy(dialog)

    def _destroy(self, dialog: HostDialog) -> None:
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
