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
from aqt.qt import QDialog, QVBoxLayout
from aqt.webview import AnkiWebView

from . import runtime

TITLE = "Snappy Audio Editor"


class HostDialog(QDialog):
    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle(TITLE)
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.web = AnkiWebView(parent=self)
        layout.addWidget(self.web)
        self.loaded = False
        self.in_use = False
        self.opened_at: float | None = None
        self.web.set_bridge_command(self._on_bridge, self)
        self.web.stdHtml(
            "<main id='sae-dialog'></main>",
            head=f"<script src='{runtime.web_url('dialogs.js')}'></script>",
            context=self,
        )
        self.web.evalWithCallback("1", lambda _value: setattr(self, "loaded", True))

    def _on_bridge(self, message: str) -> Any:
        return None

    def run_js(self, expr: str, callback: Callable[[Any], None] | None = None) -> None:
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
        """Build the hidden window if none is waiting."""
        if self._ready is None:
            self._ready = HostDialog()

    def is_ready(self) -> bool:
        return self._ready is not None and self._ready.loaded

    @runtime.main_thread_work("dialog_host.open")
    def open(self, view: str) -> HostDialog:
        dialog = self._ready
        self._ready = None
        if dialog is None:
            dialog = HostDialog()  # cold: ≤ 150 ms
        dialog.in_use = True
        dialog.opened_at = time.perf_counter()
        dialog.setWindowTitle(f"{TITLE} — {view}")
        dialog.show()
        dialog.raise_()
        assert mw is not None
        mw.progress.single_shot(runtime.DIALOG_HOST_DELAY_MS, self.prepare, False)
        return dialog

    def release(self, dialog: HostDialog) -> None:
        dialog.web.cleanup()
        dialog.deleteLater()


_host: DialogHost | None = None


def host() -> DialogHost:
    global _host
    if _host is None:
        _host = DialogHost()
    return _host
