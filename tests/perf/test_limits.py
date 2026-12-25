"""Speed limits in real Anki: P1, P2, P3 (Faster, Convert, Compress Audio), P5 (graph), P6, P7, P8, P9, P10 (Settings,
Batch, Export), P11, P12.

Times inside the page come from the page's own clock (MutationObserver, event listeners);
Python only waits. Each value is the median of ≥ 20 repetitions; P7 is the maximum but one. The tests
run in file order (randomization off) so P7 sees every piece of main-thread work last.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import statistics
import time
from pathlib import Path
from typing import Any

import pytest
from aqt import gui_hooks

from tests.e2e.browser_helpers import browser_dialog, choose, close_browser, open_browser, press
from tests.e2e.conftest import ADDON_DIR, ADDON_NUMERIC_ID, STARTUP
from tests.e2e.cursor_helpers import SPEECH, ffmpeg_convert, open_real_graph_editor, real_clip
from tests.e2e.dialog_helpers import tools_menu_action
from tests.e2e.editor_helpers import basic_audio_note, button_selector, open_editor, sound_filename
from tests.e2e.helpers import (
    click_selector,
    generate_tone,
    trusted_pointer_to_selector,
    wait_for_condition,
    wait_for_js,
    wait_for_js_condition,
)
from tests.e2e.playback_helpers import configure
from tests.e2e.reviewer_helpers import leave_review, prepare_reviewer, show_answer
from tests.e2e.test_trigger_action_workflows import add_note_in_add_window, convert, converted
from tests.perf.conftest import check, record

REPS = 20
# Owner decisions 2026-12-17 (SPEC §4, P7): the page load and the off-screen first show of the dialog
# host's session window, each once per session during the idle build, may block longer; Qt WebEngine's
# first page load costs 10-15 ms there, a window's first show up to 17 ms under xvfb.
# A second window's page load (dialog_host_extra_start_page) and every real open are still held to 4 ms.
P7_EXCEPTIONS = {"dialog_host_start_page", "dialog_host_first_show"}
# Owner decision 2026-12-22: one call per run may be over the limit (one in ~7450 is the system's doing); two fail.
P7_TOLERATED = 1


def _addon(suffix: str = "") -> Any:
    return importlib.import_module(f"{ADDON_NUMERIC_ID}{suffix}")


def _work() -> list[tuple[str, float, float, float]]:
    return _addon().MAIN_THREAD_WORK


def _settle(seconds: float) -> None:
    end = time.perf_counter() + seconds
    wait_for_condition(lambda: time.perf_counter() > end, timeout=seconds + 5, message="settle")


def _value(web, js: str) -> Any:
    out: list[Any] = []
    web.evalWithCallback(js, out.append)
    wait_for_condition(lambda: bool(out), timeout=30, message=js)
    return out[0]


# Prepended to Anki's note-loading script by a test hook. Records, in page time, when Anki's
# setFields() returned, when all field containers exist, and when controls for the expected
# source exist (MutationObserver, as P2 says). Also logs every setFields call for P3.
LOAD_PROBE = """(function(source, fields){
var w=window, p=w.__perf;
if(!p){p=w.__perf={loads:[],sets:[],clicks:[]};
 p.check=function(){var l=p.cur;if(!l)return;var now=performance.now();
  if(l.containersAt===null&&document.querySelectorAll('.field-container[data-index]').length>=l.fields)l.containersAt=now;
  if(l.controlsAt===null&&document.querySelector('.sae-controls[data-sae-source="'+CSS.escape(l.source)+'"]'))
   l.controlsAt=now;};
 new MutationObserver(p.check).observe(document.documentElement,
  {childList:true,subtree:true,attributes:true,attributeFilter:['data-sae-source']});
 w.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('[data-sae-command]');
  if(b)p.clicks.push({cmd:b.dataset.saeCommand,at:performance.now()});},true);
 document.addEventListener('playing',function(){p.playingAt=performance.now();},true);}
if(w.setFields&&!w.setFields.__perf){var orig=w.setFields;
 w.setFields=function(){var r=orig.apply(this,arguments);var now=performance.now();
  p.sets.push({at:now,args:JSON.stringify(Array.prototype.slice.call(arguments))});
  if(p.cur&&p.cur.fieldsSetAt===null)p.cur.fieldsSetAt=now;p.check();return r;};
 w.setFields.__perf=1;}
