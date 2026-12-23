"""The user's language (F-UX-01)."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from snappy_audio_editor import l10n


@pytest.mark.parametrize(
    ("anki", "ours"),
    [
        ("en_US", "en"),
        ("en-GB", "en"),
        ("de", "de"),
        ("de-DE", "de"),
        ("ja", "ja"),
        ("ru_RU", "ru"),
        ("vi_VN", "vi"),
        ("zh-CN", "zh_CN"),
        ("zh", "zh_CN"),
        ("zh_TW", "zh_TW"),
        ("zh-HK", "zh_TW"),
        ("fr", "en"),
        ("ar_SA", "en"),
        ("", "en"),
    ],
)
def test_ankis_language_picks_the_catalog(anki: str, ours: str) -> None:
    assert l10n.supported(anki) == ours


def test_a_text_is_shown_in_the_users_language(monkeypatch: pytest.MonkeyPatch) -> None:
    assert l10n.tr("Undid: {0}", "Faster") == "Undid: Faster"
    monkeypatch.setattr(l10n, "language", lambda: "de")
    assert l10n.tr("Previous edit") == "Vorherige Bearbeitung"
    assert l10n.tr("Undid: {0}", "x{1}") == "Rückgängig gemacht: x{1}"
    assert l10n.tr("Not in the catalog¦here") == "Not in the catalog"


@pytest.mark.parametrize(
    ("config", "ours"),
    [({"language": "ja"}, "ja"), ({"language": ""}, "de"), ({"language": "fr"}, "de"), ({}, "de"), (None, "de")],
)
def test_the_language_chosen_in_settings_goes_before_ankis(
    monkeypatch: pytest.MonkeyPatch, config: dict[str, str] | None, ours: str
) -> None:
    """SPEC C15; read once, as Anki's own."""
    manager = SimpleNamespace(getConfig=lambda _package: config)
    monkeypatch.setitem(sys.modules, "aqt", SimpleNamespace(mw=SimpleNamespace(addonManager=manager)))
    monkeypatch.setitem(sys.modules, "anki", SimpleNamespace(lang=SimpleNamespace(current_lang="de")))
    l10n.language.cache_clear()
    try:
        assert l10n.language() == ours
    finally:
        l10n.language.cache_clear()
