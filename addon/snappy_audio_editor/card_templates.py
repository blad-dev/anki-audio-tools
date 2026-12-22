"""Card Templates: a hint about the reviewer's template filter, and a button that adds it (F-ENT-07)."""

from __future__ import annotations

from typing import Any

from aqt.qt import QDialog, QLabel, QPushButton, Qt, qconnect
from aqt.utils import openLink

from .errors import SITE
from .review_targets import FILTER

ADD = "Add audio Editor"
VIDEO = f"{SITE}go/video-template-audio-panel/"
HINT = (
    f"Snappy Audio Editor: add <code>{{{{{FILTER}:FieldName}}}}</code> to this card template to place the audio "
    f'editor exactly there. <a href="{VIDEO}">Watch the setup video</a>.'
)
STYLING = 2  # the window's third tab


def on_card_layout_will_show(window: Any) -> None:
    form = window.tform
    hint = QLabel(HINT, form.template_box)
    hint.setObjectName("snappyTemplateHint")
    hint.setWordWrap(True)
    hint.setTextFormat(Qt.TextFormat.RichText)
    hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    qconnect(hint.linkActivated, openLink)
    form.verticalLayout.insertWidget(form.verticalLayout.indexOf(form.edit_area), hint)

    button = QPushButton(ADD)
    button.setObjectName("snappyTemplateAdd")
    button.setAutoDefault(False)
    qconnect(button.clicked, lambda: _add(window))
    window.buttons.insertWidget(window.buttons.indexOf(window.add_field_button) + 1, button)

    def sync() -> None:
        button.setHidden(window.current_editor_index == STYLING)

    for tab in (form.front_button, form.back_button, form.style_button):
        qconnect(tab.clicked, sync)
    sync()


def _add(window: Any) -> None:
    name = _choose_field(window)
    if name is None:
        return
    area = window.tform.edit_area
    text = area.toPlainText()
    if text and not text.endswith("\n"):
        text += "\n"
    area.setPlainText(f"{text}{{{{{FILTER}:{name}}}}}\n")
    window.change_tracker.mark_basic()
    window.write_edits_to_template_and_redraw()


def _choose_field(window: Any) -> str | None:
    """Anki's Add Field dialog, without its font and size."""
    import aqt.forms
    from aqt.utils import disable_help_button

    names = [field["name"] for field in window.model["flds"]]
    dialog = QDialog(window)
    form = aqt.forms.addfield.Ui_Dialog()
    form.setupUi(dialog)  # type: ignore[no-untyped-call]
    dialog.setWindowTitle(ADD)
    disable_help_button(dialog)
    form.fields.addItems(names)
    form.fields.setCurrentRow(0)
    for unused in (form.font, form.label_2, form.size, form.label_3):
        unused.hide()
    row = form.fields.currentRow() if dialog.exec() else -1
    return names[row] if row >= 0 else None
