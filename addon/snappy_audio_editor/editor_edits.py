"""The commands that make a new file: they ask the engine, and put the result into the field."""

from __future__ import annotations

import weakref
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aqt import mw

from . import runtime, trigger_hooks
from .contracts import CONVERT_FORMAT_VALUES
from .errors import (
    AQE_AUDIO_PROCESSING_FAILED,
    AQE_GRAPH_ANALYSIS_FAILED,
    AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING,
    AQE_MEDIA_REFERENCED_AUDIO_MISSING,
    SUPPORT_REPORT_HINT,
)
from .field_session import FieldSession
from .jobs import discard, uses_model, with_parameters
from .l10n import tr
from .operations import (
    PAUSE_KEYS,
    EditConfig,
    EditState,
    already_in_format,
    compress_params,
    compress_summary,
    convert_params,
    convert_summary,
    denoise_label,
    denoise_params,
    denoise_summary,
    format_label,
    loudness_params,
    make_output_stem,
    operation_summary,
    pitch_hum_params,
    pitch_hum_summary,
    processing_status,
    region_params,
    region_summary,
    render_params,
    shorten_pauses_params,
    shorten_pauses_summary,
)
from .pause_artifacts import new_run
from .persistent_undo import Edit
from .presets import chosen_format, preset_by_id, run_steps
from .sound_refs import (
    replace_sound_reference,
)
from .toolbar import LIMIT, graph_settings, pause_settings, quick_settings, quick_value

if TYPE_CHECKING:
    from collections.abc import Generator

    from .contracts import (
        DrawEvent,
    )
from .editor import GRAPH_STALE, RECOVERY_STALE
from .editor_fields import add_beside, add_to, show_file
from .editor_session import (
    NO_AUDIO,
    REFERENCED_AUDIO_MISSING,
    EditorSession,
    current_config,
    drop_prefetch,
    is_index,
    media_dir,
    model_keeper,
    once_saved,
    reference_of,
    send,
    send_error,
    send_status,
    session_of,
    trash,
)

COMMAND_FAILED = tr("Audio processing failed.")
PRESET_NO_CHANGES = tr("Preset made no changes.")
CANCELLED = "AQE-ENGINE-CANCELLED"
PROCESSING_LABEL = tr("Processing with ffmpeg")
# CompressCommand's fields and the quick settings they come from (F-TB-12)
COMPRESS_FIELDS = {
    "mode": "size_reduction_mode",
    "bitrate_kbps": "size_reduction_bitrate_kbps",
    "sample_rate_hz": "size_reduction_sample_rate_hz",
    "channels": "size_reduction_channels",
}


def _edit_config(editor: Any, fs: FieldSession) -> dict[str, Any]:
    """The settings for an edit of ``fs``'s file, which writes the format of a rule that converts it (SPEC C55)."""
    config = current_config()
    wanted = trigger_hooks.toolbar_format(editor.note, _field_name(editor, fs), fs.current_filename, config)
    return config if wanted is None else {**config, "output_format": wanted}


def _field_name(editor: Any, fs: FieldSession) -> str:
    return list(editor.note.keys())[fs.ord]


def start_edit(editor: Any, session: EditorSession, fs: FieldSession, op: str, value: object = None) -> None:
    """Re-render the base file with the accumulated state after ``op`` (F-OPS-05), with the field's own step."""
    config = _edit_config(editor, fs)
    edit_config = EditConfig.from_config(config).with_value(op, value)
    _render_state(editor, session, fs, fs.state.apply(op, edit_config), config, operation_summary(op, edit_config))


