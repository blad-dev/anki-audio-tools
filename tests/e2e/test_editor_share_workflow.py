"""Share: upload the field's file and copy the link (F-TB-09).

Ported from the original's e2e/test_editor_share_workflow.py; its `aqe-split-*` test ids are `sae-split-*`
here. The upload itself is faked: tests never reach Catbox.
"""

from __future__ import annotations

import threading
from pathlib import Path

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.editor_helpers import (
    basic_audio_note,
    button_selector,
    open_editor,
    status_js,
    three_audio_field_note,
    wait_for_single_controls,
)
from tests.e2e.helpers import click_selector, generate_tone, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure


def share_menu_selector(ord_: int = 0) -> str:
    return f'.sae-controls[data-sae-ord="{ord_}"] [data-sae-menu="share"]'


def share_preset_selector(target: str, ord_: int = 0) -> str:
    return f'[data-testid="sae-split-{ord_}-share-preset-{target}"]'


def fake_uploads(monkeypatch, url_for) -> list[tuple[str, str]]:
    uploads: list[tuple[str, str]] = []

    def fake_upload(path: Path, target: str, timeout_s: float = 60.0) -> str:
        assert timeout_s == 60.0
        uploads.append((path.name, target))
        return url_for(path, target)

    monkeypatch.setattr(import_runtime_addon_module(".file_sharing"), "upload_file", fake_upload)
    return uploads


def wait_for_clipboard(text: str, message: str) -> None:
    from aqt.qt import QApplication

    wait_for_condition(lambda: QApplication.clipboard().text() == text, timeout=15.0, message=message)


def test_share_button_uploads_to_litterbox_then_catbox_without_mutating_note(anki_mw, monkeypatch) -> None:
    urls = {
        "catbox": "https://files.catbox.moe/share123.mp3",
        "litterbox": "https://litterbox.catbox.moe/abc123/clip.mp3",
    }
    uploads = fake_uploads(monkeypatch, lambda _path, target: urls[target])
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_share_source.wav"
    generate_tone(source, 0.5)
    note = basic_audio_note(anki_mw, source.name)
    original_field = note.fields[0]
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        wait_for_clipboard(urls["litterbox"], "Litterbox share did not copy the expected URL")
        wait_for_js_condition(
            editor.web,
            status_js(),
            lambda value: value == f"Copied Litterbox link for {source.name}: {urls['litterbox']}",
            timeout=5.0,
        )

        click_selector(editor.web, share_menu_selector(), timeout=5.0)
        click_selector(editor.web, share_preset_selector("catbox"), timeout=5.0)
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        wait_for_clipboard(urls["catbox"], "Catbox share did not copy the expected URL")
        assert uploads == [(source.name, "litterbox"), (source.name, "catbox")]
        assert note.fields[0] == original_field
    finally:
        editor.set_note(None)
        parent.close()


def test_the_first_share_with_a_service_asks_first(anki_mw, monkeypatch) -> None:
    """SPEC C36: Cancel uploads nothing and frees the toolbar; after Share it never asks for that service again."""
    from PyQt6.QtWidgets import QApplication, QMessageBox

    uploads = fake_uploads(monkeypatch, lambda path, target: f"https://example.invalid/{target}/{path.name}")
    source = Path(anki_mw.col.media.dir()) / "editor_share_first.wav"
    generate_tone(source, 0.5)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, share_agreed=[])
    editor, parent = open_editor(anki_mw, note)

    def click_share_and_answer(target: str, answer: str) -> None:
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        found: list[QMessageBox] = []

        def asked() -> bool:
            found[:] = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
            return bool(found)

        wait_for_condition(asked, timeout=5.0, message="Share did not ask")
        assert source.name in found[0].text() and target in found[0].text()
        [button] = [each for each in found[0].buttons() if each.text().replace("&", "") == answer]
        button.click()

    try:
        wait_for_single_controls(editor, source.name)
        click_share_and_answer("Litterbox", "Cancel")
        wait_for_js_condition(editor.web, status_js(), lambda value: value == "Not shared.", timeout=5.0)
        assert uploads == []
        click_share_and_answer("Litterbox", "Share")
        wait_for_js_condition(editor.web, status_js(), lambda value: value and value.startswith("Copied"), timeout=5.0)
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        wait_for_condition(lambda: len(uploads) == 2, timeout=5.0, message="it asked again")
        click_selector(editor.web, share_menu_selector(), timeout=5.0)
        click_selector(editor.web, share_preset_selector("catbox"), timeout=5.0)
        click_share_and_answer("Catbox", "Share")
        wait_for_condition(lambda: len(uploads) == 3, timeout=5.0, message="Catbox got nothing")
        assert import_runtime_addon_module(".runtime").config()["share_agreed"] == ["litterbox", "catbox"]
    finally:
        editor.set_note(None)
        parent.close()


