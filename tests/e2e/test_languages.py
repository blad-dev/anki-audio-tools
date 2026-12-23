"""Anki in another language (F-UX-01): the pages come in it."""

from __future__ import annotations

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.cursor_helpers import real_clip
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor
from tests.e2e.helpers import trusted_pointer_to_selector, wait_for_condition, wait_for_js_condition
from tests.e2e.playback_helpers import configure


def test_the_editor_and_the_settings_are_in_ankis_language(anki_mw, monkeypatch) -> None:
    runtime = import_runtime_addon_module(".runtime")
    host = import_runtime_addon_module(".dialog_host").host()
    monkeypatch.setattr(runtime, "language", lambda: "de")
    configure(anki_mw, visible_editor_buttons=["aqe:play"])  # without Settings its tab warns, with a picture
    note = basic_audio_note(anki_mw, real_clip(anki_mw, name="german.ogg").name)
    editor, parent = open_editor(anki_mw, note)
    try:
        play = button_selector("play")
        wait_for_js_condition(editor.web, f"!!document.querySelector({play!r})", bool, timeout=10.0)
        # The tooltips and the menus are in a script of their own, which comes with the pointer.
        trusted_pointer_to_selector(editor.web, play, click=False)
        tooltip = "document.querySelector('.sae-tooltip:not([hidden])')?.textContent ?? ''"
        wait_for_js_condition(editor.web, tooltip, lambda text: "abspielen" in text, timeout=10.0)
        menu = "document.querySelector('[data-sae-menu=\"play\"]')"
        editor.web.eval(f"{menu}.click()")
        text = "document.querySelector('.sae-popover')?.textContent ?? ''"
        wait_for_js_condition(editor.web, text, lambda shown: "Wiederhol" in shown, timeout=10.0)
    finally:
        editor.set_note(None)
        parent.close()
    host.discard()
    runtime.open_settings()
    dialog = host._kept
    try:
        title = "document.querySelector('h1')?.textContent"
        wait_for_js_condition(dialog, title, lambda shown: shown and shown.startswith("Einstellungen"), timeout=10.0)
        # The pictures are not in the language's folder.
        dialog.run_js("document.querySelector('[data-testid=settings-tab-general]')?.click()")
        pictures = "[...document.querySelectorAll('img')].map((image) => image.src)"
        found = wait_for_js_condition(dialog, pictures, lambda found: bool(found), timeout=5.0)
        assert all("/web/" in src and "/web/de/" not in src for src in found), found
    finally:
        dialog.close()
        host.discard()
        monkeypatch.undo()
        host.prepare()
        wait_for_condition(host.is_ready, timeout=20.0, message="the kept window")


def test_a_language_chosen_in_settings_goes_before_ankis(anki_mw, monkeypatch) -> None:
    """SPEC C15. It is read once, when Anki starts: here the cache is emptied instead."""
    l10n = import_runtime_addon_module(".l10n")
    runtime = import_runtime_addon_module(".runtime")
    assert l10n.language() == "en"
    configure(anki_mw, language="vi")
    assert l10n.language() == "en", "only after a restart, not half of the add-on at once"
    l10n.language.cache_clear()
    try:
        assert l10n.language() == "vi"
        assert "/vi/" in runtime.web_url("editor-core.js")
    finally:
        configure(anki_mw, language="")
        l10n.language.cache_clear()
    assert l10n.language() == "en"


def test_the_dialogs_read_from_right_to_left_where_anki_does(anki_mw, monkeypatch) -> None:
    from anki import lang

    host = import_runtime_addon_module(".dialog_host").host()
    monkeypatch.setattr(lang, "current_lang", "ar")
    host.discard()
    host.prepare()
    wait_for_condition(host.is_ready, timeout=20.0, message="the kept window")
    try:
        wait_for_js_condition(host._kept, "document.documentElement.dir", lambda found: found == "rtl", timeout=5.0)
    finally:
        monkeypatch.undo()
        host.discard()
        host.prepare()
        wait_for_condition(host.is_ready, timeout=20.0, message="the kept window")
