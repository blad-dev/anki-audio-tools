"""Low-level editor webview bridge helpers."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def main(editor: Any, callback: Any) -> None:
    """Run a callback on Anki's main thread."""
    editor.mw.taskman.run_on_main(callback)


def eval_js(editor: Any, script: str) -> None:
    """Evaluate JavaScript unless the editor was closed in the meantime.

    Anki sets ``editor.web`` to ``None`` on close, while background work started
    from that editor can still finish and report back.
    """
    if getattr(editor, "web", None) is None:
        logger.debug("skipped frontend update: editor is closed")
        return
    editor.web.eval(script)


def eval_with_callback(editor: Any, expression: str, callback: Any) -> None:
    """Evaluate JavaScript and deliver the result to a Python callback."""
    if getattr(editor, "web", None) is None:
        logger.debug("skipped frontend query: editor is closed")
        return
    if hasattr(editor.web, "evalWithCallback"):
        editor.web.evalWithCallback(expression, callback)
        return
    page = editor.web.page() if hasattr(editor.web, "page") else None
    if page is not None and hasattr(page, "runJavaScript"):
        page.runJavaScript(expression, callback)