p.cur={source:source,fields:fields,startAt:performance.now(),fieldsSetAt:null,containersAt:null,controlsAt:null};
p.loads.push(p.cur);p.check();
})(%s,%d);
"""


@pytest.fixture
def load_probe():
    def probe(js: str, note: Any, _editor: Any) -> str:
        fields = list(note.fields)
        sources = [sound_filename(value) for value in fields if "[sound:" in value]
        return LOAD_PROBE % (json.dumps(sources[0] if sources else ""), len(fields)) + js

    gui_hooks.editor_will_load_note.append(probe)
    yield
    gui_hooks.editor_will_load_note.remove(probe)


def _last_load(web) -> dict[str, Any]:
    return wait_for_js_condition(
        web,
        "window.__perf && __perf.cur",
        lambda load: isinstance(load, dict) and load["controlsAt"] is not None and load["containersAt"] is not None,
        timeout=10,
    )


def _audio_notes(anki_mw, prefix: str, count: int, seconds: float = 3.0) -> list[Any]:
    media = Path(anki_mw.col.media.dir())
    first = media / f"{prefix}_0.mp3"
    generate_tone(first, seconds)
    notes = []
    for index in range(count):
        path = media / f"{prefix}_{index}.mp3"
        if index:
            shutil.copyfile(first, path)
        notes.append(basic_audio_note(anki_mw, path.name))
    return notes


def _process_rss_kb(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


def _uss_kb(pid: int) -> int:
    """Unique memory of a process: what it would free on exit (shared libraries excluded)."""
    total = 0
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        if line.startswith(("Private_Clean:", "Private_Dirty:")):
            total += int(line.split()[1])
    return total


def _webengine_uss_kb() -> int:
    """Unique memory of every QtWebEngineProcess below this process (renderers, GPU, utility)."""
    children: dict[int, list[int]] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                parent = int((entry / "stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
            children.setdefault(parent, []).append(int(entry.name))
    total, stack = 0, list(children.get(os.getpid(), []))
    while stack:
        pid = stack.pop()
        stack.extend(children.get(pid, []))
        try:
            if "QtWebEngine" in Path(f"/proc/{pid}/comm").read_text():
                total += _uss_kb(pid)
        except OSError:
            continue
    return total


def _open_browser(anki_mw, notes: list[Any]):
    import aqt

    query = "nid:" + ",".join(str(note.id) for note in notes)
    browser = aqt.dialogs.open("Browser", anki_mw, search=(query,))
    browser.show()
    wait_for_condition(lambda: browser.isVisible() and browser.table.len() == len(notes), timeout=30, message="browser")
    return browser


def _close_browser(browser) -> None:
    saved = [False]
    browser.editor.call_after_note_saved(lambda: saved.__setitem__(0, True))
    wait_for_condition(lambda: saved[0], timeout=10, message="browser save")
    browser.editor.set_note(None)
    browser.close()
    _settle(0.2)


def _select(browser, note) -> None:
    browser.table.select_single_card(note.card_ids()[0])
    wait_for_condition(
        lambda: browser.editor.note is not None and browser.editor.note.id == note.id, timeout=30, message="select"
    )


# --- P8, P11: startup ----------------------------------------------------------------------------


def test_p8_startup_cost(anki_mw) -> None:
    del anki_mw
    work = {name: ms for name, ms, _gc, _cpu in _work()}
    record("P8", "add-on import, own code (info)", work["import"], 5)
    record("P8", "Anki's loadAddons with only this add-on (info)", STARTUP["load_addons_ms"], 5)
    record("P8", "main_window_did_init hook (info)", work["main_window_did_init"], 5)
    total = STARTUP["load_addons_ms"] + work["main_window_did_init"]
    record("P8", "Anki's loadAddons + main_window_did_init hook", total, 5)
    check("P8")


def test_p11_engine_ready_and_idle_memory(anki_mw) -> None:
    del anki_mw
    runtime = _addon(".runtime")
    engine_client = _addon(".engine_client")
    live = runtime.client()
    wait_for_condition(lambda: live.state == "ready", timeout=10, message="engine ready")
    assert live.started_at is not None and live.ready_at is not None
    times = []
    for _ in range(REPS):
        fresh = engine_client.EngineClient([str(runtime.engine_path())], run_on_main=runtime.run_on_main)
        fresh.start()
        wait_for_condition(lambda c=fresh: c.state == "ready", timeout=10, message="fresh engine ready")
        times.append((fresh.ready_at - fresh.started_at) * 1000)
        fresh.stop()
    record("P11", "engine start until ready (median)", statistics.median(times), 30)
    _settle(0.5)
    record("P9", "engine RSS when idle", _process_rss_kb(live.process.pid) / 1024, 30, "MB")
    check("P11", "P9")


# --- P12, P2 first editor -------------------------------------------------------------------------


def test_p12_bundle_and_p2_first_editor(anki_mw, load_probe) -> None:
    del load_probe
    for name, limit in (("editor-core.js", 40), ("editor-lazy.js", 150)):
        largest = max((ADDON_DIR / "web").rglob(name), key=lambda path: path.stat().st_size)  # of all languages
        record("P12", f"{name} minified size ({largest.parent.name})", largest.stat().st_size / 1024, limit, "KB")
    (note,) = _audio_notes(anki_mw, "first", 1)
    load_ms, first_ms = [], []
    for _ in range(REPS):
        editor, parent = open_editor(anki_mw, note)
        try:
            load = _last_load(editor.web)
            first_ms.append(load["controlsAt"] - max(load["containersAt"], load["fieldsSetAt"] or 0))
            load_ms.append(wait_for_js(editor.web, "window.__snappyTest && __snappyTest.loadMs"))
        finally:
            editor.set_note(None)
            parent.close()
            _settle(0.1)
    record("P12", "editor-core.js first run (median)", statistics.median(load_ms), 5)
    record("P2", "first editor: fields exist → controls (median)", statistics.median(first_ms), 30)
    check("P12", "P2")


# --- P1, P2: Browser card switches ----------------------------------------------------------------

HEARTBEAT = """(() => {
  if (!window.__hb) {
    const channel = new MessageChannel();
    window.__hb = {last: performance.now(), longest: 0, on: false};
    channel.port1.onmessage = () => {
      const now = performance.now(), gap = now - __hb.last;
      if (__hb.on && gap > __hb.longest) __hb.longest = gap;
      __hb.last = now;
      setTimeout(() => channel.port2.postMessage(0), 0);
    };
    channel.port2.postMessage(0);
  }
  __hb.longest = 0; __hb.on = true; return 1;
})()"""


@pytest.mark.parametrize("files", ["one file each", "file count changes", "heard and drawn"])
def test_p1_p2_browser_card_switch(anki_mw, load_probe, files: str) -> None:
    del load_probe
    chips = files == "file count changes"
    if files == "heard and drawn":  # as a new user has it (SPEC C56, C57)
        configure(anki_mw, show_graph_by_default=True, play_on_open=True, repeat_playback_by_default=False)
    notes = _audio_notes(anki_mw, f"switch{int(chips)}", 6, 2.0)
    # With chips, every other note has two files: each switch adds or drops the file chip (C8).
    for index in range(1, len(notes), 2) if chips else ():
        notes[index]["Front"] += f" [sound:{sound_filename(notes[index - 1]['Front'])}]"
        anki_mw.col.update_note(notes[index])
    browser = _open_browser(anki_mw, notes)
    web = browser.editor.web
    hooks = gui_hooks.editor_will_load_note
    ours = [hook for hook in hooks._hooks if getattr(hook, "__module__", "") == ADDON_NUMERIC_ID]
    assert len(ours) == 1
    work = _work()

    def switch(count: int, with_addon: bool) -> list[dict[str, float]]:
        rows = []
        for index in range(count):
            _value(web, HEARTBEAT)
            before = len(work)
            note = notes[index % len(notes)]
            _select(browser, note)
            if with_addon:
                load = _last_load(web)
            _settle(0.6)
            row = {"blocked": _value(web, "(() => { __hb.on = false; return __hb.longest; })()")}
            if with_addon:
                timing = _value(web, "__snappyTest.timings[__snappyTest.timings.length - 1]")
                python_ms = sum(item[1] for item in work[before:] if item[0] == "editor_will_load_note")
                row["own"] = python_ms + timing["mountMs"]
                row["python"] = python_ms
                row["controls"] = load["controlsAt"] - max(load["containersAt"], load["fieldsSetAt"] or 0)
            rows.append(row)
        return rows[3:]

    try:
        _select(browser, notes[-1])
        _last_load(web)
        hooks.remove(ours[0])
        try:
            without = switch(13 + 3, with_addon=False)
        finally:
            hooks.append(ours[0])
        with_addon = switch(REPS * 3 + 3, with_addon=True)
    finally:
        _close_browser(browser)

    # The longest heartbeat gap of a switch, not the sum of gaps over 4 ms: that sum is a cliff just above
    # Anki's own median gap, so a few tenths of a millisecond flipped it between 0 and 4 ms.
    blocked_without = statistics.median(row["blocked"] for row in without)
    blocked_with = statistics.median(row["blocked"] for row in with_addon)
    noise = statistics.median(abs(row["blocked"] - blocked_without) for row in without)
    own = statistics.median(r["own"] for r in with_addon)
    heard = files == "heard and drawn"  # P1's limits are for a card without them; the owner has not set these yet
    record("P1", f"add-on code per switch, {files} (median)", own, float("inf") if heard else 1)
    python = statistics.median(r["python"] for r in with_addon)
    record("P1", f"of that in Python, {files} (info)", python, float("inf"))
    record("P1", f"longest page freeze per switch, {files}, Anki alone (info)", blocked_without, float("inf"))
    extra = blocked_with - blocked_without
    limit = float("inf") if heard else 2.5 if chips else round(1 + noise, 2)  # the owner's, 2026-12-21
    record("P1", f"longest page freeze per switch, {files}, with add-on minus alone", extra, limit)
    record(
        "P2",
        f"switch: fields set → controls, {files} (median)",
        statistics.median(r["controls"] for r in with_addon),
        16,
    )
    check("P1", "P2")


# --- P3: simple edits ----------------------------------------------------------------------------------


def _edit_ms(editor, note, command: str) -> float:
    """A click on ``command`` for ``note``, until its field holds the new file."""
    editor.set_note(note)
    _last_load(editor.web)
    source = sound_filename(note["Front"])
    click_selector(editor.web, button_selector(command), timeout=5)
    wait_for_condition(lambda: sound_filename(note.fields[0]) != source, timeout=10, message=command)
    new_name = sound_filename(note.fields[0])
    perf = wait_for_js_condition(
        editor.web, "window.__perf", lambda p: any(new_name in call["args"] for call in p["sets"]), timeout=5
    )
    click_at = next(c["at"] for c in reversed(perf["clicks"]) if c["cmd"] == command)
    set_at = next(c["at"] for c in perf["sets"] if new_name in c["args"])
    _settle(0.05)
    return set_at - click_at


@pytest.mark.parametrize(
    ("command", "label", "config"),
    [
        ("faster", "Faster", {}),
        ("convert", "Convert to WAV", {"output_format": "wav"}),
        ("reduce-size", "Compress Audio", {}),
    ],
)
def test_p3_click_until_field_holds_new_file(
    anki_mw, load_probe, command: str, label: str, config: dict[str, object]
) -> None:
    del load_probe
    manager = anki_mw.addonManager
    saved = manager.getConfig(ADDON_NUMERIC_ID) or {}
    manager.writeConfig(ADDON_NUMERIC_ID, {**saved, **config})
    notes = _audio_notes(anki_mw, command, REPS + 2, 3.0)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        times = [_edit_ms(editor, note, command) for note in notes]
    finally:
        editor.set_note(None)
        parent.close()
        manager.writeConfig(ADDON_NUMERIC_ID, saved)
    record("P3", f"{label} on a 3 s clip: click → field holds new file (median)", statistics.median(times[2:]), 40)
    check("P3")


# --- P4: neural edits ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("algorithm", "label"),
    [("standard", "Standard"), ("rnnoise", "RNNoise"), ("dpdfnet", "DPDFNet"), ("voice_only", "Spleeter")],
)
def test_p4_denoise_takes_the_models_own_time_and_little_more(
    anki_mw, load_probe, monkeypatch, algorithm: str, label: str
) -> None:
    """Click → field holds the new file, without the model's own compute time as the engine reports it."""
    del load_probe
    module = _addon(".editor_edits")
    add_to_media, model_ms = module._add_to_media, []

    def add(reply, *args):
        model_ms.append(reply["ok"]["model_ms"])
        return add_to_media(reply, *args)

    monkeypatch.setattr(module, "_add_to_media", add)
    manager = anki_mw.addonManager
    manager.writeConfig(
        ADDON_NUMERIC_ID, {**(manager.getConfig(ADDON_NUMERIC_ID) or {}), "denoise_algorithm": algorithm}
    )
    notes = _audio_notes(anki_mw, f"denoise_{algorithm}", REPS + 2, 3.0)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        times = [_edit_ms(editor, note, "denoise") for note in notes]
    finally:
        editor.set_note(None)
        parent.close()
    # The first edits also load the model: that counts once per session.
    beyond = [total - model for total, model in zip(times, model_ms, strict=True)][2:]
    record("P4", f"{label} on a 3 s clip, the model's own time (info)", statistics.median(model_ms[2:]), float("inf"))
    record(
        "P4",
        f"{label} on a 3 s clip: click → field holds new file, beyond the model (median)",
        statistics.median(beyond),
        20,
    )
    check("P4")


