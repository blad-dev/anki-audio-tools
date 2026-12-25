"""Sound reference parsing and replacement (F-FLD-01..03); ported from main:tests/test_sound_refs.py."""

from __future__ import annotations

import pytest
from snappy_audio_editor.errors import UnsupportedAudioError
from snappy_audio_editor.sound_refs import (
    SUPPORTED_AUDIO_EXTENSIONS,
    add_sound,
    find_sound_references,
    insert_sound_after,
    is_supported_audio_filename,
    replace_sound_reference,
    safe_media_basename,
    select_first_sound_reference,
    supported_sound_references,
    without_last_sound,
)

COMMON_AUDIO_EXTENSIONS = (".aac", ".flac", ".m4a", ".mp3", ".oga", ".ogg", ".opus", ".wav", ".webm")


def test_detects_sound_reference_inside_html() -> None:
    selection = select_first_sound_reference("<div>before [sound:sentence.mp3] after</div>")

    assert selection.selected is not None
    assert selection.selected.tag == "[sound:sentence.mp3]"
    assert selection.selected.filename == "sentence.mp3"
    assert selection.has_multiple is False


def test_detects_utf_sound_reference_inside_html() -> None:
    selection = select_first_sound_reference("<div>before [sound:Даии_青山 voice.OPUS] after</div>")

    assert selection.selected is not None
    assert selection.selected.tag == "[sound:Даии_青山 voice.OPUS]"
    assert selection.selected.filename == "Даии_青山 voice.OPUS"


@pytest.mark.parametrize(
    ("field_html", "expected_filename"),
    [
        ("[sound:bracket]name.opus]", "bracket]name.opus"),
        ("[sound:amp&amp;name.opus]", "amp&name.opus"),
        ("[sound: leading-space.opus]", " leading-space.opus"),
        ("[sound:trailing-space.opus ]", "trailing-space.opus "),
        ("[sound:hash#question?percent%.opus]", "hash#question?percent%.opus"),
        ("[sound:quote'\"semi;colon.opus]", "quote'\"semi;colon.opus"),
        ("[sound:line\nbreak.opus]", "line\nbreak.opus"),
        ("[sound:trailing-newline.opus\n]", "trailing-newline.opus\n"),
        ("[sound:trailing-dot.opus.]", "trailing-dot.opus."),
        ("[sound:trailing-dot-space.opus .]", "trailing-dot-space.opus ."),
    ],
)
def test_detects_problematic_os_filename_characters(
    field_html: str,
    expected_filename: str,
) -> None:
    selection = select_first_sound_reference(field_html)

    assert selection.selected is not None
    assert selection.selected.filename == expected_filename


def test_multiple_sound_references_allow_bracket_inside_filename() -> None:
    selection = select_first_sound_reference("[sound:first]one.opus] and [sound:second.ogg]")

    assert selection.selected is not None
    assert [ref.filename for ref in selection.references] == ["first]one.opus", "second.ogg"]
    assert selection.selected.filename == "first]one.opus"
    assert selection.has_multiple is True


def test_detects_sound_reference_preserves_inner_whitespace() -> None:
    selection = select_first_sound_reference("[sound:  sentence.MP3  ]")

    assert selection.selected is not None
    assert selection.selected.filename == "  sentence.MP3  "
    assert selection.selected.extension == ".mp3"


def test_supported_audio_extensions_match_common_input_formats() -> None:
    assert frozenset(COMMON_AUDIO_EXTENSIONS) == SUPPORTED_AUDIO_EXTENSIONS


@pytest.mark.parametrize("extension", COMMON_AUDIO_EXTENSIONS)
def test_accepts_common_supported_audio_extensions_case_insensitively(extension: str) -> None:
    for filename in (f"clip{extension}", f"clip{extension.upper()}"):
        selection = select_first_sound_reference(f"[sound:{filename}]")

        assert selection.selected is not None
        assert selection.selected.filename == filename
        assert is_supported_audio_filename(filename)


def test_ignores_fields_without_audio() -> None:
    selection = select_first_sound_reference("<b>No audio here</b>")

    assert selection.selected is None
    assert selection.references == ()


def test_rejects_unsupported_audio_extension() -> None:
    with pytest.raises(UnsupportedAudioError) as exc_info:
        select_first_sound_reference("[sound:movie.mp4]")

    assert str(exc_info.value) == "The first audio reference uses an unsupported format."


def test_multiple_sound_references_selects_first_supported_reference() -> None:
    selection = select_first_sound_reference("[sound:first.mp3] and [sound:second.ogg]")

    assert selection.selected is not None
    assert selection.selected.filename == "first.mp3"
    assert selection.has_multiple is True


def test_supported_references_are_every_supported_file_in_field_order() -> None:
    html = "[sound:a.mp3] x [sound:movie.mp4] [sound:first]one.opus] y [sound:a.mp3]"

    assert [ref.filename for ref in supported_sound_references(html)] == ["a.mp3", "first]one.opus", "a.mp3"]
    assert supported_sound_references("[sound:movie.mp4] no audio") == ()


