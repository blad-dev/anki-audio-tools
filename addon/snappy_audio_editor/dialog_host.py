"""The pre-warmed hidden window for Settings, Batch and Export (D12, SPEC §5.3, P10).

One QDialog with an AnkiWebView is built in idle steps after startup and kept for the whole
session: closing hides it and the page clears its view, so every later open only shows it.
A web view's first page load costs Qt main-thread work: 10-15 ms for the first two of a session
on the reference desktop (XWayland, GPU), < 4 ms after that, 31-41 ms under xvfb in CI. So it
happens once per session, and so does the window's first show (3-4 ms on the desktop, 17 ms under
xvfb), off screen in the last idle step: both are P7 exceptions. If the window is in use, a second one is
built cold and destroyed when it closes. What a view does is its controller's: batch_dialog.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

from aqt import mw
from aqt.qt import QApplication, QDialog, QOpenGLContext, Qt, QUrl, QVBoxLayout
from aqt.webview import AnkiWebView

from . import runtime
from .text_size import fitted, size_percent

if TYPE_CHECKING:
    from .contracts import DialogCommand, DialogEvent, DialogView


SIZE = (720, 560)
MINIMUM = (680, 520)
logger = logging.getLogger(__name__)


class Controller(Protocol):
    """Answers a view's commands."""

    def on_command(self, dialog: HostDialog, command: DialogCommand) -> None: ...

    def on_close(self) -> None:
        """The window was closed, whatever is still running."""