def _render_state(
    editor: Any, session: EditorSession, fs: FieldSession, state: EditState, config: dict[str, Any], summary: str
) -> None:
    """Render the base file with everything ``state`` has accumulated (F-OPS-05)."""
    output_format = config.get("output_format", "source")
    source, stem = str(media_dir() / fs.base_filename), make_output_stem(fs.base_filename, output_format)
    output_dir = str(runtime.output_dir())
    params = render_params(source, output_dir, stem, state, output_format)
    if state.pauses is not None:
        pauses = pause_settings({**pause_settings(config), **dict(state.pauses)})
        try:
            run = str(new_run(runtime.artifact_root(), fs.base_filename))
        except ValueError as error:
            send_error(editor, session.token, fs.ord, str(error), AQE_AUDIO_PROCESSING_FAILED)
            return
        limit_db = int(quick_settings(config)["dpdfnet_attn_limit_db"])
        cut = shorten_pauses_params(source, output_dir, stem, pauses, config, run, datetime.now(), limit_db=limit_db)
        (step,) = cut["steps"]
        params["steps"].append(step)
        if step["preprocess_denoise"] or step["detector"] == "silero_vad":
            model_keeper().used()
    _render(editor, session, fs, fs.begin_edit(state), params, summary)
    if state.pauses is not None:
        runtime.clean_up_artifacts()


def convert(editor: Any, session: EditorSession, fs: FieldSession, target: object, source: object) -> None:
    """Write the current file in another format; the result is the new base (F-TB-11, F-OPS-06, F-OPS-17).

    ``source`` comes from the page's Convert to MP3 offer (F-PLY-05): the file it could not play.
    """
    assert mw is not None and mw.col is not None
    if not isinstance(target, str) or target not in CONVERT_FORMAT_VALUES:
        return
    if source is not None and source != fs.current_filename:
        send_status(editor, session.token, fs.ord, "error", RECOVERY_STALE)
        return
    label = already_in_format(fs.current_filename, target)
    if label is not None:
        send_status(editor, session.token, fs.ord, "info", tr("Already in {0} format.", label))
        return
    current = Path(mw.col.media.dir()) / fs.current_filename
    params = convert_params(
        str(current), str(runtime.output_dir()), make_output_stem(fs.current_filename, target), target
    )
    label = tr("Converting to {0}", format_label(target))
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, convert_summary(target), label)


def compress(editor: Any, session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> None:
    """Compress the current file to MP3 with the field's level and caps; the result is the new base (F-TB-12,
    F-OPS-06, F-OPS-18). A value out of its setting falls back to the saved one, as the original's did."""
    assert mw is not None and mw.col is not None
    saved = quick_settings(current_config())
    caps = {key: quick_value(key, command.get(field)) for field, key in COMPRESS_FIELDS.items()}
    caps = {key: saved[key] if value is None else value for key, value in caps.items()}  # type: ignore[literal-required]
    current = Path(mw.col.media.dir()) / fs.current_filename
    params = compress_params(
        str(current), str(runtime.output_dir()), make_output_stem(fs.current_filename, "mp3"), caps
    )
    summary = compress_summary(str(caps["size_reduction_mode"]))
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, summary, tr("Compressing audio"))


def same_loudness(editor: Any, session: EditorSession, fs: FieldSession) -> None:
    """Make the current file as loud as every other one; the result is the new base (SPEC C17)."""
    output_format = _edit_config(editor, fs).get("output_format", "source")
    stem = make_output_stem(fs.current_filename, output_format)
    source = str(media_dir() / fs.current_filename)
    params = loudness_params(source, str(runtime.output_dir()), stem, output_format)
    pending = fs.begin_edit(EditState(), new_base=True)
    _render(editor, session, fs, pending, params, tr("Set to the same loudness."), tr("Measuring loudness"))


def delete_region(editor: Any, session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> None:
    """Cut the graph's selection out of the current file, or everything else; the result is the new base (F-TB-18,
    F-OPS-06, F-OPS-21). The engine refuses a selection that leaves nothing or changes nothing."""
    assert mw is not None and mw.col is not None
    start_ms, end_ms, keep = command.get("start_ms"), command.get("end_ms"), command.get("keep")
    if not is_index(start_ms) or not is_index(end_ms) or not isinstance(keep, bool):
        return
    assert isinstance(start_ms, int) and isinstance(end_ms, int)
    if command.get("source") != fs.current_filename:
        send_error(editor, session.token, fs.ord, GRAPH_STALE, AQE_GRAPH_ANALYSIS_FAILED)
        return
    current = Path(mw.col.media.dir()) / fs.current_filename
    copies = command.get("beside") is True and keep  # Copy Region (SPEC C14)
    config = current_config() if copies else _edit_config(editor, fs)
    output_format = config.get("output_format", "source")
    stem = make_output_stem(fs.current_filename, output_format)
    params = region_params(str(current), str(runtime.output_dir()), stem, start_ms, end_ms, output_format, keep=keep)
    if copies:  # this file and its state stay as they are
        to, names = command.get("to", fs.ord), list(editor.note.keys())
        if not is_index(to) or to >= len(names):
            return
        summary = region_summary(start_ms, end_ms, keep=keep, beside=True)
        if to != fs.ord:
            summary = tr("Copied selection {0} into {1}.", f"{start_ms}-{end_ms} ms", names[to])
        _render(editor, session, fs, fs.begin_edit(fs.state), params, summary, tr("Copying region"), to=to)
        return
    summary = region_summary(start_ms, end_ms, keep=keep)
    label = tr("Deleting rest with ffmpeg") if keep else tr("Deleting region with ffmpeg")
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, summary, label)


