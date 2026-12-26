"""A user who does things in no sensible order: clicks, types, changes notes, undoes, loses files. Whatever they do, the
note, the page and the add-on agree afterwards, nothing stays locked and no error of ours is in the log.

Repeatable: a failure names its seed and its last steps. ``SNAPPY_RANDOM_SEEDS=1-20`` tries others.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import shutil
from pathlib import Path
from typing import Any

import aqt.editor
import pytest
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from tests.e2e.conftest import ADDON_NUMERIC_ID, import_runtime_addon_module
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, real_clip, shift_drag
from tests.e2e.dialog_helpers import open_settings_dialog, settings_dialog
from tests.e2e.editor_helpers import (
    EditorTestParent,
    activate,
    basic_audio_note,
    button_selector,
    open_editor,
    press_shortcut,
    three_audio_field_note,
)
from tests.e2e.helpers import run_js, wait_for_condition, wait_for_js, wait_for_js_condition
from tests.e2e.playback_helpers import configure
from tests.e2e.test_editor_voice_recording_comparison_workflow import Microphone, dismiss_offer

STEPS = 60
CHECK_AFTER = 6
FIRST, _, LAST = os.environ.get("SNAPPY_RANDOM_SEEDS", "1-2").partition("-")
# These leave the editor: another program, another window, the network.
LEFT_OUT = ("aqe:share", "aqe:settings")
KEPT = (*LEFT_OUT, "aqe:analyze", "aqe:record-voice", "aqe:play")  # shown whatever the settings are
NOT = ("share", "reveal", "show-file", "show-recording-file", "settings")
BUTTONS = f"""Array.from(document.querySelectorAll(
    '.sae-controls button, .sae-menu button, .sae-popover button, .sae-popover input, .sae-graph button'))
  .filter((each) => !each.disabled && each.offsetParent !== null
    && !{json.dumps(NOT)}.some((name) => (each.dataset.saeCommand ?? each.dataset.saeMenu ?? '').includes(name)))"""
SHOWN = """Array.from(document.querySelectorAll('.sae-controls')).map((each) =>
  ({ord: Number(each.dataset.saeOrd), source: each.dataset.saeSource ?? "", busy: each.dataset.busy ?? '',
    said: each.querySelector('.sae-status')?.textContent ?? '',
    take: window.__snappyTest?.graph(Number(each.dataset.saeOrd))?.take?.phase ?? ''}))"""


class User:
    """In Anki's classic editor, or with ``new`` in the one Anki 26 has beside it."""

    def __init__(self, anki_mw, seed: int, *, new: bool = False) -> None:
        self.mw, self.random, self.done = anki_mw, random.Random(seed), [f"seed {seed}"]  # nosec B311
        self.media = Path(anki_mw.col.media.dir())
        self.gone: set[str] = set()
        speech = real_clip(anki_mw, name=f"random_{seed}_a.ogg")
        clips = [f"random_{seed}_{name}" for name in ("b.mp3", "c.wav", "d.mp3")]
        for name in clips:
            ffmpeg_convert(SPEECH, self.media / name)
        self.clips = [speech.name, *clips]
        self.notes = [
            basic_audio_note(anki_mw, speech.name),
            three_audio_field_note(anki_mw, (clips[0], clips[1], clips[2])),
            basic_audio_note(anki_mw, clips[0], clips[1]),
        ]
        self.new = new
        if new:
            self.parent = EditorTestParent()
            self.parent.resize(1400, 900)
            self.parent.show()
            mode = aqt.editor.EditorMode.BROWSER
            self.editor = aqt.editor.NewEditor(anki_mw, QWidget(self.parent), self.parent, editor_mode=mode)
            self.parent.editor = self.editor
            self.show(self.notes[0].id)
            wait_for_condition(lambda: self.shown is not None and self.shown.note is not None, timeout=15.0)
        else:
            self.editor, self.parent = open_editor(anki_mw, self.notes[0])
        activate(self.editor)

    @property
    def shown(self) -> Any:
        """What holds the note, and the add-on's session."""
        return import_runtime_addon_module(".new_editor").of(self.editor) if self.new else self.editor

    @property
    def fields(self) -> list[str]:
        return list(self.shown.note.fields) if self.shown.note is not None else []

    def show(self, note_id: int) -> None:
        note = self.mw.col.get_note(note_id)
        if self.new:
            self.editor.set_note(note)
        else:
            self.editor.set_note(note, hide=False, focusTo=0)

    def wait(self, longest_ms: int) -> None:
        QTest.qWait(self.random.randint(0, longest_ms))

    def click(self) -> str:
        pick = self.random.random()
        name = wait_for_js(
            self.editor.web,
            f"(() => {{ const all = {BUTTONS}; const one = all[Math.floor({pick} * all.length)]; if (!one) return '';"
            " const name = one.dataset.testid || one.dataset.saeCommand || one.dataset.saeMenu || one.textContent;"
            " setTimeout(() => one.click()); return name || one.className; })()",
        )
        return f"click {name}"

    def select(self) -> str:
        ords = wait_for_js(
            self.editor.web,
            "Array.from(document.querySelectorAll('[data-testid^=sae-graph-plot-]')).filter((each) =>"
            " each.offsetParent !== null).map((each) => Number(each.dataset.testid.split('-').at(-1)))",
        )
        if not ords:
            run_js(self.editor.web, "document.querySelector('[data-sae-command=graph]')?.click()")
            return "draw"
        start, end = sorted(self.random.random() for _ in range(2))
        shift_drag(self.editor, start, end, ord_ := self.random.choice(ords))
        return f"select {start:.2f}-{end:.2f} in {ord_}"

    def press(self) -> str:
        press_shortcut(self.editor, key := self.random.choice(["Space", "G", "S", "L", "K", "O", "Z", "Y"]))
        return f"press {key}"

    def type(self) -> str:
        ord_ = self.random.randrange(len(self.fields))
        run_js(self.editor.web, f"focusField({ord_})")
        self.wait(80)
        if (widget := QApplication.focusWidget()) is not None:
            QTest.keyClicks(widget, "ab ")
        return f"type into {ord_}"

    def change_note(self) -> str:
        index = self.random.randrange(len(self.notes))
        note_id = self.notes[index].id
        self.editor.call_after_note_saved(lambda: self.show(note_id))
        return f"note {index}"

    def lose_file(self) -> str:
        names = re.findall(r"\[sound:([^\]]+)\]", " ".join(self.fields))
        if not names:
            return "lose nothing"
        name = self.random.choice(names)
        try:
            (self.media / name).unlink(missing_ok=True)
        except PermissionError:  # Windows, while the engine reads it
            return f"cannot lose {name}"
        self.gone.add(name)
        return f"lose {name}"

    def bring_back(self) -> str:
        for name in self.clips:
            if not (self.media / name).is_file():
                shutil.copy2(SPEECH, self.media / name)
        return "bring back"

    def take_out(self) -> str:
        """Another program's or the user's change of the field: its sounds go, or come in again."""
        ord_ = self.random.randrange(len(self.fields))
        field = self.fields[ord_]
        new = re.sub(r"\[sound:[^\]]+\]", "", field) if "[sound:" in field else f"{field} [sound:{self.clips[1]}]"
        note = self.mw.col.get_note(self.shown.note.id)
        note.fields[ord_] = new
        self.mw.col.update_note(note)
        self.show(note.id)
        return f"change field {ord_}"

    def second_window(self) -> str:
        """The same note in another window, where its first sound is edited; both know of it afterwards."""
        saved: list[bool] = []
        self.editor.call_after_note_saved(lambda: saved.append(True))
        wait_for_condition(lambda: bool(saved))
        note_id = self.shown.note.id  # Anki may break it meanwhile (leave_a_broken_note)
        editor, parent = open_editor(self.mw, self.mw.col.get_note(note_id))
        try:
            self.wait(700)
            run_js(editor.web, "document.querySelector('[data-sae-command=slower]')?.click()")
            self.wait(900)
            editor.call_after_note_saved(lambda: saved.append(True))
            wait_for_condition(lambda: len(saved) == 2)
        finally:
            parent.close()
            activate(self.editor)
        # As Anki's windows do after a change in another one.
        self.show(note_id)
        return "second window"

    def settings(self) -> str:
        """Settings are saved somewhere: what the toolbar shows and how the graph is drawn, whatever runs just now."""
        runtime = import_runtime_addon_module(".runtime")
        every = import_runtime_addon_module(".toolbar").DEFAULT_EDITOR_BUTTON_MODES
        hidden = self.random.sample([name for name in every if name not in KEPT], self.random.randrange(4))
        new = {
            "show_graph_by_default": self.random.random() < 0.5,
            "editor_history_size": self.random.choice([1, 3, 10]),
            "graph_smoothness": self.random.choice(["raw", "smooth"]),
            "voice_recording_countdown_seconds": self.random.choice([0, 0, 1]),
            "interface_size_percent": self.random.choice([100, 100, 115]),
        }
        shown = [name for name in every if name not in (*LEFT_OUT, *hidden)]
        runtime.save_config({**runtime.config(), **new, "visible_editor_buttons": shown})
        return f"settings {new} without {hidden}"

    def settings_window(self) -> str:
        """The user changes something in Settings, an editor may save a default meanwhile, and Apply keeps both."""
        runtime = import_runtime_addon_module(".runtime")
        dialog = open_settings_dialog(self.mw)
        steps, speed = str(self.random.randint(1, 9)), self.random.choice([None, 1.2, 1.4])
        try:
            wait_for_js_condition(dialog, "!!document.querySelector('[data-testid=volume-step-db]')", bool, timeout=5.0)
            run_js(
                dialog,
                f"(n => {{ n.value = '{steps}'; n.dispatchEvent(new Event('input', {{ bubbles: true }})); }})"
                "(document.querySelector('[data-testid=volume-step-db]'))",
            )
            self.wait(60)
            if speed is not None:
                runtime.save_config({**runtime.config(), "speed_step": speed})
            before = runtime.config()["speed_step"]
            run_js(dialog, "document.querySelector('[data-testid=settings-apply]').click()")
            wait_for_condition(lambda: runtime.config()["volume_step_db"] == float(steps), timeout=5.0)
            wait_for_condition(lambda: not dialog.controller.unsaved, timeout=5.0)
            assert runtime.config()["speed_step"] == before, self.done[-14:]
        finally:
            dialog.close()
            wait_for_condition(lambda: settings_dialog() is None, timeout=5.0)
            activate(self.editor)
        return f"settings window: {steps} dB, speed {speed}"

    def record(self) -> str:
        """Record, with or without a graph: it draws that first."""
        run_js(self.editor.web, f"document.querySelector({json.dumps(button_selector('record-voice'))})?.click()")
        return "record"

    def leave_a_broken_note(self) -> None:
        """Anki 26.12b1: a change of the note before that comes late gives the next note a field too many, for as long
        as it is shown. Anki could not store it, and the add-on leaves it alone."""
        while self.new and self.shown.note is None:
            page = wait_for_js(self.editor.web, "getNoteInfo()")
            stored = self.mw.col.get_note(int(page["id"]))
            if len(page["fields"]) > len(stored.fields):
                self.show(stored.id)
                self.done.append("again")
            QTest.qWait(300)

    def step(self) -> None:
        self.leave_a_broken_note()
        actions = {
            self.click: 50, self.select: 14, self.press: 10, self.type: 8, self.change_note: 8,
            self.lose_file: 3, self.bring_back: 4, self.take_out: 3, self.second_window: 2, self.settings: 4,
            self.settings_window: 2, self.record: 4,
        }  # fmt: skip
        ((action, _),) = self.random.choices(list(actions.items()), weights=list(actions.values()))
        self.done.append(action())
        if self.done[-1] == "click ":  # no sound in the note any more
            self.done.append(self.take_out())
        self.wait(250)

    def check(self) -> None:
        """Once everything is over, all agree. A recording goes on until someone stops it."""
        self.wait(600)
        self.leave_a_broken_note()
        sessions = import_runtime_addon_module(".editor").SESSIONS

        def told() -> str:
            session = sessions.get(self.shown)
            if session is None:
                return f"{self.done[-14:]}\nno session, fields {self.fields}"
            shown = wait_for_js(self.editor.web, SHOWN)
            saved = self.mw.col.get_note(self.shown.note.id).fields
            return (
                f"{self.done[-14:]}\npage {shown}\nfields {self.fields}\nsaved {saved}\nsession "
                f"{[[fs.current_filename for fs in every] for every in session.fields.values()]} busy {session.busy} "
                f"take {session.take}"
            )

        def agrees() -> bool:
            self.leave_a_broken_note()  # it can break at any time
            session = sessions.get(self.shown)  # of the next note, if the page is still on its way there
            if session is None:
                return False
            if session.take is not None:
                stop = button_selector("record-voice", session.take.ord)
                run_js(self.editor.web, f"document.querySelector({json.dumps(stop)})?.click()")
                self.wait(500)
                return False
            if session.busy:
                return False
            shown = wait_for_js(self.editor.web, SHOWN)
            page = {each["ord"]: each["source"] for each in shown if each["source"]}
            fields = [re.findall(r"\[sound:([^\]]+)\]", field) for field in self.fields]
            files = {ord_: [fs.current_filename for fs in every] for ord_, every in session.fields.items()}
            return (
                not any(each["busy"] == "true" for each in shown)
                and all(page.get(ord_, "") in ([*names] or [""]) for ord_, names in enumerate(fields))
                and all(files.get(ord_, []) == names for ord_, names in enumerate(fields) if names)
                and self.mw.col.get_note(self.shown.note.id).fields == self.fields
            )

        try:
            wait_for_condition(agrees, timeout=25.0)
        except TimeoutError:
            pytest.fail(told())
        made = import_runtime_addon_module(".runtime").output_dir()
        try:
            wait_for_condition(lambda: not list(made.iterdir()), timeout=10.0)
        except TimeoutError:
            pytest.fail(f"left over: {[path.name for path in made.iterdir()]}\n{told()}")
        for name in re.findall(r"\[sound:([^\]]+)\]", " ".join(self.fields)):
            assert name in self.gone or (self.media / name).is_file(), f"{name} is missing\n{told()}"


