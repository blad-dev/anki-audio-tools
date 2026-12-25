# Feature inventory of the original add-on

This is the parity checklist for Snappy Audio Editor. It lists the user-visible functionality of the original add-on: Anki Audio Quick Editor 1.9.0rc3, tag `original-1.9`, minimum Anki 25.09.

Every item has an ID. The acceptance tests in [ACCEPTANCE.md](ACCEPTANCE.md) refer to these IDs. v2 must implement every item unless [SPEC.md §3](SPEC.md#3-agreed-changes-to-functionality) changes it.

Source paths are relative to `original-1.9:addon/anki_audio_quick_editor/` unless they start with `settings_ui/`. Read them with `git show original-1.9:<path>`, or in the reference worktree `.worktrees/main`.

The English locale `original-1.9:addon/anki_audio_quick_editor/locales/en.json` is the complete list of user-visible strings. Use it as a second checklist.

## F-ENT: Entry points

- **F-ENT-01: Startup order.** On `main_window_did_init`, the add-on runs these steps in order:
  1. Config migration: deep-merge the defaults and stamp `_config_version`.
  2. File logging.
  3. Diagnostics.
  4. Log level.
  5. Engine/runtime check.
  6. Editor integration.
  7. Browser integration.
  8. Reviewer integration.
  9. Trigger integration.
  10. Tools menu.

  Each step is wrapped so that a crash is recorded in diagnostics and the remaining steps still run (`__init__.py`).
- **F-ENT-02: Install and delete hooks.** `addon_manager_will_install_addon` and `addons_dialog_will_delete_addons` release every file handle the add-on holds, so Windows can replace or delete the files. `addon_manager_did_install_addon` reopens them.
- **F-ENT-03: Config button.** `setConfigAction` makes the Add-ons → Config button open the add-on's own Settings dialog instead of Anki's JSON editor.
- **F-ENT-04: Tools menu.** Tools → *add-on name* submenu with:
  - "Show/Hide audio editor": the reviewer toggle. Its label and enabled state refresh on `aboutToShow`.
  - A separator.
  - "Settings".
- **F-ENT-05: Browser menu.** The Cards menu gets "Run Audio Batch Operation…" and "Export Audio…".
  - Both first wait for the Browser editor's `saveNow`: retry every 50 ms, up to 100 times.
  - Warnings: "No cards are selected." and "The selected cards do not expose any note fields."
- **F-ENT-06: Reviewer context menu.** A separator, then "Show/Hide audio editor".
- **F-ENT-07: Card Templates window.**
  - A rich-text hint about `{{aqe-audio-panel:FieldName}}`, with a "Watch the setup video" link.
  - An "Add audio Editor" button next to Add Field. It opens Anki's field picker and inserts the filter tag, and it is hidden on the Styling tab.
- **F-ENT-08: No global shortcuts.** Keyboard handling exists only inside the graph (F-GRA).

## F-FLD: Which fields get controls

- **F-FLD-01: Supported extensions.** A field gets controls when its HTML contains a `[sound:…]` reference with one of these extensions: aac, flac, m4a, mp3, oga, ogg, opus, wav, webm (`sound_refs.py`).
- **F-FLD-02: Only the first reference counts.** Only the first supported reference is edited and replaced; unsupported references before it are skipped. If no reference has a supported extension, the field gets no controls. v2 lets the user pick any supported file instead (SPEC C8).
- **F-FLD-03: Parsing.** The parser tolerates `]` inside filenames and HTML entities.
- **F-FLD-04: Per-field state.** State is kept separately for each field ord:
  - quick settings
  - playback
  - graph
  - selection
  - history
  - busy flag
  - status
- **F-FLD-05: Where controls appear.** Controls appear in these places:
  - the Add, Browse and Edit Current editors
  - Edit Current from a filtered deck, including fields that render late
  - the Reviewer (F-REV)

## F-TB: Editor toolbar

- **F-TB-01: Visible by default.** play, analyze (Graph), chorusing back/forward, show-file (Folder), share, preset, reduce-size, remove-pauses, denoise, slower, faster, delete-selection, delete-rest, undo, redo, settings.
- **F-TB-02: Hidden by default.** convert, pitch-hum, volume-down, volume-up, and the Record / Play yours panel.
- **F-TB-03: Per-button settings.** Each button has a display mode, `text` or `icon` (`editor_button_modes`), and a visible/hidden setting (`visible_editor_buttons`). An empty list hides every configurable button, including Settings.
- **F-TB-04: Preset button.** It appears only when at least one preset exists.
- **F-TB-05: Panels.**
  - The chorusing panel holds Back and Forward.
  - The record-play-yours panel shows or hides as one unit: record-voice, play-recording, share-recording, show-recording-file.
- **F-TB-06: Play.** A split button. Play/pause plays the selected region if there is one, otherwise the whole clip. Repeat is a checkbox in the split menu.
- **F-TB-07: Graph.** A split button that draws the inline graph. The label becomes "Redraw" once a graph is shown.
- **F-TB-08: Folder.** Reveals the current media file:
  - macOS: `open -R`.
  - Windows: `explorer /select,`.
  - Linux: `xdg-open` on the parent folder, falling back to QDesktopServices.
- **F-TB-09: Share.** A split button that uploads to Catbox (permanent) or Litterbox (`time=72h`) and copies the URL to the clipboard. The note is unchanged.
  - Timeout 60 s, User-Agent `<addon>/1`.
  - Status: "Copied Catbox link…".
- **F-TB-10: Preset.** A split button whose menu lists the saved presets; the primary segment runs the selected one. Status texts: "Running {preset}…" and "Preset made no changes."
- **F-TB-11: Convert.** A split button with a format picker. Converting to the format the file already has is a no-op with the status "Already in X format."
- **F-TB-12: Compress Audio.** A split button with level gentle / normal / aggressive and advanced caps (bitrate, sample rate, channels). The menu shows the source's current metadata.
- **F-TB-13: Shorten Pauses.** A split button with aggressiveness, detector and advanced parameters.
- **F-TB-14: Denoise.** A split button with algorithm Standard / RNNoise / DPDFNet / Spleeter and the DPDFNet aggressiveness (with plain names: SPEC C28). It dispatches denoise-standard, rnnoise, dpdfnet or voice-only.
- **F-TB-15: Pitch Hum.** A split button with mode Pitch-to-hum or PitchTier and a "Hum it now" button.
- **F-TB-16: Slower / Faster.** The grouped split "Speed": a shared speed-step menu with "Make slower" and "Make faster".
- **F-TB-17: Volume − / +.** The grouped split "Volume": a shared dB-step menu with "Make quieter" and "Make louder".
- **F-TB-18: Delete Region / Delete the rest.** Plain buttons, also shown in the selection toolbar. Both need a graph selection. v2 has a third, Copy Region: the selection as a further file (SPEC C14), with an arrow beside it for another field (SPEC C18).
- **v2's own buttons.** Same Loudness (SPEC C17) and Copy to field (SPEC C18).
- **F-TB-19: Undo / Redo.** History split buttons. The primary segment moves one step. The menu lists up to `editor_history_size` (max 100) operation summaries, and clicking one jumps several steps. The jump is validated in Python.
- **F-TB-20: Settings.** Opens the Settings dialog. The editor controls refresh after Save (v2: in everything that is open, see C41).
- **F-TB-21: Record / Stop.** A split button with the countdown seconds. It needs a drawn graph.
- **F-TB-22: Play yours / Pause yours.** Plays the learner's take. Disabled until a take exists.
- **F-TB-23: Share yours.** Uploads the learner's take to the field's share target.
- **F-TB-24: Show yours.** Reveals the learner's WAV in the file manager.

## F-SPL: Split-button rules

These rules are in `original-1.9:EDITOR_MODIFICATION_BUTTON_BEHAVIOR_RULES.md`. Port that document's per-command rules as tests.

- **F-SPL-01: Two segments.** The primary segment runs with the field's current value. The secondary segment opens a popover.
- **F-SPL-02: One popover at a time.** A popover closes on an outside click, Escape, opening another popover, or dispatching a command.
- **F-SPL-03: Clamping.** The frontend clamps values, and Python validates them again.
- **F-SPL-04: Promote to default.** Every popover has "Promote these settings to default", which writes the values to config. Status: "Saved quick settings as defaults."
- **F-SPL-05: Help in popovers.** Every popover has a description and, but for Compress Audio, a "See video" link.
- **F-SPL-06: Defaults after a settings change.** Defaults come from the config. When Settings change, only the field-local values the user has not edited follow the new defaults.

## F-GRA: Graph

- **F-GRA-01: What it draws.**
  - a grey intensity area
  - a green pitch line, broken at unvoiced gaps
  - Hz axis labels and a time axis
  - a cursor line with a flag showing time and pitch at the cursor
  - a playback progress line
  - a spinner while analyzing
  - an analyzer warning
- **F-GRA-02: Learner overlay.** The learner's pitch is drawn over the graph, aligned at `startCursorMs`. In v2 its voice starts where the clip's does, and it can be dragged sideways or moved with Alt and an arrow key (SPEC C23). Earlier attempts stay, drawn faintly (SPEC C24).
- **F-GRA-03: Graph area controls.** An inline Play button, and a live settings bar with voice range and a "Connect holes" slider.
- **F-GRA-04: Zoom.**
  - Buttons: fit, zoom in, zoom out, zoom to selection.
  - The mouse wheel zooms; shift-wheel and the horizontal wheel pan.
  - Keys: `+`/`=` zoom in, `-`/`_` zoom out, `0` fits, ArrowLeft/Right pan by 20%.
  - Limits: minimum view 250 ms, zoom factor 1.25, selection padding 10%, maximum zoomed-out density 25 ms per pixel.
- **F-GRA-05: Cursor.** A click or drag sets or scrubs the cursor. Playing audio pauses during the drag and resumes after it.
- **F-GRA-06: Selection.**
  - Shift-drag creates a selection: minimum 50 ms, 4 px drag threshold.
  - Dragging an edge resizes it.
  - Clicking outside it extends it to that point.
  - Escape cancels the gesture.
  - Backspace with the graph focused deletes the region.
- **F-GRA-07: Selection marker shift buttons** (`selection_marker_shift_buttons_enabled`). They move the selection start or end to the previous or next marker. They are disabled, with a tooltip, when there is no earlier or later marker, when the move would cross the other edge, or when the selection would become too short.
- **F-GRA-08: Redraw on resize.** The graph redraws when its width changes.
- **F-GRA-09: Graph by default.** With `show_graph_by_default`, graphs for every audio field are drawn automatically, one after another.
- **F-GRA-10: Analysis cache.** An LRU of 32 analyses, keyed by path, size, mtime and graph settings.
- **F-GRA-11: Analysis settings.**
  - Voice range floor/ceiling: bass 50–300, low 60–400, general 75–500, high 100–700, child 150–1000 Hz.
  - Recording condition sets the silence threshold, voicing threshold, minimum RMS and minimum correlation. `auto` uses the `normal` profile.
  - Voice lock sets the octave and voiced-unvoiced costs.
  - Smoothness sets the time step and median window: raw 5 ms/1, balanced 10/1, smooth 10/3, very_smooth 20/5.
  - Gaps up to `graph_connect_short_dropouts_ms` are bridged.
  - Analysis uses Praat `To Pitch (ac)` and `To Intensity` (`prosody_settings.py`, `prosody_praat.py`).
- **F-GRA-12: Language contours.** The graph shows real tone and pitch-accent contours. These cases from `e2e/test_editor_language_contours.py` are part of the acceptance suite:
  - Japanese nakadaka (drop inside the word)
  - Japanese odaka (drop on the particle)
  - Mandarin tone 3 (dip)
  - Vietnamese hỏi (dip)
  - Vietnamese ngã (broken rise)
  - rising and falling tones in general

## F-PLY: Playback

- **F-PLY-01: HTML audio.** All playback, including the learner's take, uses an HTML `<audio>` element in the webview, with the media URL served by Anki.
- **F-PLY-02: Repeat.**
  - Loops the selection, or the whole clip when nothing is selected.
  - "Pause between repeats": 0–10 s, with a "Repeating in Ns" countdown.
- **F-PLY-03: Play after an edit.** After a successful edit, the new file plays from the start of the effective region, keeping the repeat state from the moment the edit was dispatched. A stale edit, or one older than the latest, never plays.
- **F-PLY-04: Cursor and resume.** Playback starts at the cursor. Pause and resume work through the region-loop and resume scenarios of the e2e suite.
- **F-PLY-05: Unsupported codec.** When the webview can't play the format, AQE-PLAYBACK-002 appears with an inline "Convert to MP3" action. The action works even if Convert is hidden, and it uses an MP3 override bound to the source.
- **F-PLY-06: Native playback guard.** Playback goes only through the approved playback path (`e2e/test_native_playback_guard.py`).

## F-CHO: Chorusing and practice

- **F-CHO-01: Markers.** Markers are placed every `chorusing_marker_interval_ms` (50–10000) across the base selection. A marker row under the graph adds or removes a marker on click.
- **F-CHO-02: Practice region.** The active region runs from the active marker to the end of the base selection, starting at the last marker.
- **F-CHO-03: Back / Forward.** They move the start to the previous or next marker.
  - In the original, the internal command `chorusing-next` means Back and `chorusing-previous` means Forward. The visible labels and icons are correct.
- **F-CHO-04: Auto-advance.** A Play-menu checkbox plus "Advance after N repeats" (1–20). The number is off while the checkbox is (owner, 2026-12-23). After N passes, the start moves to the previous marker (backward chaining), with the Play menu's pause between repeats between passes. (`chorusing_pause_seconds` is read but never used.) With no marker left, playback stops.
- **F-CHO-05: Practice programs.** once, repeat, record-once, chorusing.

## F-REC: Learner recording

- **F-REC-01: Recording sequence.**
  - Recording needs a drawn graph.
  - It stops target playback, clears the old overlay, shows the countdown overlay, then records.
  - States: "Recording starts in Ns", "Recording…", "Stopping recording…", "Recording ready", "Recording failed".
- **F-REC-02: Backends.**
  - macOS arm64: `aqt._macos_helper.start_wav_record`.
  - Everywhere else: Qt `QAudioSource` from the default input into WAV. The first 0.3 s is skipped, 500 ms of padding is added at stop, and float input is converted to int16.
- **F-REC-03: Saving the take.** The take is saved to Anki media as `<stem>__aqe_voice_<stamp>_<gen>.wav`, analyzed with the field's graph settings and drawn as the overlay. The note is never changed.

## F-OPS: Audio operations

These apply to every operation (`audio_operations.py`, `audio_rendering.py`, `audio_output_policy.py`, `audio_state.py`).

- **F-OPS-01: Output name.** `<ascii-safe-stem>__aqe_<YYYYmmdd_HHMMSS_ffffff>_<8hex><ext>`, at most 120 characters. The file is rendered into a temp dir, then added through Anki's media API.
- **F-OPS-02: Never destructive.** The original file is never touched. Older generated files are kept. A failure leaves the field unchanged, writes no history and doesn't autoplay.
- **F-OPS-03: Output format "source".** Keeps the source extension if it is one of mp3, m4a, aac, wav, flac, ogg, oga, opus, webm; otherwise writes mp3.
- **F-OPS-04: Codecs.**
  - mp3: libmp3lame at the source bitrate, or `-q:a 4`.
  - m4a/aac: native `aac` at 192k; aac files use the ADTS container.
  - wav: pcm_s16le, or pcm_s24le for high bit depth.
  - flac: `-compression_level 5`.
  - ogg: libopus if the source is opus, otherwise libvorbis, at 128k.
  - opus/webm: libopus (also oga; v2 keeps libvorbis for a Vorbis source in oga/webm, SPEC C7).
  - The source sample rate and channel count are kept.
- **F-OPS-05: Accumulating edits.** Speed, volume and pause removal accumulate in an edit state:
  - Speed is multiplied or divided and clamped to `min_speed`…`max_speed`.
  - Volume is clamped to `min_volume_db`…`max_volume_db`.
  - Pause removal is a flag.

  The file is always re-rendered from the session's base file.
- **F-OPS-06: Special transforms.** convert, compress, denoise, pitch hum, region delete and presets render from the current file and make the result the new base.
- **F-OPS-07: Filter chain.** `atrim,asetpts`, then `volume=XdB`, then `atempo` steps, each within 0.5–2.0. Pause removal uses a filter_complex script: split, atrim per segment, concat, then volume and atempo.
- **F-OPS-08: Slower / Faster.** `speed_step` 1.5 (range 1.01–5), `min_speed` 0.2, `max_speed` 5.
- **F-OPS-09: Volume.** `volume_step_db` 15 (range 1–40), limits −40 to +40 dB.
- **F-OPS-10: Shorten Pauses.** Silences are cut, not sped up.
  - silencedetect presets (threshold dB / min silence s / min speech s / preprocess):
    - gentle: −42 / 0.45 / 0.12 / on
    - normal: −45 / 0.30 / 0.10 / on
    - aggressive: −52 / 0.14 / 0.04 / on
  - Silero presets (probability / min silence / min speech / preprocess):
    - gentle: 0.55 / 0.70 / 0.12 / off
    - normal: 0.50 / 0.45 / 0.10 / off
    - aggressive: 0.85 / 0.15 / 0.04 / off
  - Advanced parameters can be overridden for one operation.
  - Optional DPDFNet preprocessing runs on the detector's input only.
  - Silero runs on 16 kHz mono.
  - Speech islands shorter than min speech are merged; silences shorter than min silence are dropped.
  - Files: `audio_pause_*.py`, `audio_pipeline.py`.
- **F-OPS-11: Pause debug artifacts.** Kept under `<addon>/aqe_artifacts/<run_id>/`:
  - `manifest.json`
  - the working WAVs
  - stderr logs
  - interval JSON

  See change C3.
- **F-OPS-12: Standard denoise.** 48 kHz mono s16 WAV → DeepFilterNet (`-D`, plus the post-filter when `deep_filter_post_filter` is on) → re-encode.
- **F-OPS-13: RNNoise.** 48 kHz mono s16 raw → RNNoise → encode.
- **F-OPS-14: DPDFNet.** Attenuation limit 6, 12 or 18 dB (gentle / normal / aggressive; default 12) → encode.
- **F-OPS-15: Spleeter ("voice only").** 44.1 kHz stereo → 2-stem Spleeter (fp16 models, 1 thread) → encode the vocals stem. The original's click at both ends of the result, and the up to 23 ms missing at its end, are not taken over.
- **F-OPS-16: Denoise failures.** A failure records a support incident and adds a "support report" hint to the status.
- **F-OPS-17: Convert.** Targets mp3, m4a, wav, flac or source. Converting to the format the file already has is a no-op; in batch it is a SKIP.
- **F-OPS-18: Compress Audio.**
  - Always writes MP3.
  - Profiles (max kbps / min kbps / multiplier / sample-rate cap / channels):
    - gentle: 96 / 48 / 0.80 / 44100 / 2
    - normal: 64 / 40 / 0.65 / 32000 / 1
    - aggressive: 40 / 24 / 0.50 / 22050 / 1
  - It never upsamples and never raises the bitrate above the source's.
  - User caps: 16–320 kbps; sample rate one of 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000; 1–2 channels.
  - File: `audio_size_reduction.py`.
- **F-OPS-19: Pitch Hum, direct mode.**
  - Praat pitch and intensity, then octave-spike removal, median smoothing, and dropping voiced islands under 30 ms.
  - A harmonic hum at 22050 Hz: harmonics 1/2/3 at 0.72/0.2/0.08, 15 ms ramps, 70 ms nasal onsets.
  - Encoded to the source's format.
- **F-OPS-20: Pitch Hum, `pitch_tier` mode.** Praat Manipulation/PitchTier resynthesis (`audio_pitch_hum*.py`).
- **F-OPS-21: Delete Region / Delete the rest.**
  - Delete cuts [start, end] with atrim + concat. "Delete the rest" keeps only [start, end].
  - Rejected: an empty selection, deleting the whole clip ("Cannot delete the whole audio clip."), and keeping a selection that covers the whole clip.
  - The selection must belong to the current field and source (`editor_region_delete*.py`).
- **F-OPS-22: One operation at a time.** Dispatching stops playback, cancels in-flight analysis and disables all controls. Commands for stale fields or sources are rejected.
- **F-OPS-23: Error codes.** Errors show as coded statuses with a help link:
  - MEDIA-001/002
  - RUNTIME-001–003
  - AUDIO-001
  - FILE-001
  - SHARE-001
  - PLAYBACK-001/002
  - GRAPH-001
  - RECORDING-001
  - UNDO-001
  - BATCH-001
  - SETTINGS-001
  - FRONTEND-001/002/999

  Permission errors on macOS and Windows get chmod/unblock guidance (`error_codes.py`, `permission_guidance.py`).

## F-STA: Status, tooltips and help

- **F-STA-01: Status line per field.** It shows:
  - "Processing…"
  - operation-specific texts
  - operation summaries, e.g. "Increased speed to 1.5."
  - error codes with help links

  With `show_ffmpeg_commands` on, the status also shows the command line.
- **F-STA-02: Tooltips.** Rich tooltips, plus a reason on every disabled button: busy, loading metadata, recording active, no graph, no selection.
- **F-STA-03: Help popover.** Graph and region tips, button descriptions and video links.

## F-HIS: Undo and history

- **F-HIS-01: In-memory undo/redo.** Kept per editor session and field: filename, edit state and summary.
  - A new edit clears redo.
  - Undo and redo trigger the post-edit playback and a graph redraw.
  - The history resets when the source file or its mtime changes.
- **F-HIS-02: Persistent undo.** SQLite at `<addon>/user_files/persistent_undo.sqlite3`, table `persistent_undo_operations`. Columns:
  - collection_id, note_id, field_index
  - old and new field HTML, filenames
  - state JSON
  - sha256 and size of the old and new media
  - summary
  - created, undone and expired timestamps

  It survives closing the editor and restarting Anki. A restore needs matching media fingerprints. The menu shows up to 100 entries. Status "Persistent undo is unavailable…" when sqlite3 is missing.

## F-BAT: Browser batch dialog

- **F-BAT-01: Operations.** graph, convert, reduce_size, denoise, remove_pauses, slower, faster, volume_down, volume_up, preset.
- **F-BAT-02: Field choices.**
  - Source field, grouped by note type.
  - Target field, needed only for graph.
  - For presets: an "Audio target field" (when the preset has transforms) and a "Graph target field" (when it has graph enabled).
- **F-BAT-03: Parameters for one run.** Speed step, volume dB, pause level/detector/advanced, output format, denoise algorithm plus DPDFNet aggressiveness, size-reduction level and caps. They apply to this run only; config is unchanged.
- **F-BAT-04: What gets written.**
  - Transforms replace the first supported reference in the source field.
  - Graph appends `<br><img src="<stem>__aqe_viz_<ts>.svg">` to the target field. The SVG is 620×150 and has dark-mode CSS via `prefers-color-scheme`.
  - Preset audio overwrites the audio target field with the source HTML, reference replaced.
- **F-BAT-05: Conflicts and undo.**
  - A field that changed during the run is skipped as a conflict.
  - The whole run is one merged undo entry, "… batch operation".
- **F-BAT-06: Running UI.**
  - Runs in the background with progress "Processed x/y notes. Current audio… Failures…".
  - Log lines `WROTE` / `SKIP` / `FAIL note <id>: msg`, then a summary.
  - Buttons: Start, Cancel (stops after the current note), Close, Copy Log.
  - Resource links.
- **F-BAT-07: Not in batch.** Region delete, pitch hum and undo.

## F-EXP: Export Audio

- **F-EXP-01: Zip mode.** Entries are named `NNNN__note-<id>__<field>__NNN__<stem>.<ext>`, ZIP_DEFLATED.
- **F-EXP-02: Combined MP3 mode.** Each clip is staged as 44.1 kHz stereo WAV, `anullsrc` silence goes between clips, then everything is concatenated and encoded to MP3.
- **F-EXP-03: Options.**
  - Destination via a save dialog (`*.zip` or `*.mp3`).
  - Field checkboxes per note type; fields with audio are preselected.
  - "Silence between clips": default 1.0 s, max 10.
  - "Normalize volume": `loudnorm=I=-16:TP=-1.5:LRA=11`. In zip mode this converts the entries to mp3.
- **F-EXP-04: Every reference.** Export takes every supported reference in each field, not only the first.
- **F-EXP-05: Progress.** Progress, Cancel and a summary. A file that cannot be read counts as a failure, with a warning in the summary, and the rest is exported (owner, 2026-12-22; the original stopped). The description warns that more than 50 files is "very slow".

## F-REV: Reviewer

- **F-REV-01: Answer side, automatic.** Controls appear on the answer side only. With `enable_reviewer_editor` or the session toggle (F-ENT-04, F-ENT-06), the full control set is added for each audio field whose file is in the answer's AV tags or in the rendered `[sound:]` references.
- **F-REV-02: Template filter.** `{{aqe-audio-panel:Field}}` renders a "Show audio editor" button and a hidden mount point exactly where it is placed.
  - An explicit placement replaces the automatic one for that field.
  - It works even when the setting is off.
- **F-REV-03: Edits in the reviewer.** Edits go through an editor-like adapter: update the note, reload the card, re-render the side. The bridge routes add-on commands, JSON payloads and `focus:N`.
- **F-REV-04: Reset and toggle.** Answering a card resets the session and disposes the controls. The toggle lasts for the session only and doesn't change the setting.

## F-PRE: Presets

- **F-PRE-01: Shape.** A preset is `{id, name, steps[], graph{enabled, parameters}}`.
  - Step operations: convert, denoise, remove_pauses, slower, faster, volume_down, volume_up. reduce_size is not a step.
  - Steps run in order on staged temp files. With graph enabled, the graph is made from the final result.
- **F-PRE-02: Presets in the editor.** The final audio replaces the field. Graph-enabled presets draw the inline graph with the preset's graph parameters.
- **F-PRE-03: Default preset.** "Denoise, shorten pauses, louder": standard denoise, silencedetect normal with preprocessing, +15 dB.

## F-TRG: Triggers

- **F-TRG-01: Rule shape.** `{id, name, enabled, event add|edit, note_type{id,name}, source_field, action_type operation|preset, operation, preset_id, target_field, parameters}`.
  - target_field is required for graph.
  - The parameters are a snapshot of the Settings defaults taken when the operation is chosen.
- **F-TRG-02: Events.**
  - "add" fires on `add_cards_did_add_note`.
  - "edit" fires on `operation_did_execute`, only for a save from a non-Add editor that changed the note. The add-on's own changes are ignored.
- **F-TRG-03: Execution.**
  - Runs in the background; the latest run wins.
  - A state file keyed by a hash of the collection path stops the same file from being processed twice.
  - Results apply only if the source file and target fields are unchanged, through `col.update_note` and `operation_did_execute`.

## F-SET: Settings dialog

- **F-SET-01: Layout.** Tabs General, Presets, Triggers, Diagnostics & About. Footer: Reset Defaults (with confirmation), Cancel, Save. Save validates against the schema and shows a coded error on failure.
- **F-SET-02: General tab.** A card per toolbar button with "Show" and "Icon" toggles; Icon is locked for grouped panels. The per-button fields are listed in [§ Config keys](#config-keys).
  - Animated GIF demos for shorten pauses, chorusing and marker shift.
  - A "Settings button hidden" warning with an illustration when the Settings button is hidden.
  - "Show editor controls while reviewing".
- **F-SET-03: Presets tab.**
  - List, Add, Duplicate, Delete, Name.
  - Steps: add, move up/down, remove, and edit each step's operation and parameters.
  - A "Create graph" checkbox with the graph parameters.
  - Validation: no empty names, no duplicate names, at least one step or a graph.
- **F-SET-04: Triggers tab.** List, Add, Duplicate, Delete, Name, Enabled, Event, Note type (from the collection), Source field, Action, Operation or Preset, Target field.
- **F-SET-05: Diagnostics & About tab.**
  - Settings: debug logging, Show Log File, show ffmpeg commands, ffmpeg path (see C5).
  - Information:
    - add-on ID
    - collection availability
    - add-on folder
    - log file
    - release commit and message
    - runtime status
    - platform
    - runtime root
  - Buttons:
    - Run Health Check
    - Install/Repair Runtime
    - Clear unused audios (opens Anki's `check_media_db`)
    - Reveal Support Report
  - Links: website, community, support and credits (see C6).

### Config keys

The default comes first. Source: `original-1.9:addon/anki_audio_quick_editor/config.json` and `config.schema.json`.

| Key | Default | Range / values |
|---|---|---|
| `_config_version` | 2 | |
| `enabled` | true | unused, see C1 |
| `debug_logging` | true | |
| `show_ffmpeg_commands` | false | |
| `enable_reviewer_editor` | false | |
| `repeat_playback_by_default` | false | the original: true, see C56 |
| `repeat_pause_seconds` | 0 | 0–10 |
| `chorusing_pause_seconds` | 0 | 0–10; no Settings UI |
| `chorusing_auto_advance_by_default` | false | |
| `chorusing_auto_advance_repeats` | 3 | 1–20 |
| `chorusing_marker_interval_ms` | 500 | 50–10000 |
| `share_target` | litterbox | catbox, litterbox |
| `share_agreed` | [] | services the user agreed to; v2's own, see C36 |
| `voice_recording_countdown_seconds` | 0 | 0–10 |
| `compare_after_recording` | false | v2's own, see C34 |
| `recordings_after_note` | ask | ask, trash, keep; v2's own, see C30 |
| `recording_reminder` | true | v2's own, see C40 |
| `recording_reminder_minutes` / `recording_stop_minutes` / `recording_reminder_again_minutes` | 5 / 5 / 10 | 1–120; v2's own, see C40 |
| `show_graph_by_default` | true | the original: false, see C56 |
| `play_on_open` | true | v2's own, see C57 |
| `selection_marker_shift_buttons_enabled` | false | |
| `editor_history_size` | 100 | 1–100 |
| `language` | "" | "" (Anki's), de, en, ja, ru, vi, zh_CN, zh_TW; v2's own, see C15 |
| `interface_size_percent` | 100 | 80–200; v2's own, see C21 |
| `batch_files_at_once` | 0 | 0 (auto), 1, 2, 4, 8; v2's own, see C12 |
| `batch_warn_before_replacing` | true | v2's own, see C53 |
| `keyboard_shortcuts` | {} | command → Qt key combination, "" for none; v2's own, see C20 |
| `playback_speed_percent` | 100 | 7..1600; v2's own, see C19 |
| `visible_editor_buttons` | 17 commands (F-TB-01), Copy Region, Copy to field, Same Loudness and the four of Record / Play yours (C42) | enum of 28 commands |
| `editor_button_modes` | per command | text, icon |
| `graph_voice_range` | general | bass, low, general, high, child |
| `graph_recording_condition` | auto | auto, very_noisy, noisy, normal, clean, studio |
| `graph_smoothness` | very_smooth | raw, balanced, smooth, very_smooth |
| `graph_connect_short_dropouts_ms` | 240 | 0–500 |
| `graph_voice_lock` | balanced | loose, balanced, stable |
| `audio_processing_presets` | [default preset] | |
| `audio_trigger_rules` | [] | |
| `speed_step` / `min_speed` / `max_speed` | 1.5 / 0.2 / 5 | step 1.01–5 |
| `volume_step_db` / `min_volume_db` / `max_volume_db` | 15 / −40 / 40 | step 1–40 |
| `pause_aggressiveness` | normal | gentle, normal, aggressive |
| `pause_detection_algorithm` | silencedetect | silencedetect, silero_vad |
| `pause_silencedetect_threshold_db` | −45 | −100–0 |
| `pause_silencedetect_min_silence_seconds` | 0.3 | 0.01–10 |
| `pause_silencedetect_min_speech_seconds` | 0.1 | 0.01–10 |
| `pause_silencedetect_preprocess_denoise` | true | |
| `pause_silero_threshold` | 0.5 | 0–1 |
| `pause_silero_min_silence_seconds` | 0.45 | |
| `pause_silero_min_speech_seconds` | 0.1 | |
| `pause_silero_preprocess_denoise` | false | |
| `output_format` | source | source, mp3, m4a, wav, flac |
| `size_reduction_mode` | normal | gentle, normal, aggressive |
| `size_reduction_bitrate_kbps` | 64 | 16–320 |
| `size_reduction_sample_rate_hz` | 32000 | enum (F-OPS-18) |
| `size_reduction_channels` | 1 | 1–2 |
| `ffmpeg_path` | platform default | see C5 |
| `deep_filter_post_filter` | true | |
| `dpdfnet_attn_limit_db` | 12 | 6, 12, 18 |
| `denoise_algorithm` | standard | standard, rnnoise, dpdfnet, voice_only |
| `pitch_hum_mode` | direct | direct, pitch_tier |

## F-RUN: Runtime and diagnostics

- **F-RUN-01: Managed runtime.** A checksum-verified download per platform, with an installer dialog that shows progress and has Cancel, plus Repair. v2 replaces this with the engine pack ([SPEC.md §7](SPEC.md#7-distribution-and-engine-install)).
- **F-RUN-02: Logs and crash data.**
  - A rotating log: 1 MB × 3.
  - `*_events.jsonl` breadcrumbs, more of them when debug logging is on.
  - A faulthandler crash log.
  - A session marker that detects a dirty exit.
  - Process exception hooks.
  - Frontend logs and errors forwarded to Python.
  - Release provenance from `release_info.json`.
- **F-RUN-03: Support report.**
  - tool health
  - the latest denoise, RNNoise, Spleeter and pause incidents with the commands they tried
  - the log tail
  - recent events
  - crash forensics
- **F-RUN-04: Health check.** Checks every audio tool and model.
- **F-RUN-05: External links.** Every external link opens through a trusted-URL bridge.
- **F-RUN-06: Debugger.** An optional debugpy attach when `DEBUG_ANKI` is set.

## F-UX: Cross-cutting

- **F-UX-01: Languages.** de, en, ja, ru, vi, zh_CN and zh_TW. The language follows Anki's or the choice in Settings (SPEC C15), and RTL direction is detected (`locales/*.json`).
- **F-UX-02: Dark mode.** Follows Anki's night mode. Batch SVGs use `prefers-color-scheme`.
- **F-UX-03: No system notifications.** Results and errors appear only as inline statuses, dialogs and the clipboard.
- **F-UX-04: Closed editor.** A result that arrives after its editor closed is dropped silently, with no error dialog. This comes from fix 6e15a85 and the e2e test `test_editor_closed_during_work_workflow`, both only on the `linux-support` branch.
