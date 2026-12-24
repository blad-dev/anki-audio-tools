"""The audio editor on the answer side of the card in review (F-REV, F-ENT-04, F-ENT-06).

editor.py runs it as it runs Anki's own editors, through ``ReviewerEditor``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from aqt import mw

from . import runtime
from .stand_in import StandIn

HIDE = "Hide audio editor"

_editor: ReviewerEditor | None = None
_visible = True  # the menus' Show and Hide, until Anki closes (F-REV-04)
_shown_by_hand = False  # although the setting is off


class ReviewerEditor(StandIn):
    """The answer's page and the card's note (F-REV-03)."""

    def __init__(self, reviewer: Any) -> None:
        self.reviewer = reviewer
        self._saves = 0

    @property
    def web(self) -> Any:
        return self.reviewer.web

    @property
    def note(self) -> Any | None:
        """The card's note while its answer shows. Results that come later than that find none and are dropped."""
        return self.reviewer.card.note() if _shows_answer(self.reviewer) else None

    def when_current(self, work: Callable[[], object], *, typed: bool) -> None:
        """The note may have been changed in Edit Current or the Browser since the card came."""
        if self.note is not None:
            self.reviewer.card.note(reload=True)
        work()

    def write(self) -> None:
        """Store the note, then have the card play the new file.

        The page needs a new answer only if the edit changed what it shows, which a sound's file name does not: the
        toolbar and its playback go on.
        """
        from aqt.operations.note import update_note

        card = self.reviewer.card
        before = card.answer()
        self._saves += 1
        save = self._saves

        @runtime.main_thread_work("reviewer_saved")
        def saved(_changes: object) -> None:
            if save != self._saves or self.reviewer.card is not card or not _shows_answer(self.reviewer):
                return
            card.load()
            if card.answer() != before:
                self.reviewer._showAnswer()

        update_note(parent=self.reviewer.mw, note=card.note()).success(saved).run_in_background(initiator=self.reviewer)


def editor_of(reviewer: Any) -> ReviewerEditor:
    global _editor
    if _editor is None or _editor.reviewer is not reviewer:
        _editor = ReviewerEditor(reviewer)
    return _editor


def on_card_will_show(text: str, card: Any, kind: str) -> str:
    """Give the answer its places for toolbars, and have the page fill them once Anki shows it."""
    if kind != "reviewAnswer":
        return text
    wanted = _requested()
    if not wanted and "data-sae-open" not in text:
        close()
        return text
    from . import editor as editor_glue
    from .editor_mount import audio_fields
    from .review_targets import fields_on_side, fields_with_button, placed_text

    assert mw is not None
    note = card.note()
    found = audio_fields(list(note.fields))
    shown = fields_with_button(text)
    if wanted:
        played = [tag.filename for tag in card.answer_av_tags() if hasattr(tag, "filename")]
        shown |= fields_on_side(found, text, played)
    found = [field for field in found if field["ord"] in shown]
    if not found:
        close()
        return text
    editor = editor_of(mw.reviewer)
    token, mount = editor_glue.open_note(editor, note, found)
    editor.web.eval(mount)
    return placed_text(text, token, {field["ord"] for field in found})


def close(*_args: Any) -> None:
    """The answer went away: the question or another screen shows."""
    if _editor is not None:
        from . import editor as editor_glue

        editor_glue.close(_editor)


def refresh(action: Any) -> None:
    """Bring a menu's Show/Hide audio editor up to date (F-ENT-04, F-ENT-06)."""
    assert mw is not None
    action.setText(_label())
    action.setEnabled(mw.reviewer.card is not None)


def _label() -> str:
    from .review_targets import SHOW

    return HIDE if _requested() and _reviewing_answer() else SHOW


@runtime.main_thread_work("reviewer_toggle")
def toggle() -> None:
    """Show or hide the editor for the rest of this Anki session (F-REV-04)."""
    global _shown_by_hand, _visible
    _visible = not (_requested() and _reviewing_answer())
    _shown_by_hand = _visible and not _setting()
    if _reviewing_answer():
        _show_again()


def on_setting_changed() -> None:
    """Settings, "Show editor controls while reviewing": for the answer on screen too, whatever the menu said before."""
    global _shown_by_hand, _visible
    before = _requested(not _setting())
    _shown_by_hand, _visible = False, True
    if _requested() != before:
        _show_again_when_free(0)


def _show_again_when_free(wait_ms: int) -> None:
    """Once the window that saved is done and nothing runs in the answer's editor: an edit or a recording ends first."""
    from .editor import RETRY_MS
    from .editor_session import later, session_of

    def show() -> None:
        session = session_of(_editor)
        if session is not None and session.busy:
            _show_again_when_free(RETRY_MS)
        elif _reviewing_answer():
            _show_again()

    later(wait_ms, show)


def _show_again() -> None:
    """The same answer with or without the editor. Nobody asked to hear it again."""
    assert mw is not None
    card: Any = mw.reviewer.card
    card.autoplay = lambda: False
    try:
        mw.reviewer._showAnswer()
    finally:
        del card.autoplay


def _setting() -> bool:
    return bool(runtime.config().get("enable_reviewer_editor", False))


def _requested(setting: bool | None = None) -> bool:
    return _visible and (_shown_by_hand or (_setting() if setting is None else setting))


def _reviewing_answer() -> bool:
    assert mw is not None
    return _shows_answer(mw.reviewer)


def _shows_answer(reviewer: Any) -> bool:
    return reviewer.card is not None and reviewer.state == "answer"