@pytest.mark.parametrize(
    "new",
    [
        False,
        pytest.param(True, marks=pytest.mark.skipif(not hasattr(aqt.editor, "NewEditor"), reason="no new editor")),
    ],
    ids=["classic", "new"],
)
@pytest.mark.parametrize("seed", range(int(FIRST), int(LAST or FIRST) + 1))
def test_a_user_who_does_anything(anki_mw, tmp_path, monkeypatch, caplog, seed: int, new: bool) -> None:
    caplog.set_level(logging.WARNING)
    ffmpeg_convert(SPEECH, tmp_path / "voice.wav", "-ac", "1")
    monkeypatch.setattr(import_runtime_addon_module(".recording"), "new_recorder", Microphone(tmp_path / "voice.wav"))
    # A key can press Folder too: no file manager of the computer's is started.
    monkeypatch.setattr(import_runtime_addon_module(".file_reveal"), "reveal", lambda path: None)
    every = import_runtime_addon_module(".toolbar").DEFAULT_EDITOR_BUTTON_MODES
    configure(anki_mw, visible_editor_buttons=[name for name in every if name not in LEFT_OUT])
    user = User(anki_mw, seed, new=new)
    try:
        for step in range(1, STEPS + 1):
            user.step()
            if step % CHECK_AFTER == 0:
                user.check()
            ours = [
                record.getMessage() + (f"\n{record.exc_text}" if record.exc_text else "")
                for record in caplog.records
                if record.levelno >= logging.ERROR and record.name.startswith(ADDON_NUMERIC_ID)
            ]
            assert not ours, f"{ours}\n{user.done[-14:]}"
    finally:
        if log := os.environ.get("SNAPPY_RANDOM_LOG"):
            with Path(log).open("a", encoding="utf-8") as steps:
                steps.write(" | ".join(user.done) + "\n")
        user.parent.close()
        dismiss_offer()