def _speech_notes(anki_mw, prefix: str, count: int) -> list[Any]:
    """3 s of a recorded word with pauses around it, for the detector of speech."""
    media = Path(anki_mw.col.media.dir())
    first = media / f"{prefix}_0.mp3"
    twice = ("-i", str(SPEECH), "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1")
    ffmpeg_convert(SPEECH, first, *twice, "-t", "3", "-ac", "1", "-ar", "44100", "-b:a", "128k")
    notes = []
    for index in range(count):
        path = media / f"{prefix}_{index}.mp3"
        if index:
            shutil.copyfile(first, path)
        notes.append(basic_audio_note(anki_mw, path.name))
    return notes


@pytest.mark.parametrize("cleaned", [True, False], ids=["cleaned", "as-is"])
@pytest.mark.parametrize("detector", ["silencedetect", "silero_vad"])
def test_p4_shorten_pauses_takes_the_models_own_time_and_little_more(
    anki_mw, load_probe, monkeypatch, detector: str, cleaned: bool
) -> None:
    """Click → field holds the new file. With the pauses looked for in a clip DPDFNet cleaned, or by Silero VAD, that is
    a neural edit (P4); without either, a simple one (P3)."""
    del load_probe
    module = _addon(".editor_edits")
    add_to_media, model_ms = module._add_to_media, []

    def add(reply, *args):
        model_ms.append(reply["ok"]["model_ms"] or 0)
        return add_to_media(reply, *args)

    monkeypatch.setattr(module, "_add_to_media", add)
    manager = anki_mw.addonManager
    saved = manager.getConfig(ADDON_NUMERIC_ID) or {}
    preprocess = f"pause_{detector.removesuffix('_vad')}_preprocess_denoise"
    manager.writeConfig(ADDON_NUMERIC_ID, {**saved, "pause_detection_algorithm": detector, preprocess: cleaned})
    make_notes = _speech_notes if detector == "silero_vad" else _audio_notes
    notes = make_notes(anki_mw, f"pauses_{detector}_{cleaned}", REPS + 2)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        times = [_edit_ms(editor, note, "remove-pauses") for note in notes]
    finally:
        editor.set_note(None)
        parent.close()
        manager.writeConfig(ADDON_NUMERIC_ID, saved)
    neural = cleaned or detector == "silero_vad"
    assert all(model_ms) == neural
    beyond = [total - model for total, model in zip(times, model_ms, strict=True)][2:]
    limit_id, limit, what = ("P4", 20, ", beyond the model") if neural else ("P3", 40, "")
    how = "" if detector == "silencedetect" else " with Silero, cleaned," if cleaned else " with Silero"
    label = f"Shorten Pauses{how} on a 3 s clip: click → field holds new file{what} (median)"
    record(limit_id, label, statistics.median(beyond), limit)
    check(limit_id)


