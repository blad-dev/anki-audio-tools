"""Where the audio editor goes on a card's answer side, pure (F-REV-01, F-REV-02).

A place is an empty element with an id that ``placed_text`` and the page (ui/src/editor) both make from the session's
token and the field's number, so that a toolbar never lands on another card's answer still on screen.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING

from .sound_refs import find_sound_references, is_supported_audio_filename, media_filename_key

if TYPE_CHECKING:
    from .contracts import MountField

FILTER = "aqe-audio-panel"  # the original's name: the templates in users' collections have it
SHOW = "Show audio editor"
_BUTTON = (
    f'<button type="button" class="sae-review-open" data-sae-open="%d">{SHOW}</button><div data-sae-place="%d"></div>'
)
_OPEN = re.compile(r'data-sae-open="(\d+)"')
_OPEN_OR_PLACE = re.compile(r'data-sae-(open|place)="(\d+)"')


def filter_html(field_text: str, field_name: str, field_names: Sequence[str]) -> str:
    """What ``{{aqe-audio-panel:Field}}`` shows: a button that opens the editor there, if the field has audio."""
    if 'data-sae-open="' in field_text:  # the filter twice
        return field_text
    if field_name not in field_names:
        return ""
    if not any(is_supported_audio_filename(ref.filename) for ref in find_sound_references(field_text)):
        return ""
    ord_ = field_names.index(field_name)
    return _BUTTON % (ord_, ord_)


def fields_with_button(text: str) -> set[int]:
    """The fields the card's template gave a place of their own."""
    return {int(ord_) for ord_ in _OPEN.findall(text)} if "data-sae-open" in text else set()


def fields_on_side(found: Sequence[MountField], text: str, played: Collection[str]) -> set[int]:
    """The fields of ``found`` whose audio the answer has.

    ``played`` is what Anki plays on it; without any, the ``[sound:…]`` left in ``text`` counts, or a mere filename. A
    file in two fields belongs to the first.
    """
    names = played or [ref.filename for ref in find_sound_references(text)]
    keys = {media_filename_key(name) for name in names}
    fields: set[int] = set()
    taken: set[str] = set()
    for field in found:
        here = {
            media_filename_key(name)
            for name in field["files"]
            if (media_filename_key(name) in keys if keys else name in text)
        }
        if here - taken:
            fields.add(field["ord"])
            taken |= here
    return fields


def placed_text(text: str, token: str, shown: Collection[int]) -> str:
    """The answer with its buttons able to open the ``shown`` fields, and a place at its end for each without one."""
    buttons = fields_with_button(text)
    text = _OPEN_OR_PLACE.sub(
        lambda match: f'data-sae-{match[1]}="{token}-{match[2]}"' if int(match[2]) in shown else match[0],
        text,
    )
    return text + "".join(f'<div id="sae-{token}-{ord_}"></div>' for ord_ in sorted(shown) if ord_ not in buttons)


def renumbered(old: str, new: str) -> str:
    """The script that gives the places of session ``old`` still on screen to ``new``, which shows the same fields."""
    return (
        f"for(const name of ['id','data-sae-open','data-sae-place']){{const old=(name==='id'?'sae-':'')+'{old}-';"
        'for(const node of document.querySelectorAll(`[${name}^="${old}"]`))'
        f"node.setAttribute(name,node.getAttribute(name).replace('{old}-','{new}-'))}}"
    )