def denoise(editor: Any, session: EditorSession, fs: FieldSession, algorithm: object, requested_limit: object) -> None:
    """Remove noise from the current file; the result is the new base (F-TB-14, F-OPS-06, F-OPS-12..15)."""
    config = _edit_config(editor, fs)
    chosen = str(quick_value("denoise_algorithm", algorithm) or quick_settings(config)["denoise_algorithm"])
    post_filter = bool(config.get("deep_filter_post_filter", True))
    limit_db = int(quick_value(LIMIT, requested_limit) or quick_settings(config)["dpdfnet_attn_limit_db"])
    output_format = config.get("output_format", "source")
    stem = make_output_stem(fs.current_filename, output_format)
    params = denoise_params(
        str(media_dir() / fs.current_filename),
        str(runtime.output_dir()),
        stem,
        chosen,
        output_format,
        post_filter=post_filter,
        limit_db=limit_db,
    )
    model_keeper().used()
    summary, label = denoise_summary(chosen, limit_db), denoise_label(chosen)
    _render(editor, session, fs, fs.begin_edit(EditState(), new_base=True), params, summary, label)


def shorten_pauses(editor: Any, session: EditorSession, fs: FieldSession, command: dict[str, Any]) -> None:
    """Cut the pauses with the field's level and numbers, on top of its speed and volume (F-TB-13, F-OPS-05,
    F-OPS-10). A value that is none falls back to the saved one."""
    config = _edit_config(editor, fs)
    chosen = {
        "pause_aggressiveness": command.get("aggressiveness"),
        "pause_detection_algorithm": command.get("detector"),
    }
    detector = quick_value("pause_detection_algorithm", command.get("detector")) or "silencedetect"
    chosen |= {key: command.get(field) for field, key in PAUSE_KEYS[str(detector)].items()}
    known = {key: value for key, value in chosen.items() if quick_value(key, value) is not None}
    level = pause_settings({**pause_settings(config), **known})["pause_aggressiveness"]
    state = EditState(fs.state.speed, fs.state.volume_db, tuple(known.items()))
    _render_state(editor, session, fs, state, config, shorten_pauses_summary(level))


def pitch_hum(editor: Any, session: EditorSession, fs: FieldSession, mode: object, settings: object) -> None:
    """Turn the current file into a hum with its pitch, found with the field's own graph settings; the result is the new
    base (F-TB-15, F-OPS-06, F-OPS-19, F-OPS-20)."""
    config = _edit_config(editor, fs)
    chosen = str(quick_value("pitch_hum_mode", mode) or quick_settings(config)["pitch_hum_mode"])
    output_format = config.get("output_format", "source")
    params = pitch_hum_params(
        str(media_dir() / fs.current_filename),
        str(runtime.output_dir()),
        make_output_stem(fs.current_filename, output_format),
        chosen,
        graph_settings(config, settings),
        output_format,
    )
    pending = fs.begin_edit(EditState(), new_base=True)
    _render(editor, session, fs, pending, params, pitch_hum_summary(chosen), tr("Rendering pitch hum"))