def test_replace_changes_only_the_given_reference_of_several() -> None:
    html = "[sound:a.mp3] and [sound:b.ogg] and [sound:a.mp3]"
    second_a = supported_sound_references(html)[2]

    assert replace_sound_reference(html, second_a, "c.mp3") == "[sound:a.mp3] and [sound:b.ogg] and [sound:c.mp3]"


def test_replace_preserves_surrounding_html() -> None:
    html = "<p>Hello [sound:old.wav] world</p>"
    reference = find_sound_references(html)[0]

    assert replace_sound_reference(html, reference, "new.mp3") == "<p>Hello [sound:new.mp3] world</p>"


def test_replace_preserves_utf_output_filename() -> None:
    html = "<p>Hello [sound:old.wav] world</p>"
    reference = find_sound_references(html)[0]

    assert (
        replace_sound_reference(html, reference, "Даии_青山 voice.ogg")
        == "<p>Hello [sound:Даии_青山 voice.ogg] world</p>"
    )


def test_safe_media_basename_strips_path_components() -> None:
    assert safe_media_basename("../nested/audio.mp3") == "audio.mp3"


def test_safe_media_basename_preserves_utf_basename() -> None:
    assert safe_media_basename("../nested/Даии_青山_voice.opus") == "Даии_青山_voice.opus"


def test_safe_media_basename_strips_windows_path_components_on_windows(monkeypatch) -> None:
    monkeypatch.setattr("snappy_audio_editor.sound_refs.platform.system", lambda: "Windows")

    assert safe_media_basename(r"..\nested\audio.mp3") == "audio.mp3"
    assert safe_media_basename(r"..\nested\訪日.yomi000A5D37_0342.ogg") == "訪日.yomi000A5D37_0342.ogg"


def test_safe_media_basename_preserves_backslash_on_non_windows(monkeypatch) -> None:
    monkeypatch.setattr("snappy_audio_editor.sound_refs.platform.system", lambda: "Darwin")

    assert safe_media_basename(r"back\slash.opus") == r"back\slash.opus"


def test_replace_only_updates_selected_reference_when_multiple_exist() -> None:
    html = "[sound:first.mp3] and [sound:second.ogg]"
    reference = find_sound_references(html)[1]

    assert replace_sound_reference(html, reference, "updated.wav") == "[sound:first.mp3] and [sound:updated.wav]"


@pytest.mark.parametrize(
    ("field_html", "expected"),
    [
        ("1] [sound:a.mid] x]", ["a.mid"]),  # brackets around a reference are no part of it
        ("1] [sound:a.mp3] x]", ["a.mp3"]),
        ("[sound:a [sound:b.mp3]", ["b.mp3"]),  # one that is not closed is none
        ("[sound:a]b.mp3] x]", ["a]b.mp3"]),
        ("[sound:a.mp3]]", ["a.mp3"]),
        ("[sound:cat.wav] [source: https://forvo.com/x/cat.wav] meaning", ["cat.wav"]),  # the text behind it was lost
        ("[sound:clip.mp4] [source: https://forvo.com/x/cat.wav] meaning", ["clip.mp4"]),
        ("[sound:v1.25]x.mp3]", ["v1.25]x.mp3"]),
        ("1] [sound:name] x]", ["name"]),
        ("[sound:name] [sound:b.mp3]", ["name", "b.mp3"]),
        ("[sound:na]me] [sound:b.mp3]", ["na", "b.mp3"]),
    ],
)
def test_a_reference_ends_at_its_own_bracket(field_html: str, expected: list[str]) -> None:
    references = find_sound_references(field_html)
    assert [ref.filename for ref in references] == expected
    assert [field_html[ref.start : ref.end] for ref in references] == [f"[sound:{name}]" for name in expected]


def test_a_name_goes_into_the_field_escaped_as_anki_does() -> None:
    """Written as it is, the browser and Anki would read "&not" in it as another character."""
    html = "x [sound:made.mp3] y"
    written = replace_sound_reference(html, find_sound_references(html)[0], "why&not 'it' <1>.mp3")
    assert written == "x [sound:why&amp;not 'it' &lt;1&gt;.mp3] y"
    assert find_sound_references(written)[0].filename == "why&not 'it' <1>.mp3"


@pytest.mark.parametrize("text", ["", "<b>word</b>", "[sound:a.mp3]", "[sound:a&amp;b.mp3] word"])
def test_a_copied_sound_goes_to_the_end_and_comes_out_again(text: str) -> None:
    added = add_sound(text, "a&'b'.mp3")
    assert added == f"{text} [sound:a&amp;'b'.mp3]".lstrip()
    assert without_last_sound(added, "a&'b'.mp3") == text


def test_a_copied_part_goes_behind_its_sound() -> None:
    text = "x [sound:a.mp3] y"
    added = insert_sound_after(text, find_sound_references(text)[0], "a&'b'.mp3")
    assert added == "x [sound:a.mp3] [sound:a&amp;'b'.mp3] y"


def test_only_the_last_tag_of_that_file_comes_out() -> None:
    assert without_last_sound("[sound:a.mp3] x [sound:a.mp3] y", "a.mp3") == "[sound:a.mp3] x y"
    assert without_last_sound("[sound:b.mp3]", "a.mp3") is None
