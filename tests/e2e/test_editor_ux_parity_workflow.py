"""What the original's editor did for the user that no ported scenario covers: the caret stays in the field, the graph
follows Anki's theme, narrow windows give the plot its own row, and only a field with several files makes room for the
file picker (F-TB, F-GRA-01, SPEC C8)."""

from __future__ import annotations

import os
from pathlib import Path

from tests.e2e.cursor_helpers import open_real_graph_editor, real_clip, real_mp3, shift_drag, wait_for_graph
from tests.e2e.dialog_helpers import open_settings_dialog
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, wait_for_single_controls
from tests.e2e.helpers import run_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure, stop_audio, trusted_click, wait_for_playback
from tests.e2e.reviewer_helpers import leave_review, prepare_reviewer, show_answer, wait_for_controls

ACTIVE_FIELD = "document.activeElement?.closest('.field-container')?.dataset.index ?? null"


def _shot(editor, name: str) -> None:
    """A picture for a person to look at, when SNAPPY_SHOTS names a folder."""
    if folder := os.environ.get("SNAPPY_SHOTS"):
        page = "new Promise((done) => requestAnimationFrame(() => setTimeout(done, 100)))"
        run_js(editor.web, f"window.__shot = 0; {page}.then(() => (window.__shot = 1))")
        wait_for_js_condition(editor.web, "window.__shot", lambda value: value == 1)
        editor.web.grab().save(str(Path(folder) / f"{name}.png"))


def _value(editor, js: str):
    return wait_for_js_condition(editor.web, f"[{js}]", lambda value: value is not None)[0]


def test_toolbar_clicks_keep_the_caret_in_the_field(anki_mw) -> None:
    source = real_clip(anki_mw)
    configure(anki_mw, repeat_playback_by_default=False)
    editor, parent = open_editor(anki_mw, basic_audio_note(anki_mw, source.name))
    try:
        wait_for_single_controls(editor, source.name)
        parent.activateWindow()
        editor.web.setFocus()
        run_js(editor.web, "focusField(1)")
        wait_for_js_condition(editor.web, ACTIVE_FIELD, lambda index: index == "1", timeout=5.0)
        trusted_click(editor, button_selector("play"))
        wait_for_playback(editor, lambda state: state["state"] == "playing")
        assert _value(editor, ACTIVE_FIELD) == "1"
    finally:
        stop_audio(editor)
        editor.set_note(None)
        parent.close()


def test_a_shown_graph_follows_the_theme(anki_mw) -> None:
    editor, parent, _track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    try:
        shift_drag(editor, 0.25, 0.65)
        before = wait_for_graph(editor, lambda s: s["colors"]["pitch"] != "")
        _shot(editor, "graph-theme-1")
        run_js(
            editor.web,
            """(() => {
              const root = document.documentElement, dark = root.classList.contains("night-mode");
              root.classList.toggle("night-mode", !dark);
              document.body.classList.toggle("nightMode", !dark);
              root.dataset.bsTheme = dark ? "light" : "dark";
              root.style.setProperty("--fg", dark ? "rgb(2, 2, 2)" : "rgb(250, 250, 250)");
            })()""",
        )
        after = wait_for_graph(editor, lambda s: s["colors"]["pitch"] != before["colors"]["pitch"])
        assert after["colors"]["cursor"] != before["colors"]["cursor"]
        _shot(editor, "graph-theme-2")
    finally:
        editor.set_note(None)
        parent.close()


def test_a_narrow_window_gives_the_plot_its_own_row(anki_mw) -> None:
    editor, parent, _track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    geometry = """(() => {
      const box = (id) => document.querySelector(`[data-testid="${id}"]`).getBoundingClientRect();
      const play = box("sae-graph-play-0"), plot = box("sae-graph-plot-0"), all = box("sae-graph-0");
      return { beside: plot.left >= play.right, under: plot.top >= play.bottom, share: plot.width / all.width };
    })()"""
    try:
        editor.web.setFixedWidth(1000)
        wait_for_js_condition(editor.web, geometry, lambda value: value["beside"], timeout=5.0)
        _shot(editor, "graph-wide")
        editor.web.setFixedWidth(560)
        narrow = wait_for_js_condition(editor.web, geometry, lambda value: value["under"], timeout=5.0)
        assert narrow["share"] > 0.98
        _shot(editor, "graph-narrow")
    finally:
        editor.set_note(None)
        parent.close()


def test_only_a_field_with_several_files_makes_room_for_the_picker(anki_mw) -> None:
    first, second = real_clip(anki_mw), real_mp3(anki_mw)
    margin = "getComputedStyle(document.querySelector('.sae-controls')).marginTop"
    note = basic_audio_note(anki_mw, first.name)
    editor, parent = open_editor(anki_mw, note)
    try:
        wait_for_single_controls(editor, first.name)
        assert _value(editor, margin) == "4px"  # the original's
        _shot(editor, "toolbar-one-file")
        two = basic_audio_note(anki_mw, first.name)
        two.fields[0] += f" [sound:{second.name}]"
        anki_mw.col.update_note(two)
        editor.set_note(two, hide=False, focusTo=0)
        wait_for_js_condition(editor.web, margin, lambda value: value == "14px", timeout=5.0)
        _shot(editor, "toolbar-two-files")
        editor.set_note(note, hide=False, focusTo=0)
        wait_for_js_condition(editor.web, margin, lambda value: value == "4px", timeout=5.0)
    finally:
        editor.set_note(None)
        parent.close()


# Our dropdowns whose list could not be read: it has the option's text, and its background or else white.
LISTS = """
(() => {
  const light = (color) => color.match(/[\\d.]+/g).slice(0, 3).reduce((sum, part) => sum + Number(part), 0) / 765;
  const lists = [...document.querySelectorAll(".sae-controls select")].filter((node) => node.options.length);
  return [getComputedStyle(document.querySelector(".sae-controls")).colorScheme, lists.length, lists
    .filter((node) => {
      const { backgroundColor, color } = getComputedStyle(node.options[0]);
      return /, 0\\)$/.test(backgroundColor) || Math.abs(light(backgroundColor) - light(color)) < 0.5;
    })
    .map((node) => node.outerHTML.slice(0, 90))];
})()
"""


def test_dropdowns_and_inputs_follow_ankis_theme_not_the_desktops(anki_mw) -> None:
    from aqt.theme import Theme

    previous = anki_mw.pm.theme()

    def check(web, scheme: str) -> None:
        shown = wait_for_js_condition(web, LISTS, lambda state: state and state[1] > 0)
        assert (shown[0], shown[2]) == (scheme, [])

    try:
        for theme, scheme in ((Theme.DARK, "dark"), (Theme.LIGHT, "light")):
            anki_mw.set_theme(theme)
            editor, parent, _track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
            try:
                check(editor.web, scheme)
            finally:
                editor.set_note(None)
                parent.close()
            dialog = open_settings_dialog(anki_mw)
            try:
                check(dialog, scheme)
            finally:
                dialog.close()
            configure(anki_mw, enable_reviewer_editor=True)
            reviewer, _note, _clip, _ord = prepare_reviewer(anki_mw, f"theme_{scheme}.mp3")
            try:
                show_answer(reviewer)
                wait_for_controls(reviewer.web)
                shown = wait_for_js_condition(reviewer.web, LISTS, bool)
                assert shown[0] == scheme
            finally:
                leave_review(anki_mw)
    finally:
        anki_mw.set_theme(previous)