def run_preset(editor: Any, session: EditorSession, fs: FieldSession, preset_id: object) -> None:
    """Run a saved preset's steps on the current file, one after another; the last file is the new base (F-TB-10,
    F-OPS-06, F-PRE-02). Then its graph is drawn, if it has one."""
    config = current_config()
    try:
        preset = preset_by_id(config, preset_id)
    except ValueError as error:
        send_error(editor, session.token, fs.ord, str(error), AQE_AUDIO_PROCESSING_FAILED)
        return
    draw: DrawEvent | None = None
    if preset.graph is not None:
        draw = {"type": "draw", "note": session.token, "ord": fs.ord, "settings": preset.graph}
    root, source = runtime.artifact_root(), media_dir() / fs.current_filename
    last_format = "source"  # a preset keeps the clip's format, unless it converts it or a rule does
    if chosen_format(preset.steps, config) is None:
        name = _field_name(editor, fs)
        last_format = trigger_hooks.toolbar_format(editor.note, name, fs.current_filename, config) or last_format
    steps = run_steps(
        preset,
        config,
        source,
        runtime.output_dir(),
        lambda name: new_run(root, name),
        last_format=last_format,
    )
    try:
        params = next(steps, None)
    except ValueError as error:  # no room for Shorten Pauses' folder (Windows)
        send_error(editor, session.token, fs.ord, str(error), AQE_AUDIO_PROCESSING_FAILED)
        return
    if params is None:
        if draw is not None:
            send(editor, draw)
        else:
            send_status(editor, session.token, fs.ord, "info", PRESET_NO_CHANGES)
        return
    settings = [(step.operation, with_parameters(step.operation, config, step.parameters)) for step in preset.steps]
    if any(uses_model(*each) for each in settings):
        model_keeper().used()
    label = tr("Running {0}...", preset.name)
    pending = fs.begin_edit(EditState(), new_base=True)
    _render(editor, session, fs, pending, params, preset.name, label, steps=steps, draw=draw)
    runtime.clean_up_artifacts()


def _render(
    editor: Any,
    session: EditorSession,
    fs: FieldSession,
    generation: int,
    params: dict[str, Any],
    summary: str,
    label: str = PROCESSING_LABEL,
    *,
    steps: Generator[dict[str, Any], Path] | None = None,
    draw: DrawEvent | None = None,
    to: int | None = None,
) -> None:
    """Run the engine render for ``generation``, ``label`` saying so meanwhile; its file goes into the field with
    ``summary`` as status: in the place of the current file, or beside it, or in the field ``to``. A preset's further
    ``steps`` run first, each on the file before; ``draw`` follows the end."""
    assert mw is not None and mw.col is not None
    if not Path(params["source"]).is_file():
        fs.abandon(generation)
        send_error(editor, session.token, fs.ord, REFERENCED_AUDIO_MISSING, AQE_MEDIA_REFERENCED_AUDIO_MISSING)
        return
    drop_prefetch(editor, fs)
    editor_ref = weakref.ref(editor)
    token = session.token
    show_commands = bool(current_config().get("show_ffmpeg_commands", False))

    key = fs.key

    def answered(reply: dict[str, Any]) -> dict[str, Any]:  # reader thread
        if steps is not None and "ok" in reply:
            output = Path(reply["ok"]["output"])
            if not fs.is_current(generation):
                steps.close()
                discard(output)
                return {**reply, "media": None}
            try:
                return {"next": steps.send(output)}
            except StopIteration:
                pass  # that was the last one
            except ValueError as error:
                return {"error": {"code": AQE_AUDIO_PROCESSING_FAILED, "message": str(error)}}
        elif steps is not None:
            steps.close()
        return _add_to_media(reply, fs, generation, media)

    def done(reply: dict[str, Any]) -> None:
        if "next" in reply:
            if _is_current(editor_ref, token, fs, generation):
                request(reply["next"])
            elif steps is not None:
                steps.close()  # it deletes the file of the step before
            return
        _on_render_done(editor_ref, token, fs, key, generation, reply, summary, denoises=denoises, draw=draw, to=to)

    def progress(update: dict[str, Any]) -> None:
        argv = update.get("ffmpeg_equivalent")
        editor = editor_ref()
        if argv is None or editor is None or not _is_current(editor_ref, token, fs, generation):
            return
        text, title = processing_status(argv, label, show_commands=show_commands)
        send(
            editor, {"type": "status", "note": token, "ord": fs.ord, "kind": "processing", "text": text, "title": title}
        )

    media = mw.col.media
    denoises = any(step["op"] == "denoise" for step in params["steps"])

    def request(params: dict[str, Any]) -> None:
        session.requests[key] = runtime.client().request(
            "render", params, key=key, callback=done, on_reply=answered, on_progress=progress
        )

    request(params)