@pytest.mark.parametrize("mode", ["direct", "pitch_tier"])
def test_p3_pitch_hum(anki_mw, load_probe, mode: str) -> None:
    del load_probe
    manager = anki_mw.addonManager
    saved = manager.getConfig(ADDON_NUMERIC_ID) or {}
    manager.writeConfig(ADDON_NUMERIC_ID, {**saved, "pitch_hum_mode": mode})
    notes = _speech_notes(anki_mw, f"hum_{mode}", REPS + 2)
    editor, parent = open_editor(anki_mw, notes[0])
    try:
        times = [_edit_ms(editor, note, "pitch-hum") for note in notes]
    finally:
        editor.set_note(None)
        parent.close()
        manager.writeConfig(ADDON_NUMERIC_ID, saved)
    name = {"direct": "Pitch-to-hum", "pitch_tier": "PitchTier"}[mode]
    label = f"Pitch Hum ({name}) on a 3 s clip: click → field holds new file (median)"
    record("P3", label, statistics.median(times[2:]), 40)
    check("P3")


# --- P5: graph ---------------------------------------------------------------------------------------

GRAPH = "__snappyTest.graph(0)"


@pytest.mark.parametrize(("seconds", "limit"), [(3.0, 20), (60.0, 150)], ids=["3s", "60s"])
def test_p5_graph_click_until_drawn(anki_mw, load_probe, seconds: float, limit: float) -> None:
    """Graph on a clip not graphed before (each note its own file), once the note has been shown for 0.5 s: click →
    the first frame with the graph. By then the 3 s clip was analyzed ahead of the click (owner, 2026-12-20: nobody
    clicks within 200 ms). The same code takes 12 to 20 ms there, by the processor's clock at the moment of the click:
    hence 20 (owner, 2026-12-24; 15 before). The 60 s clip is over the 10 s that allows, so its click waits for the
    analysis. Then, on the last graph: a resize redraw from the kept series, and a cursor move.
    """
    del load_probe
    notes = _audio_notes(anki_mw, f"graph{int(seconds)}", REPS + 2, seconds)
    editor, parent = open_editor(anki_mw, notes[0])
    times: list[float] = []
    try:
        for note in notes:
            editor.set_note(note)
            _last_load(editor.web)
            source = sound_filename(note["Front"])
            _settle(0.5)
            click_selector(editor.web, button_selector("graph"), timeout=5)
            _settle(0.05 if seconds < 10 else 0.2)  # asking for the state forces a layout: not before the frame
            state = wait_for_js_condition(
                editor.web,
                GRAPH,
                lambda g, s=source: g["sourceFilename"] == s and g["frames"]["paintedAt"] > 0,
                timeout=10,
            )
            perf = _value(editor.web, "window.__perf")
            click_at = next(c["at"] for c in reversed(perf["clicks"]) if c["cmd"] == "graph")
            times.append(state["frames"]["paintedAt"] - click_at)
            _settle(0.05)
        record(
            "P5",
            f"Graph on a {seconds:g} s clip: click → first frame with the graph (median)",
            statistics.median(times[2:]),
            limit,
        )
        if seconds == 60.0:
            redraws, cursor_moves = [], []
            for index in range(REPS + 2):
                before = _value(editor.web, GRAPH)["plot"]["redrawnAt"]
                editor.widget.resize(1000 if index % 2 == 0 else 1400, 800)
                state = wait_for_js_condition(
                    editor.web, GRAPH, lambda g, b=before: g["plot"]["redrawnAt"] > b, timeout=5
                )
                redraws.append(state["frames"]["drawMs"])
                _value(editor.web, f"__snappyTest.setCursor(0, {index * 2500})")
                cursor_moves.append(_value(editor.web, GRAPH)["frames"]["cursorMs"])
            record(
                "P5",
                "Graph, 60 s clip: redraw after a resize, from the kept series (median)",
                statistics.median(redraws[2:]),
                4,
            )
            record(
                "P5", "Graph, 60 s clip: a frame that moves the cursor (median)", statistics.median(cursor_moves[2:]), 1
            )
            drags = []
            for index in range(REPS + 2):
                drag = (
                    "(() => { const plot = document.querySelector('.sae-graph-plot'); "
                    "const rect = plot.getBoundingClientRect(); "
                    "const at = (type, ratio) => (type === 'pointerdown' ? plot : window).dispatchEvent("
                    "new MouseEvent(type, { bubbles: true, shiftKey: true, "
                    "clientX: rect.left + rect.width * ratio })); "
                    f"at('pointerdown', 0.2); at('pointermove', {0.35 + 0.1 * (index % 3)}); return 1; }})()"
                )
                _value(editor.web, drag)
                drags.append(_value(editor.web, GRAPH)["frames"]["selectionMs"])
                _value(editor.web, "window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))")
            record("P5", "Graph, 60 s clip: a frame that drags a selection (median)", statistics.median(drags[2:]), 1)
            zooms, pans = [], []
            for index in range(REPS + 2):
                for frames, init in ((zooms, "ctrlKey: true, deltaY: -150"), (pans, "shiftKey: true, deltaY: 150")):
                    before = _value(editor.web, GRAPH)["frames"]["paints"]
                    # What the wheel does: a zoom in at the plot's middle, then a pan; it paints in the next frame.
                    options = f"bubbles: true, cancelable: true, {init}, clientX: x"
                    wheel = f"new WheelEvent('wheel', {{ {options} }})"
                    _value(
                        editor.web,
                        "(() => { const plot = document.querySelector('.sae-graph-plot'); "
                        "const rect = plot.getBoundingClientRect(); const x = rect.left + rect.width / 2; "
                        f"plot.dispatchEvent({wheel}); return 1; }})()",
                    )
                    state = wait_for_js_condition(
                        editor.web, GRAPH, lambda g, b=before: g["frames"]["paints"] > b, timeout=5
                    )
                    frames.append(state["frames"]["zoomMs"])
                    _settle(0.05)
                if index % 2:
                    _value(editor.web, "document.querySelector('[data-testid=\"sae-zoom-fit-0\"]').click(), 1")
            record("P5", "Graph, 60 s clip: a wheel zoom frame (median)", statistics.median(zooms[2:]), 4)
            record("P5", "Graph, 60 s clip: a wheel pan frame (median)", statistics.median(pans[2:]), 4)
    finally:
        editor.set_note(None)
        parent.close()
    check("P5")


