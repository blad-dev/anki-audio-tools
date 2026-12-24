"""Helpers for parsing and replacing Anki ``[sound:...]`` references."""

from __future__ import annotations

import html
import ntpath
import platform
import posixpath
import re
from pathlib import Path

from .errors import UnsupportedAudioError
from .records import Record

SUPPORTED_AUDIO_EXTENSIONS = frozenset({".aac", ".flac", ".m4a", ".mp3", ".oga", ".ogg", ".opus", ".wav", ".webm"})
SOUND_REF_START_RE = re.compile(r"(?i)\[sound:")
_TRAILING_VISIBLE_EXTENSION_CHARS = ". \t\r\n\v\f"


class SoundReference(Record):
    """A single sound tag occurrence inside a field."""

    __slots__ = ("end", "filename", "start", "tag")

    def __init__(self, tag: str, filename: str, start: int, end: int) -> None:
        self.tag = tag
        self.filename = filename
        self.start = start
        self.end = end

    @property
    def extension(self) -> str:
        """Return the lowercase filename extension."""
        return _audio_extension_for_support(self.filename)


class SoundReferenceSelection(Record):
    """The parser result for a field that may contain one or more sound tags."""

    __slots__ = ("references", "selected")

    def __init__(self, selected: SoundReference | None, references: tuple[SoundReference, ...]) -> None:
        self.selected = selected
        self.references = references

    @property
    def has_multiple(self) -> bool:
        """Return true when the field contains more than one sound reference."""
        return len(self.references) > 1


def find_sound_references(field_html: str) -> tuple[SoundReference, ...]:
    """Return all Anki sound references in field order."""
    refs: list[SoundReference] = []
    starts = tuple(SOUND_REF_START_RE.finditer(field_html))
    for index, match in enumerate(starts):
        filename_start = match.end()
        next_start = starts[index + 1].start() if index + 1 < len(starts) else len(field_html)
        filename_end = _sound_reference_filename_end(field_html, filename_start, next_start)
        if filename_end is None:
            continue
        # Without a path: a note must not lead out of the media folder.
        filename = safe_media_basename(html.unescape(field_html[filename_start:filename_end]))
        refs.append(
            SoundReference(
                tag=field_html[match.start() : filename_end + 1],
                filename=filename,
                start=match.start(),
                end=filename_end + 1,
            )
        )
    return tuple(refs)


def select_first_sound_reference(field_html: str) -> SoundReferenceSelection:
    """Select the first supported sound reference in a field.

    MVP intentionally edits the first supported tag when a field contains
    multiple references.
    """
    refs = find_sound_references(field_html)
    for ref in refs:
        if is_supported_audio_filename(ref.filename):
            return SoundReferenceSelection(selected=ref, references=refs)
    if refs:
        raise UnsupportedAudioError("The first audio reference uses an unsupported format.")
    return SoundReferenceSelection(selected=None, references=refs)


def supported_sound_references(field_html: str) -> tuple[SoundReference, ...]:
    """Every supported sound reference in field order: the files a field's picker offers (SPEC C8)."""
    return tuple(ref for ref in find_sound_references(field_html) if is_supported_audio_filename(ref.filename))


def is_supported_audio_filename(filename: str) -> bool:
    """Return whether ``filename`` has a supported audio extension."""
    return _audio_extension_for_support(filename) in SUPPORTED_AUDIO_EXTENSIONS


_EXTENSION = re.compile(r"\.[a-z][a-z0-9]{1,4}$", re.IGNORECASE)


def _sound_reference_filename_end(
    field_html: str,
    filename_start: int,
    search_limit: int,
) -> int | None:
    """The first bracket behind an extension, as a name can have brackets itself; else the first of all."""
    first_close = close = field_html.find("]", filename_start, search_limit)
    while close >= 0:
        filename = html.unescape(field_html[filename_start:close])
        if is_supported_audio_filename(filename) or _EXTENSION.search(filename):
            return close
        close = field_html.find("]", close + 1, search_limit)
    return first_close if first_close >= 0 else None


def _audio_extension_for_support(filename: str) -> str:
    return Path(filename.rstrip(_TRAILING_VISIBLE_EXTENSION_CHARS)).suffix.lower()


def safe_media_basename(filename: str) -> str:
    """Return a basename suitable for resolving inside Anki's media folder."""
    if platform.system() == "Windows":
        return ntpath.basename(filename)
    return posixpath.basename(filename)


def media_filename_key(filename: str) -> str:
    """The same for every spelling of one media file: Windows ignores the case."""
    name = safe_media_basename(filename)
    return name.lower() if platform.system() == "Windows" else name


def replace_sound_reference(
    field_html: str,
    reference: SoundReference,
    new_filename: str,
) -> str:
    """Replace exactly ``reference`` with a new Anki sound tag, its name escaped as Anki does."""
    name = html.escape(new_filename, quote=False)
    return f"{field_html[: reference.start]}[sound:{name}]{field_html[reference.end :]}"


def add_sound(field_html: str, filename: str) -> str:
    """``field_html`` with a further Anki sound tag at its end."""
    tag = f"[sound:{html.escape(filename, quote=False)}]"
    return f"{field_html} {tag}" if field_html.strip() else tag


def without_last_sound(field_html: str, filename: str) -> str | None:
    """``field_html`` without the last tag of ``filename``, and the space before it; None if it has none."""
    found = [ref for ref in supported_sound_references(field_html) if ref.filename == filename]
    if not found:
        return None
    before = field_html[: found[-1].start]
    return before.removesuffix(" ") + field_html[found[-1].end :]


def insert_sound_after(field_html: str, reference: SoundReference, new_filename: str) -> str:
    """``field_html`` with a further Anki sound tag after ``reference``."""
    name = html.escape(new_filename, quote=False)
    return f"{field_html[: reference.end]} [sound:{name}]{field_html[reference.end :]}"