def _is_current(editor_ref: weakref.ref[Any], token: str, fs: FieldSession, generation: int) -> bool:
    """Whether the editor still shows the file this job was for, unchanged (F-UX-04, F-OPS-22)."""
    editor = editor_ref()
    session = session_of(editor)
    if editor is None or session is None or session.token != token or editor.note is None:
        return False
    return any(fs is each for each in session.fields.get(fs.ord, ())) and fs.is_current(generation)


def _add_to_media(reply: dict[str, Any], fs: FieldSession, generation: int, media: Any) -> dict[str, Any]:
    """On the engine reader thread: copy the result into the collection's media (disk I/O, P7).

    A job that is already stale writes nothing (F-OPS-22). The temporary output is always removed.
    """
    if "ok" not in reply:
        return reply
    output = Path(reply["ok"]["output"])
    try:
        return {**reply, "media": media.add_file(str(output)) if fs.is_current(generation) else None}
    finally:
        discard(output)


def _on_render_done(
    editor_ref: weakref.ref[Any],
    token: str,
    fs: FieldSession,
    key: str,
    generation: int,
    reply: dict[str, Any],
    summary: str,
    *,
    denoises: bool = False,
    draw: DrawEvent | None = None,
    to: int | None = None,
) -> None:
    editor = editor_ref()
    session = session_of(editor)
    if session is not None and session.token == token:
        session.requests.pop(key, None)
    if editor is None or not _is_current(editor_ref, token, fs, generation):
        trash(reply.get("media"))  # moved on while the file was copied: take it back out
        return  # dropped silently (F-UX-04, F-OPS-22)
    if "ok" not in reply:
        fs.abandon(generation)
        error = reply.get("error", {})
        text = str(error.get("message", COMMAND_FAILED))
        if (error.get("detail") or {}).get("unchanged"):  # nothing went wrong: the file is small enough (F-OPS-18)
            send_status(editor, token, fs.ord, "info", text)
            return
        if denoises:  # F-OPS-16
            text = f"{text} {SUPPORT_REPORT_HINT}"
        send_error(editor, token, fs.ord, text, str(error.get("code", AQE_AUDIO_PROCESSING_FAILED)))
        return

    def apply() -> None:
        if _is_current(editor_ref, token, fs, generation):
            if to is None:
                _apply_output(editor, fs, generation, reply["media"], token, summary)
            elif to == fs.ord:
                add_beside(editor, fs, generation, reply["media"], token, summary)
            else:
                fs.abandon(generation)
                add_to(editor, fs, to, reply["media"], summary, made=True)
            if draw is not None and fs.current_filename == reply["media"]:
                send(editor, draw)
        else:
            trash(reply["media"])

    once_saved(editor, apply)


def _apply_output(editor: Any, fs: FieldSession, generation: int, name: str, token: str, summary: str) -> None:
    old_html = editor.note.fields[fs.ord]
    reference = reference_of(old_html, fs)
    if reference is None:
        fs.abandon(generation)
        send_error(editor, token, fs.ord, NO_AUDIO, AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING)
        trash(name)
        return
    old_filename, old_base, old_state = fs.current_filename, fs.base_filename, fs.state
    trigger_hooks.on_toolbar_file(editor.note, _field_name(editor, fs), old_filename, name, current_config())
    fs.finish(generation, name, summary)
    new_html = replace_sound_reference(old_html, reference, name)
    show_file(editor, fs, token, new_html, summary)
    runtime.persistent_undo().record(
        Edit(
            media_dir=media_dir(),
            note_id=fs.note_id,
            ord=fs.ord,
            old_html=old_html,
            new_html=new_html,
            old_filename=old_filename,
            new_filename=name,
            old_base=old_base,
            new_base=fs.base_filename,
            old_state=old_state,
            new_state=fs.state,
            summary=summary,
        )
    )