# --- P6: Play -----------------------------------------------------------------------------------------


def test_p6_play_click_until_playing(anki_mw, load_probe) -> None:
    del load_probe
    (note,) = _audio_notes(anki_mw, "play", 1, 3.0)
    editor, parent = open_editor(anki_mw, note)
    times = []
    try:
        _last_load(editor.web)
        play = button_selector("play")
        trusted_pointer_to_selector(editor.web, play, click=False)
        for _ in range(REPS + 2):
            _value(editor.web, "__perf.playingAt = null, 1")
            trusted_pointer_to_selector(editor.web, play, click=True)
            perf = wait_for_js_condition(editor.web, "window.__perf", lambda p: p["playingAt"] is not None, timeout=5)
            click_at = next(c["at"] for c in reversed(perf["clicks"]) if c["cmd"] == "play")
            times.append(perf["playingAt"] - click_at)
            click_selector(editor.web, play, timeout=5)  # Pause, through the toolbar
            wait_for_js_condition(
                editor.web, "__snappyTest.playback(0).state", lambda state: state == "paused", timeout=5
            )
            _value(editor.web, "(() => { __snappyTest.audio(0).currentTime = 0; return 1; })()")
            _settle(0.1)
    finally:
        editor.set_note(None)
        parent.close()
    record("P6", "Play: click → audio playing (median)", statistics.median(times[2:]), 20)
    check("P6")


