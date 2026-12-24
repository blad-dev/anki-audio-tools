"""Where the offer about recordings says that Anki brings files back from its trash."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from addon.snappy_audio_editor import recordings_offer


@pytest.mark.parametrize(
    ("tools", "check", "shown"),
    [
        ("&Tools", "Check &Media", "Tools → Check Media"),
        ("工具(&T)", "检查媒体(&M)", "工具 → 检查媒体"),
        ("&Extras", "&Medien überprüfen...", "Extras → Medien überprüfen..."),
    ],
)
def test_ankis_menu_is_named_without_its_keys(
    monkeypatch: pytest.MonkeyPatch, tools: str, check: str, shown: str
) -> None:
    aqt = SimpleNamespace(tr=SimpleNamespace(qt_accel_tools=lambda: tools, qt_accel_check_media=lambda: check))
    monkeypatch.setitem(__import__("sys").modules, "aqt.utils", aqt)
    assert recordings_offer._check_media() == shown
