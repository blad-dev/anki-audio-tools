"""Shared helpers of the graph zoom scenarios (ported from the original's editor_graph_zoom_helpers.py)."""

from __future__ import annotations

from pathlib import Path

from tests.e2e.editor_helpers import basic_audio_note, open_editor
from tests.e2e.graph_helpers import click_graph_and_wait
from tests.e2e.helpers import generate_tone, run_js


def open_zoom_graph_editor(anki_mw, filename: str, duration_s: float = 4.0):
    """An editor on a note with a tone of ``duration_s`` and its graph drawn: (editor, parent, track)."""
    source = Path(anki_mw.col.media.dir()) / filename
    generate_tone(source, duration_s)
    note = basic_audio_note(anki_mw, source.name)
    editor, parent = open_editor(anki_mw, note)
    track = click_graph_and_wait(editor, lambda state: state["sourceFilename"] == source.name)
    return editor, parent, track


def zoom_in_at_middle(editor) -> None:
    run_js(
        editor.web,
        """(() => {
          const state = window.__snappyTest.graph(0);
          window.__snappyTest.setCursor(0, state.durationMs / 2);
          document.querySelector('[data-testid="sae-zoom-in-0"]').click();
        })()""",
    )


def scroll_to(position: str) -> str:
    """JS that moves the time scroller to its ``'end'`` or ``'start'`` and returns the graph's state."""
    target = "scroller.scrollWidth - scroller.clientWidth" if position == "end" else "0"
    return f"""(() => {{
      const scrollbar = document.querySelector('[data-testid="sae-time-scrollbar-0"]');
      const scroller = document.querySelector('[data-testid="sae-time-scrollbar-scroll-0"]');
      if (!scrollbar || !scroller || scrollbar.hidden) return null;
      scroller.scrollLeft = {target};
      scroller.dispatchEvent(new Event('scroll'));
      return window.__snappyTest.graph(0);
    }})()"""