def test_p6_play_from_a_moved_cursor(anki_mw, load_probe) -> None:
    """The real Ogg recording from a cursor inside it: Chromium can't seek there, so this has a way of its own."""
    del load_probe
    editor, parent, track = open_real_graph_editor(anki_mw, real_clip(anki_mw))
    times = []
    try:
        play = button_selector("play")
        _settle(0.3)
        for index in range(REPS + 2):
            _value(editor.web, f"__snappyTest.setCursor(0, {track['durationMs'] * (0.1 + 0.03 * index)})")
            trusted_pointer_to_selector(editor.web, play, click=False)
            _value(editor.web, "__perf.playingAt = null, 1")
            trusted_pointer_to_selector(editor.web, play, click=True)
            perf = wait_for_js_condition(editor.web, "window.__perf", lambda p: p["playingAt"] is not None, timeout=5)
            click_at = next(c["at"] for c in reversed(perf["clicks"]) if c["cmd"] == "play")
            times.append(perf["playingAt"] - click_at)
            click_selector(editor.web, play, timeout=5)
            _settle(0.05)
    finally:
        editor.set_note(None)
        parent.close()
    record("P6", "Play from a moved cursor, real Ogg: click → audio playing (median)", statistics.median(times[2:]), 20)
    check("P6")


# --- P10: dialog host ---------------------------------------------------------------------------------

FRAME = "window.__snappyDialogFrame || null"


def _dialogs() -> list[Any]:
    from PyQt6.QtWidgets import QApplication

    return [w for w in QApplication.topLevelWidgets() if hasattr(w, "run_js") and w.isVisible()]


def test_p10_settings_dialog_open(anki_mw) -> None:
    """The largest view: a card for each toolbar button with its settings."""
    host = _addon(".dialog_host").host()
    action = tools_menu_action(anki_mw, "Settings")

    def open_and_time() -> tuple[Any, float]:
        before = set(map(id, _dialogs()))
        clicked = time.time() * 1000
        action.trigger()
        wait_for_condition(lambda: any(id(w) not in before for w in _dialogs()), timeout=5, message="dialog")
        dialog = next(w for w in _dialogs() if id(w) not in before)
        frame = wait_for_js_condition(dialog, FRAME, lambda v: isinstance(v, float), timeout=5)
        assert wait_for_js(
            dialog, "document.querySelector('.sae-card').getBoundingClientRect().bottom > innerHeight"
        ), "no full page"
        wait_for_js_condition(dialog, "document.querySelectorAll('.sae-card').length", lambda v: v == 25, timeout=5)
        return dialog, frame - clicked

    def page_builds() -> int:
        return sum(1 for item in _work() if item[0] in {"dialog_host_start_page", "dialog_host_extra_start_page"})

    # The kept window's memory: unique memory of Anki and its web processes without and with it.
    host.prepare()
    wait_for_condition(host.is_ready, timeout=10, message="host ready")
    host.discard()
    _settle(1.0)
    before_kb = _uss_kb(os.getpid()) + _webengine_uss_kb()
    host.prepare()
    wait_for_condition(host.is_ready, timeout=10, message="host ready")
    _settle(1.0)
    after_kb = _uss_kb(os.getpid()) + _webengine_uss_kb()
    record("P10", "kept dialog window memory", (after_kb - before_kb) / 1024, 20, "MB")

    warm, cold = [], []
    builds = page_builds()
    for _ in range(REPS):
        wait_for_condition(host.is_ready, timeout=10, message="host ready")
        _settle(0.2)
        dialog, ms = open_and_time()
        warm.append(ms)
        dialog.close()
        _settle(0.1)
    assert page_builds() == builds, "a warm open built a new web page"
    for _ in range(REPS):
        host.discard()  # the next open builds the window cold
        _settle(0.2)
        dialog, ms = open_and_time()
        cold.append(ms)
        dialog.close()
    wait_for_condition(host.is_ready, timeout=10, message="host ready")
    record("P10", "Settings, window kept: click → first frame", statistics.median(warm), 16)
    record("P10", "Settings, window built cold: click → first frame", statistics.median(cold), 150)
    check("P10")