class HostDialog(QDialog):
    """The window, built in short steps (P7: no step blocks the main thread > 4 ms)."""

    def __init__(self, *, pre_show: bool = False) -> None:
        super().__init__(mw)
        self.setWindowTitle("Snappy Audio Editor")
        self.resize(*SIZE)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.web: AnkiWebView | None = None
        self.loaded = False
        self.percent = 100
        self.in_use = False
        self.session_window = False  # the window kept for the session, not a second one
        self.opened_at: float | None = None
        self.controller: Controller | None = None
        self.may_close: Callable[[], bool] | None = None  # asked when the user closes the window
        self.once_closed: Callable[[], None] | None = None
        self._early: list[DialogView | DialogEvent] = []  # waits for the page of a window built cold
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
        # The native window now, so opening only shows it. Not by asking for its winId(): Qt then gives each part of
        # Anki's main window one as well, and on Wayland its menu bar is too large at an interface size such as 125%.
        self.create()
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
        # Not Anki's own "domDone": the blank page's can arrive late, and would count for this one.
        self.web.page().loadFinished.connect(self._on_loaded, Qt.ConnectionType.SingleShotConnection)
        self.web.stdHtml(
            "<main id='sae-dialog'></main>",
            js=[],  # no jQuery: the views are plain TypeScript
            head=f"<script src='{runtime.web_url('dialogs.js')}'></script>",
            context=self,
        )
        return True

    def _on_loaded(self, _ok: bool) -> None:
        self.loaded = True
        if self.web is not None:
            self.web.on_theme_did_change()  # it may have changed while the page loaded, which then has the old one
        if self.percent != 100 and self.web is not None:
            self.web.setZoomFactor(self.percent / 100)
        if self._steps:
            host().schedule_build(self)
        early, self._early = self._early, []
        for message in early:
            self.send(message)

    def enlarge(self, percent: int, size: tuple[int, int]) -> None:
        """The user's text size (SPEC C21). A window still being built gets it once it has its page."""
        self.percent = percent
        if self.loaded and self.web is not None and self.web.zoomFactor() != percent / 100:
            self.web.setZoomFactor(percent / 100)
        screen = (mw or self).screen()
        assert screen is not None
        room = screen.availableSize()
        self.resize(*fitted(size, percent, (room.width() * 9 // 10, room.height() * 9 // 10)))

    def show_view(self, view: DialogView, controller: Controller) -> None:
        self.controller = controller
        self.send(view)

    def send(self, message: DialogView | DialogEvent) -> None:
        """To the page; nothing once the window is closed, when the page has no view."""
        if self.controller is not None and not self.loaded:
            self._early.append(message)
        elif self.web is not None and self.controller is not None:
            data = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
            self.web.eval(f"__snappyDialog({data})")

    def _first_show(self) -> bool:
        if self.isVisible():  # opened meanwhile: the user's show already paid it
            return False
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.show()
        self.hide()
        self._stop_drawing()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        return False

    def _on_bridge(self, message: str) -> Any:
        if self.controller is not None and message.startswith("{"):
            command = json.loads(message)
            if command["cmd"] == "page-error":
                runtime.page_error(self.windowTitle(), command)
            else:
                logger.debug("command: %s", command["cmd"])
                runtime.main_thread_work("dialog_command")(self.controller.on_command)(self, command)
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

    @staticmethod
    def _stop_drawing() -> None:
        """This window stays, hidden, and OpenGL (Linux) would go on pointing at it. Any page of Anki's that is deleted
        makes that window the current one again, which fails for a hidden one, and Qt then aborts Anki."""
        context = QOpenGLContext.currentContext()
        if context is not None:
            context.doneCurrent()  # whoever draws next makes its own window the current one

    def closeWithCallback(self, callback: Callable[[], None]) -> None:  # noqa: N802 (Anki calls it)
        """Anki wants to quit or to change the profile, and goes on with ``callback`` once this window is closed."""
        self.once_closed = callback
        self.reject()

    def reject(self) -> None:
        """Esc, the title bar's button, Cancel."""
        if self.may_close is None or self.may_close():
            super().reject()

    def done(self, result: int) -> None:
        super().done(result)  # hidden first: nobody sees the page clear its view
        self._stop_drawing()
        self.run_js("window.__snappyDialogClosed&&__snappyDialogClosed()")
        controller, self.controller = self.controller, None
        self.may_close = None
        self._early = []
        self.in_use = False
        if controller is not None:
            controller.on_close()
        host().closed(self)
        once_closed, self.once_closed = self.once_closed, None
        if once_closed is not None:
            once_closed()


class DialogHost:
    def __init__(self) -> None:
        self._kept: HostDialog | None = None  # the session's window
        self._shown: list[HostDialog] = []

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

    def open(
        self,
        title: str,
        view: DialogView | None = None,
        controller: Controller | None = None,
        *,
        over: Any = None,
        size: tuple[int, int] | None = None,
    ) -> HostDialog:
        """Show the window. ``over``: the window it stands over and blocks, with all the others, until it is closed. Not
        given, it is the one that blocks all others now, such as Anki's list of add-ons: this one would freeze under it.
        ``size``: the least it may have, for a view that needs more than the others."""
        dialog = self._kept
        if dialog is None or dialog.in_use:
            # cold: shown now, its page follows in idle steps (≤ 150 ms)
            dialog = HostDialog()
            if self._kept is None:
                self._kept = dialog
                dialog.session_window = True
            self.schedule_build(dialog)
        dialog.in_use = True
        self._shown.append(dialog)
        dialog.opened_at = time.perf_counter()
        dialog.setWindowTitle(title)
        dialog.setMinimumSize(*(size or MINIMUM))
        dialog.enlarge(size_percent(runtime.config()), size or SIZE)
        if view is not None and controller is not None:
            dialog.show_view(view, controller)
        self._show(dialog, over or QApplication.activeModalWidget())
        return dialog

    def to_front(self, dialog: HostDialog) -> None:
        """An open window, which another one may block by now."""
        blocking = QApplication.activeModalWidget()
        if blocking is not None and blocking is not dialog:
            dialog.hide()  # Qt takes a new modality only at the next show
            self._show(dialog, blocking)
        dialog.raise_()
        dialog.activateWindow()

    @staticmethod
    def _show(dialog: HostDialog, over: Any) -> None:
        dialog.setWindowModality(Qt.WindowModality.NonModal if over is None else Qt.WindowModality.ApplicationModal)
        handle, below = dialog.windowHandle(), (over or mw).windowHandle()
        if handle is not None and below is not None:
            handle.setTransientParent(below)
        dialog.show()
        dialog.raise_()

    def closed(self, dialog: HostDialog) -> None:
        """Keep the session's window (hidden, its page clears its view); destroy any other."""
        if dialog in self._shown:
            self._shown.remove(dialog)
        if dialog is not self._kept:
            self._destroy(dialog)

    def discard(self) -> None:
        """Destroy the session's window; the next open builds one cold (perf tests)."""
        dialog, self._kept = self._kept, None
        if dialog is not None:
            self._destroy(dialog)

    def shutdown(self, *, anki_asks: bool = False) -> None:
        """Anki closes, or another profile opens: whatever runs stops, and no window stays on the old collection. A
        window with a question of its own is left to Anki, which closes it next (``closeWithCallback``)."""
        for dialog in list(self._shown):
            if not anki_asks or dialog.may_close is None:
                dialog.done(0)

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
