"""The user's language (F-UX-01): what a user reads is looked up by its English text in `locales/`.

The pages have their own catalogs (`ui/locales/`) and a build per language (`ui/l10n.mjs`). Pure but for asking Anki."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

ENGLISH = "en"
LANGUAGES = frozenset({"de", ENGLISH, "ja", "ru", "vi", "zh_CN", "zh_TW"})
LOCALES = Path(__file__).parent / "locales"


def tr(text: str, *values: object) -> str:
    """``text`` in Anki's language, with ``values`` for its {0}, {1}… A text that needs two translations names which
    one is meant after a ¦."""
    found = _catalog(language()).get(text, text).partition("¦")[0]
    return found.format(*values) if values else found


@cache
def language() -> str:
    """Anki changes its language only when it is started again."""
    try:
        from anki import lang
    except ImportError:
        return ENGLISH
    return supported(lang.current_lang)


def supported(anki_language: str) -> str:
    """The catalog for one of Anki's languages, as the original chose it."""
    name = anki_language.replace("-", "_")
    if name in LANGUAGES:
        return name
    if name.startswith(("zh_TW", "zh_HK")):
        return "zh_TW"
    base = name.partition("_")[0]
    return "zh_CN" if name == "zh" else base if base in LANGUAGES else ENGLISH


@cache
def _catalog(name: str) -> dict[str, str]:
    if name == ENGLISH:
        return {}
    found: dict[str, str] = json.loads((LOCALES / f"{name}.json").read_text(encoding="utf-8"))
    return found