@pytest.mark.parametrize(
    ("name", "opener", "form"),
    [("Batch", "_open_batch", "batch-operation"), ("Export", "_open_export", "audio-export-controls")],
)
def test_p10_browser_dialog_open(anki_mw, name: str, opener: str, form: str) -> None:
    """The window with its form: from the browser's menu action, once the browser's editor has saved."""
    note = basic_audio_note(anki_mw, "p10_batch.wav")
    host = _addon(".dialog_host").host()
    host.prepare()
    wait_for_condition(host.is_ready, timeout=10, message="host ready")
    browser = open_browser(anki_mw, (note,))
    menu = _addon(".browser_menu")

    def open_and_time() -> float:
        clicked = time.time() * 1000
        getattr(menu, opener)(browser)
        wait_for_condition(lambda: bool(_dialogs()), timeout=5, message="dialog")  # Export reads the notes first
        dialog = _dialogs()[0]
        frame = wait_for_js_condition(dialog, FRAME, lambda v: isinstance(v, float), timeout=5)
        shown: list[Any] = []
        dialog.run_js(f"document.querySelector('[data-testid={form}]') !== null", shown.append)
        wait_for_condition(lambda: bool(shown), timeout=5, message="form")
        assert shown[0] is True, "the first frame came without the form"
        dialog.close()
        return frame - clicked

    warm, cold = [], []
    for _ in range(REPS):
        wait_for_condition(host.is_ready, timeout=10, message="host ready")
        _settle(0.2)
        warm.append(open_and_time())
    for _ in range(REPS):
        host.discard()
        _settle(0.2)
        cold.append(open_and_time())
    close_browser(browser)
    record("P10", f"{name}, window kept: menu → first frame", statistics.median(warm), 16)
    record("P10", f"{name}, window built cold: menu → first frame", statistics.median(cold), 150)
    check("P10")


# --- P9: memory over 500 switches and 200 edits -------------------------------------------------------


# Edits before the first sample: the first played file starts Chromium's media stack once (~4 MB).
EDIT_WARMUP = 10


def test_p9_memory_stays_flat(anki_mw, load_probe) -> None:
    del load_probe
    runtime = _addon(".runtime")
    engine = runtime.client()
    notes = _audio_notes(anki_mw, "memory", EDIT_WARMUP + 200, 1.0)
    browser = _open_browser(anki_mw, notes)
    web = browser.editor.web
    hooks = gui_hooks.editor_will_load_note
    (ours,) = [hook for hook in hooks._hooks if getattr(hook, "__module__", "") == ADDON_NUMERIC_ID]
    page = web.page()
    wait_for_condition(lambda: page.renderProcessPid() > 0, message="the page's process")
    renderer = page.renderProcessPid()

    def sample() -> tuple[int, int]:
        """The renderer's unique memory (KB) and the page's JS heap (bytes), after a full collection."""
        heap = _value(web, "(() => { gc(); return performance.memory.usedJSHeapSize; })()")
        return _uss_kb(renderer), heap

    def floor_growth(samples: list[Any]) -> float:
        """Growth of the lowest value, so a sawtooth does not count; a leak does."""
        return min(samples[-3:]) - min(samples[:3])

    def switches(count: int, with_addon: bool) -> tuple[float, float]:
        for index in range(50):  # warm up caches first
            _select(browser, notes[index % 6])
        samples = []
        for index in range(count):
            if index % 25 == 0:
                samples.append(sample())
            _select(browser, notes[index % 6])
            if with_addon:
                _last_load(web)
            else:
                _settle(0.02)
        _settle(1.0)
        samples.append(sample())
        return floor_growth([s[0] for s in samples]) / 1024, floor_growth([s[1] for s in samples]) / 2**20

    try:
        hooks.remove(ours)
        try:
            alone, alone_heap = switches(500, with_addon=False)
        finally:
            hooks.append(ours)
        with_addon, with_heap = switches(500, with_addon=True)
        web_samples, engine_samples = [], []
        for index, note in enumerate(notes, start=-EDIT_WARMUP):
            if index >= 0 and index % 10 == 0:
                web_samples.append(sample())
                engine_samples.append(_uss_kb(engine.process.pid))
            _select(browser, note)
            _last_load(web)
            source = sound_filename(note["Front"])
            click_selector(web, button_selector("faster"), timeout=5)
            wait_for_condition(
                lambda n=browser.editor.note, s=source: sound_filename(n.fields[0]) != s, timeout=10, message="edit"
            )
        _settle(1.0)
        web_samples.append(sample())
        engine_samples.append(_uss_kb(engine.process.pid))
        assert web.page().renderProcessPid() == renderer
        edits = floor_growth([s[0] for s in web_samples]) / 1024
        edits_heap = floor_growth([s[1] for s in web_samples]) / 2**20
        engine_growth = floor_growth(engine_samples) / 1024
    finally:
        _close_browser(browser)
    record("P9", "JS heap growth, 500 switches, Anki alone (info)", alone_heap, 4e9, "MB")
    record("P9", "JS heap growth, 500 switches, with add-on", with_heap, 5, "MB")
    record("P9", "JS heap growth, 200 edits", edits_heap, 5, "MB")
    record("P9", "editor renderer growth, 500 switches, Anki alone (info)", alone, float("inf"), "MB")
    record("P9", "editor renderer growth, 500 switches, with add-on", with_addon, 5, "MB")
    # 10 MB, the owner's decision of 2026-12-19: Chromium's own memory per field change varies 2-28 KB
    # with the renderer's history, even for Anki alone; no DOM, listener or JS growth of ours was found.
    record("P9", "editor renderer growth, 200 edits", edits, 10, "MB")
    record("P9", "engine growth, 200 edits", engine_growth, 5, "MB")
    check("P9")