def test_share_button_uses_saved_default_target(anki_mw, monkeypatch) -> None:
    uploads = fake_uploads(monkeypatch, lambda path, target: f"https://example.invalid/{target}/{path.name}")
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_share_saved_default.wav"
    generate_tone(source, 0.5)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw, share_target="catbox")

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        wait_for_clipboard(
            f"https://example.invalid/catbox/{source.name}", "Share did not use the saved Catbox default"
        )
        assert uploads == [(source.name, "catbox")]
    finally:
        editor.set_note(None)
        parent.close()


def test_share_target_state_is_isolated_per_field(anki_mw, monkeypatch) -> None:
    uploads = fake_uploads(monkeypatch, lambda path, target: f"https://example.invalid/{target}/{path.name}")
    media_dir = Path(anki_mw.col.media.dir())
    one, two, three = (media_dir / f"editor_share_{name}.wav" for name in ("one", "two", "three"))
    for path in (one, two, three):
        generate_tone(path, 0.5)
    note = three_audio_field_note(anki_mw, (one.name, two.name, three.name))
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_js_condition(
            editor.web,
            "document.querySelectorAll('.sae-controls').length",
            lambda value: value == 3,
            timeout=10.0,
        )
        click_selector(editor.web, share_menu_selector(0), timeout=5.0)
        click_selector(editor.web, share_preset_selector("catbox", 0), timeout=5.0)
        click_selector(editor.web, button_selector("share", 0), timeout=5.0)
        wait_for_clipboard(f"https://example.invalid/catbox/{one.name}", "Field 0 did not keep the Catbox selection")
        wait_for_js_condition(editor.web, status_js(0), lambda value: value and value.startswith("Copied"), timeout=5.0)

        click_selector(editor.web, button_selector("share", 1), timeout=5.0)
        wait_for_clipboard(
            f"https://example.invalid/litterbox/{two.name}", "Field 1 should still use the default Litterbox target"
        )
        assert uploads == [(one.name, "catbox"), (two.name, "litterbox")]
    finally:
        editor.set_note(None)
        parent.close()


def test_a_failed_upload_says_why_and_unlocks_the_toolbar(anki_mw, monkeypatch) -> None:
    file_sharing = import_runtime_addon_module(".file_sharing")

    def failing_upload(path: Path, target: str, timeout_s: float = 60.0) -> str:
        raise file_sharing.FileSharingError("Upload failed with HTTP 503: slow down")

    monkeypatch.setattr(file_sharing, "upload_file", failing_upload)
    media_dir = Path(anki_mw.col.media.dir())
    source = media_dir / "editor_share_failure.wav"
    generate_tone(source, 0.5)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)

    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        wait_for_js_condition(
            editor.web,
            status_js(),
            lambda value: value == "AQE-SHARE-001: Share failed: Upload failed with HTTP 503: slow down",
            timeout=10.0,
        )
        wait_for_js_condition(
            editor.web, f"document.querySelector({button_selector('share')!r}).disabled", lambda value: value is False
        )
    finally:
        editor.set_note(None)
        parent.close()


def test_an_upload_that_hangs_does_not_hold_up_ankis_own_work(anki_mw, monkeypatch) -> None:
    """Not in the original's e2e. Anki runs its operations on the collection one after another, on one worker."""
    answer, asked, worked = threading.Event(), threading.Event(), threading.Event()
    url = "https://litterbox.catbox.moe/late/clip.mp3"

    def hang(_path: Path, _target: str) -> str:
        asked.set()
        assert answer.wait(20)
        return url

    fake_uploads(monkeypatch, hang)
    source = Path(anki_mw.col.media.dir()) / "editor_share_hangs.wav"
    generate_tone(source, 0.5)
    note = basic_audio_note(anki_mw, source.name)
    configure(anki_mw)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, source.name)
        click_selector(editor.web, button_selector("share"), timeout=5.0)
        wait_for_condition(asked.is_set, timeout=5.0, message="The upload did not start")
        anki_mw.taskman.run_in_background(worked.set)
        wait_for_condition(worked.is_set, timeout=5.0, message="The upload holds up Anki's own work")
        answer.set()
        wait_for_clipboard(url, "The late link was not copied")
    finally:
        answer.set()
        editor.set_note(None)
        parent.close()
