"""The notice before the first upload to a service (SPEC C36)."""

from __future__ import annotations

import pytest
from snappy_audio_editor.share_notice import agreed_targets, notice


@pytest.mark.parametrize(
    ("saved", "agreed"),
    [(None, []), ("litterbox", []), ([], []), (["litterbox"], ["litterbox"]), (["elsewhere", 3, "catbox"], ["catbox"])],
)
def test_only_the_services_we_know_count(saved: object, agreed: list[str]) -> None:
    assert agreed_targets({"share_agreed": saved}) == agreed


def test_it_says_where_the_file_goes_and_for_how_long() -> None:
    short, long = notice("word.mp3", "litterbox"), notice("word.mp3", "catbox")
    assert "“word.mp3” will be uploaded to Litterbox" in short
    assert "about 3 days" in short
    assert "uploaded to Catbox" in long
    assert "you cannot delete it" in long