# --- The reviewer: its hooks and edits, for P7 --------------------------------------------------------


@pytest.mark.allow_native_playback(reviewer=True)
def test_reviewer_answers_and_edits(anki_mw) -> None:
    configure(anki_mw, enable_reviewer_editor=True)
    reviewer, note, _clip, ord_ = prepare_reviewer(anki_mw, "perf_reviewer.mp3")
    shown = "document.querySelector('.sae-controls') !== null"
    for _ in range(REPS):
        show_answer(reviewer)
        wait_for_js_condition(reviewer.web, shown)
        reviewer._showQuestion()
        wait_for_js_condition(reviewer.web, f"!({shown})")
    show_answer(reviewer)
    wait_for_js_condition(reviewer.web, shown)
    for _ in range(5):
        before = sound_filename(anki_mw.col.get_note(note.id).fields[ord_])
        click_selector(reviewer.web, button_selector("slower", ord_))
        wait_for_condition(
            lambda before=before: sound_filename(anki_mw.col.get_note(note.id).fields[ord_]) != before,
            timeout=10.0,
            message="The note kept its audio",
        )
    leave_review(anki_mw)
    counted = [item for item in _work() if item[0] in {"card_will_show", "reviewer_saved"}]
    record("P7", f"reviewer: longest of {len(counted)} (info)", max(item[1] for item in counted), 4e9)


def test_a_batch_and_a_trigger_run(anki_mw) -> None:
    """Both work on threads of their own; what is left for the main thread counts for P7."""
    notes = _audio_notes(anki_mw, "perf_batch", 24, seconds=1.0)
    with browser_dialog(anki_mw, *notes) as dialog:
        choose(dialog, "batch-operation", "volume_up")
        press(dialog, "batch-start")
        controller = dialog.controller
        wait_for_condition(lambda: controller.finished, timeout=60, message="the batch did not end")
    assert all("__aqe_" in sound_filename(anki_mw.col.get_note(note.id).fields[0]) for note in notes)

    configure(anki_mw, audio_trigger_rules=[convert(anki_mw, "add")])
    generate_tone(Path(anki_mw.col.media.dir()) / "perf_trigger.wav", 1.0)
    for _ in range(3):
        converted(anki_mw, add_note_in_add_window(anki_mw, "perf_trigger.wav"), "perf_trigger.wav")
    configure(anki_mw, audio_trigger_rules=[])
    counted = [item for item in _work() if item[0] in {"run_done", "note_added", "trigger_done", "dialog_command"}]
    assert {item[0] for item in counted} == {"run_done", "note_added", "trigger_done", "dialog_command"}
    record("P7", f"batch and triggers: longest of {len(counted)} (info)", max(item[1] for item in counted), 4e9)


# --- P7: last, over everything above ------------------------------------------------------------------


def test_p7_no_main_thread_work_over_4_ms(anki_mw) -> None:
    del anki_mw
    work = _work()
    assert work, "no main-thread work was recorded; is SNAPPY_TEST_MODE set?"
    by_name: dict[str, list[tuple[str, float, float, float]]] = {}
    for item in work:
        by_name.setdefault(item[0], []).append(item)
    for name, items in sorted(by_name.items()):
        _, wall, gc_ms, cpu = max(items, key=lambda item: item[1])
        over = sum(1 for item in items if item[1] > 4)
        record("P7", f"{name}: longest (gc {gc_ms:.1f}, cpu {cpu:.1f}), {over}/{len(items)} > 4 (info)", wall, 4e9)
    for name, items in sorted(by_name.items()):
        slow = [(index, item[1]) for index, item in enumerate(items, 1) if item[1] > 4]
        if slow:
            which = ", ".join(f"#{index} {ms:.1f} ms" for index, ms in slow)
            record("P7", f"{name} over 4 ms: {which} of {len(items)} (info)", len(slow), 4e9, "")
    exempt = [item for item in work if item[0] in P7_EXCEPTIONS]
    if exempt:
        record("P7", "exception: session window page load, first show (info)", max(item[1] for item in exempt), 4e9)
    counted = [item for item in work if item[0] not in P7_EXCEPTIONS]
    ranked = sorted(counted, key=lambda item: item[1], reverse=True)
    allowed, held = ranked[:P7_TOLERATED], ranked[P7_TOLERATED:]
    record("P7", f"longest main-thread work ({allowed[0][0]}), tolerated once a run (info)", allowed[0][1], 4e9)
    assert held, "too few main-thread calls were recorded to hold P7"
    record("P7", f"longest main-thread work but one ({held[0][0]}) of {len(counted)}", held[0][1], 4)
    check("P7")
