"""What the buttons do with a file as it is: source info, folder, share."""

from __future__ import annotations

import threading
import weakref
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import file_reveal, file_sharing, runtime
from .contracts import SHARE_TARGET_VALUES
from .errors import (
    AQE_FILE_REVEAL_FAILED,
    AQE_MEDIA_REFERENCED_AUDIO_MISSING,
    AQE_SHARE_FAILED,
)
from .field_session import FieldSession
from .l10n import tr
from .operations import (
    share_status,
    source_info_text,
)

if TYPE_CHECKING:
    pass
from .editor_session import (
    REFERENCED_AUDIO_MISSING,
    EditorSession,
    log,
    media_dir,
    send,
    send_aside,
    send_error,
    send_status,
    session_of,
)

SHARE_INVALID_TARGET = tr("Unsupported share target.")
SOURCE_INFO_FAILED = tr("Could not inspect source info.")


def source_info(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    """Probe the field's current file for the Compress popover (F-TB-12); the page shows the answer."""
    path = media_dir() / fs.current_filename
    editor_ref = weakref.ref(editor)

    def describe(reply: dict[str, Any]) -> dict[str, Any]:  # reader thread: stat stays off the main thread
        probe = reply.get("ok")
        if not isinstance(probe, dict):
            return {}
        try:
            size = path.stat().st_size
        except OSError:
            return {}
        return {"text": source_info_text(probe.get("bit_rate"), probe.get("sample_rate"), probe.get("channels"), size)}

    def done(described: dict[str, Any]) -> None:
        text = described.get("text")
        editor = editor_ref()
        if editor is None or session_of(editor) is not session:
            return
        event = {"type": "source-info", "note": session.token, "ord": fs.ord, "file": fs.index}
        send(editor, {**event, "text": text or SOURCE_INFO_FAILED, "error": text is None})  # type: ignore[typeddict-item]

    runtime.client().request("probe", {"path": str(path)}, callback=done, lane="background", on_reply=describe)


def file_of(session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> Path:
    """What Folder and Share are about: the field's current file, or one of its recordings (F-TB-23, F-TB-24)."""
    if "take" in command:  # no file for an unknown one: never the clip in the place of a recording
        return session.takes.get(fs.ord, {}).get(str(command["take"]), Path())
    return media_dir() / fs.current_filename


def reveal(editor: Any, session: EditorSession, fs: FieldSession, path: Path) -> None:
    """Show ``path``, a file of the field's, in the file manager (F-TB-08)."""
    name = path.name
    try:
        file_reveal.reveal(path)
    except FileNotFoundError:
        send_aside(editor, session.token, fs.ord, REFERENCED_AUDIO_MISSING, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
    except file_reveal.RevealError as exc:
        send_aside(editor, session.token, fs.ord, str(exc), AQE_FILE_REVEAL_FAILED)
    else:
        send_aside(editor, session.token, fs.ord, tr("Showing {0} in folder", name))


def share(editor: Any, session: EditorSession, fs: FieldSession, path: Path, target: object) -> None:
    """Upload ``path``, a file of the field's, then copy the link (F-TB-09).

    On a thread of its own, as in the original: a silent server would hold Anki's workers, which its other operations
    and its end wait for.
    """
    assert mw is not None
    taskman = mw.taskman
    if not isinstance(target, str) or target not in SHARE_TARGET_VALUES:
        send_error(editor, session.token, fs.ord, SHARE_INVALID_TARGET, AQE_SHARE_FAILED)
        return
    if not path.is_file():
        send_error(editor, session.token, fs.ord, REFERENCED_AUDIO_MISSING, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
        return
    session.sharing = True
    editor_ref = weakref.ref(editor)

    def done(future: Any) -> None:
        session.sharing = False
        editor = editor_ref()
        current = editor is not None and session_of(editor) is session
        try:
            url = future.result()
        except Exception as exc:  # the upload's failure is the user's status, whatever it was
            log.info("share failed: %s", exc)
            if current:
                send_error(editor, session.token, fs.ord, tr("Share failed: {0}", exc), AQE_SHARE_FAILED)
            return
        from aqt.qt import QApplication

        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(url)
        if current:
            text = share_status(target, path.name, url, copied=clipboard is not None)
            send_status(editor, session.token, fs.ord, "info", text)

    def upload() -> None:
        future: Future[str] = Future()
        try:
            future.set_result(file_sharing.upload_file(path, target))
        except Exception as error:
            future.set_exception(error)
        taskman.run_on_main(lambda: done(future))

    def answered(agreed: bool) -> None:
        if agreed:
            threading.Thread(target=upload, name="snappy-share", daemon=True).start()
            return
        session.sharing = False
        editor = editor_ref()
        if editor is not None and session_of(editor) is session:
            send_status(editor, session.token, fs.ord, "info", tr("Not shared."))

    from .share_notice import ask_before_sharing

    ask_before_sharing(path.name, target, editor.web.window(), answered)
