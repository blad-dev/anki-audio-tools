# Acceptance suite

v2 matches the original when every scenario below passes against v2 in real Anki. On top of these come the extra suites in [SPEC.md §8](SPEC.md#8-testing).

The scenarios are the original's 200 e2e tests: 198 on `main` plus 2 that exist only on the `linux-support` branch. Read the source of each with `git show main:e2e/test_<file>.py`.

Scenarios marked **(v2)** have no original: they check a change from [SPEC.md §3](SPEC.md#3-agreed-changes-to-functionality), and each line says what the test checks.

**How to port a scenario:**
- Keep the behavior it checks: user steps, visible results, files and note contents.
- Replace private hooks of the original with v2's test API. For example, `window.__aqeGraphStateForTest` becomes `window.__snappyTest.graph(ord)`.
- Keep the timing tolerances, such as ±75 ms for cursor and seek, unless the spec makes them stricter.
- Tick the box only when the ported test passes on Linux. Name the ported test after the original, so this file can be checked by a script (`scripts/dev.py acceptance-status`).

Each line gives the milestone and the feature IDs from [FEATURES.md](FEATURES.md).

`editor_note_switch_workflow` checks a choice of the linux-support branch: during rapid switching it waits 120 ms before building controls. v2 builds controls at once, because that costs ≤ 1 ms (P1). Port `test_skipped_notes_get_no_controls` as "after rapid switching, exactly one set of controls exists, and it belongs to the current note; no stale engine work is applied".

## M0

- **`editor_note_switch_workflow`** (only on `linux-support`): F-FLD-04, P1
  - [x] `test_next_note_reuses_the_loaded_editor_program`
  - [x] `test_skipped_notes_get_no_controls`
- **`harness_click_helper`**: test harness
  - [x] `test_click_helper_rejects_non_user_clickable_targets`
  - [x] `test_click_helper_scrolls_offscreen_target_then_checks_real_hit_target`
- **`harness_isolation_sentinels`**: test harness
  - [x] `test_isolation_sentinel_mutates_process_global_state`
  - [x] `test_isolation_sentinel_observes_canonical_baseline`

## M1

- **`edit_current_filtered_deck_workflow`**: F-FLD-05
  - [x] `test_edit_current_from_filtered_deck_shows_audio_controls`
  - [x] `test_edit_current_from_filtered_deck_recovers_when_fields_render_late`
- **`editor_async_race_workflow`**: F-OPS-22
  - [x] `test_stale_standard_render_does_not_mutate_new_note_or_write_media`
  - [ ] `test_stale_region_delete_does_not_mutate_new_field_or_write_media`
- **`editor_audible_playback_interactions_workflow`**: F-PLY-01, F-PLY-04
  - [ ] `test_audible_replacing_selection_during_repeat_cancels_the_old_region`
  - [ ] `test_audible_transform_during_repeat_stops_old_audio_and_autoplays_new_source`
- **`editor_audible_playback_workflow`**: F-PLY-01
  - [x] `test_audible_wav_playback_emits_the_requested_source_prefix`
  - [ ] `test_audible_selected_playback_emits_only_the_selected_region`
  - [ ] `test_audible_selected_repeat_has_bounded_passes_gap_and_terminal_silence`
  - [ ] `test_audible_unsupported_m4a_recovery_converts_plays_and_preserves_history`
  - [ ] `test_audible_pause_reposition_resume_emits_silence_then_new_cursor`
- **`editor_closed_during_work_workflow`** (only on `linux-support`): F-UX-04
  - [ ] `test_default_graph_result_is_ignored_after_the_editor_closed`
- **`editor_convert_workflow`**: F-TB-11, F-OPS-17
  - [x] `test_editor_convert_split_button_creates_selected_format_without_changing_settings`
  - [x] `test_editor_convert_same_extension_notifies_and_leaves_field_unchanged`
- **`editor_multi_file_workflow`** (v2): C8, F-FLD-02, F-HIS
  - [x] `test_one_file_field_has_no_file_picker`: a field with one supported file looks as before; an unsupported reference does not count, so `a.mp3 [sound:c.txt]` has no picker either.
  - [x] `test_two_file_field_has_one_toolbar_whose_picker_starts_on_the_first_file`: `[sound:a.mp3] text [sound:b.ogg]` gets exactly one toolbar; the chip reads `1/2 a.mp3 ▾`; a long name is cut in the middle with `…` and the chip's tooltip has the full name.
  - [x] `test_picker_menu_switches_the_file_that_toolbar_graph_and_play_act_on`: the menu lists `1 a.mp3` and `2 b.ogg` with the current one checked; picking 2 changes the chip to `2/2 b.ogg ▾`, and Play and Folder act on b.
  - [x] `test_edit_replaces_only_the_picked_file_reference`: Faster on file 2 changes only b's tag; the rest of the field HTML stays byte for byte, a.mp3 on disk is untouched, the chip shows the new name, and post-edit playback plays the new b.
  - [x] `test_each_file_keeps_its_own_edit_state_and_undo_redo`: Faster twice on b, then Faster on a: a renders at one step from its own original; a's Undo menu lists only a's edit and b's lists only b's two; undoing on a leaves b's file and redo alone.
  - [x] `test_switching_file_stops_playback`: playing a, then picking b stops playback; Play then plays b from its start.
  - [x] `test_picker_is_locked_while_any_edit_runs`: during a render the chip and its menu are disabled like the other modification controls, and enabled again when it ends.
  - [x] `test_hand_edit_keeps_histories_by_filename`: removing b's tag by hand removes the picker and keeps a's history; adding a third file shows `1/3` and keeps the histories of files still in the field; if the picked file is gone, the picker falls back to file 1.
  - [x] `test_next_note_starts_on_the_first_file_again`: picking 2, switching to another note and back shows `1/2` again.
  - [x] `test_persistent_undo_follows_each_file_chain_after_reopen`: edit a, then b, then a again; reopen the editor: file 1's Undo menu lists a's two edits, file 2's lists b's one; undo on 2 restores b's original while a keeps both edits.
  - [x] `test_persistent_undo_rows_keep_the_original_schema`: the rows of these edits use the original's columns only, one `old_filename` → `new_filename` row per edit with the note and field index.
- **`editor_persistent_history_workflow`**: F-HIS-02
  - [x] `test_processing_persistent_history_survives_editor_reopen`
- **`editor_persistent_undo_workflow`**: F-HIS-02
  - [x] `test_persistent_undo_restores_last_edit_after_reopening_editor`
  - [x] `test_persistent_undo_is_unavailable_after_original_media_is_removed`
- **`editor_playback_resume_behavior`**: F-PLY-04
  - [x] `test_playback_completion_clears_status_and_returns_cursor_to_anchor`
  - [x] `test_playback_starts_from_graph_positioned_cursor`
  - [x] `test_drag_while_playing_restarts_playback_from_released_cursor`
- **`editor_playback_workflow`**: F-PLY-01..02
  - [x] `test_cursor_drag_updates_session_and_play_uses_html_audio`
  - [x] `test_drag_to_70_percent_play_starts_html_audio_at_cursor`
  - [x] `test_play_from_zero_uses_original_file_without_segment`
  - [x] `test_play_without_graph_shown_uses_html_pause_button_until_playback_ends`
  - [x] `test_play_after_field_changes_to_missing_media_shows_error`
  - [x] `test_drag_to_70_percent_plays_html_audio_70_to_100_without_backend_seek`
  - [x] `test_pause_drag_then_play_restarts_from_dragged_cursor`
- **`editor_post_edit_playback_workflow`**: F-PLY-03
  - [x] `test_standard_edit_plays_new_generated_audio`
  - [x] `test_standard_edit_waits_for_generated_audio_metadata_before_html_playback`
  - [x] `test_post_edit_playback_waits_for_frontend_ready_event`
  - [ ] `test_post_edit_playback_ready_uses_the_rendered_graph_when_one_is_already_visible`
- **`editor_processing_busy_workflow`**: F-OPS-22, F-STA-02
  - [x] `test_fast_clicks_are_ignored_while_processing`
  - [x] `test_three_audio_fields_fast_cross_clicks_lock_globally_and_do_not_corrupt_fields`
  - [ ] `test_processing_command_locks_playback_recording_history_graph_and_modification_controls`
  - [x] `test_still_processing_status_is_replaced_after_mid_render_undo_request`
- **`editor_processing_split_buttons_parameter_workflow`**: F-SPL
  - [x] `test_grouped_volume_and_speed_split_buttons_apply_local_values_without_changing_settings`
  - [ ] `test_pause_split_button_applies_local_aggressiveness_without_changing_settings`
- **`editor_processing_split_buttons_workflow`**: F-SPL
  - [x] `test_volume_split_button_uses_settings_default_and_local_value`
  - [x] `test_split_tooltip_save_icon_promotes_local_volume_value_to_settings`
- **`editor_processing_workflow`**: F-OPS-05..09, F-STA-01
  - [ ] `test_processing_toolbar_exposes_the_shipped_operation_contract`
  - [ ] `test_processing_button_changes_decoded_audio_semantics`
  - [x] `test_ffmpeg_command_status_respects_settings_flag`
- **`editor_real_media_post_edit_repeat_workflow`**: F-PLY-03
  - [ ] `test_real_repeat_post_edit_operation_keeps_generated_audio_local`
  - [x] `test_real_repeat_speed_sequence_keeps_each_generated_audio_playing`
  - [x] `test_real_repeat_speed_sequence_without_intermediate_playback_waits`
  - [x] `test_real_hidden_repeat_speed_sequence_uses_generated_html_audio`
  - [x] `test_real_hidden_repeat_rapid_speed_sequence_uses_last_generated_html_audio`
- **`editor_real_media_repeat_workflow`**: F-PLY-02
  - [x] `test_real_mp3_playback_advances_graph_cursor_without_test_driver`
  - [x] `test_real_media_repeat_keeps_audio_playing_after_repeated_full_file_loops`
  - [x] `test_real_m4a_reports_browser_audio_error_in_local_webview`
- **`editor_real_media_transform_stress_workflow`**: F-OPS-05..07
  - [ ] `test_real_repeat_survives_mixed_generated_transform_stress`
- **`editor_share_workflow`**: F-TB-09
  - [x] `test_share_button_uploads_to_litterbox_then_catbox_without_mutating_note`
  - [x] `test_share_button_uses_saved_default_target`
  - [x] `test_share_target_state_is_isolated_per_field`
- **`editor_size_reduction_workflow`**: F-OPS-18
  - [x] `test_compress_audio_button_renders_compressed_mp3_with_real_ffmpeg`
- **`editor_undo_redo_workflow`**: F-HIS-01, F-TB-19
  - [x] `test_undo_restores_previous_generated_reference`
  - [x] `test_processing_undo_redo_and_new_edit_clears_redo`
  - [x] `test_processing_history_split_buttons_jump_multiple_steps`
- **`native_playback_guard`**: F-PLY-06
  - [x] `test_approved_native_playback_seam_records_every_operation`

## M2

Some M1 scenarios opened the graph only as setup; their ports leave that step out. M2 adds it back to: `test_audible_wav_playback_emits_the_requested_source_prefix`, `test_play_from_zero_uses_original_file_without_segment`, `test_standard_edit_waits_for_generated_audio_metadata_before_html_playback`, `test_real_repeat_speed_sequence_keeps_each_generated_audio_playing`, `test_real_repeat_speed_sequence_without_intermediate_playback_waits`, `test_real_m4a_reports_browser_audio_error_in_local_webview`, `test_undo_restores_previous_generated_reference`, `test_processing_undo_redo_and_new_edit_clears_redo`. The audible scenarios of M2 also need the addressable-timecode mp3/ogg/m4a fixtures (main: e2e/fixtures/audio) and a reference decode the test FFmpeg can do (tests/audible/support/audio-files.ts asks for f32le).

- **`editor_multi_file_workflow`** (v2): C8, F-GRA
  - [x] `test_switching_file_keeps_each_file_graph_cursor_and_selection`: the graph shows the picked file; a cursor and selection set on a are back when a is picked again after b.
- **`editor_cursor_selection_playback_workflow`**: F-GRA-05, F-GRA-06, F-PLY-04
  - [ ] `test_full_cover_repeat_playback_starts_from_moved_cursor`
  - [ ] `test_paused_selected_one_shot_reposition_restarts_and_completion_resets`
  - [ ] `test_paused_full_playback_uses_new_selection_start_after_shift_drag`
  - [ ] `test_clearing_selection_while_paused_replays_full_audio_from_cursor`
  - [ ] `test_zoomed_selected_playback_pans_to_offscreen_selection_start`
  - [ ] `test_zoomed_selected_repeat_stops_before_transformation_and_redraws_cleanly`
- **`editor_graph_area_controls_workflow`**: F-GRA-03
  - [x] `test_graph_area_settings_redraw_active_graph`
  - [x] `test_graph_area_action_rail_stays_play_only_with_recording_configured`
- **`editor_graph_parameters_workflow`**: F-GRA-11
  - [x] `test_graph_smoothness_changes_real_praat_rendered_pitch_density`
  - [x] `test_graph_smoothness_changes_real_ffmpeg_pcm_rendered_pitch_density`
- **`editor_graph_visualizer_edges_workflow`**: F-GRA-01
  - [x] `test_redraw_button_resets_cursor_and_reanalyzes_current_clip`
  - [x] `test_cursor_normalization_matches_pointer_position_at_multiple_widths`
  - [x] `test_visualizer_splits_internal_silence_into_separate_pitch_paths`
  - [x] `test_silence_visualizer_renders_pitch_gaps_without_crashing`
  - [x] `test_visualizer_failure_is_non_mutating_and_edit_buttons_still_work`
- **`editor_graph_visualizer_workflow`**: F-GRA-01, F-GRA-08
  - [x] `test_visualizer_renders_pitch_intensity_paths_and_cursor`
  - [x] `test_editor_controls_and_graph_are_dark_mode_aware`
  - [x] `test_visualizer_uses_second_axis_for_long_clip`
  - [x] `test_graph_redraw_resets_after_audio_edit_when_active`
  - [x] `test_graph_hides_when_browser_editor_switches_to_another_note`
- **`editor_graph_workflow`**: F-TB-07, F-GRA-10
  - [ ] `test_show_graph_by_default_auto_analyzes_all_audio_fields`
  - [ ] `test_manual_graph_after_clearing_default_graph_field_shows_error_without_analyzing`
  - [ ] `test_show_graph_default_setting_change_applies_to_later_editor_loads`
  - [ ] `test_editor_settings_save_refreshes_current_editor_repeat_default`
- **`editor_graph_zoom_advanced_workflow`**: F-GRA-04
  - [x] `test_editor_graph_zoom_to_selection_fits_active_region`
  - [x] `test_editor_graph_zoom_scroll_hides_and_restores_stopped_cursor`
  - [x] `test_editor_graph_zoom_selection_handles_follow_true_visible_edges`
  - [ ] `test_editor_graph_zoom_playback_follow_and_completion_restore_cursor`
- **`editor_graph_zoom_basic_workflow`**: F-GRA-04
  - [x] `test_editor_graph_short_clip_initial_viewport_fits_whole_clip`
  - [x] `test_editor_graph_long_clip_initial_viewport_fits_whole_clip`
  - [x] `test_editor_graph_zoom_in_narrows_viewport_around_cursor`
  - [x] `test_editor_graph_zoom_scroll_to_end_snaps_viewport`
  - [x] `test_editor_graph_zoom_fit_restores_full_viewport`
- **`editor_language_contours`**: F-GRA-12
  - [ ] `test_visualizer_shows_japanese_nakadaka_internal_pitch_drop`
  - [ ] `test_visualizer_shows_japanese_odaka_drop_on_particle`
  - [ ] `test_visualizer_shows_language_specific_rising_and_falling_tones`
  - [ ] `test_visualizer_shows_mandarin_tone3_dip`
  - [ ] `test_visualizer_shows_vietnamese_hoi_dip`
  - [ ] `test_visualizer_shows_vietnamese_nga_broken_rise`
- **`editor_processing_graph_default_workflow`**: F-GRA-09
  - [ ] `test_multi_field_processing_undo_redo_survives_graph_default_auto_analysis`
- **`editor_region_delete_workflow`**: F-OPS-21
  - [ ] `test_delete_region_button_cuts_middle_region_and_redraws_graph`
  - [ ] `test_delete_rest_button_keeps_selected_middle_region_and_redraws_graph`
- **`editor_region_loop_graph_repeat_workflow`**: F-PLY-02, F-GRA-06
  - [ ] `test_graph_default_repeat_can_be_turned_off_for_selected_region_playback`
  - [ ] `test_aac_full_repeat_stops_with_warning_when_browser_audio_rejects_after_graph`
  - [ ] `test_two_audio_fields_keep_region_state_scoped_and_single_active_playback`
  - [ ] `test_note_switching_stops_looping_playback_and_clears_stale_selection`
  - [ ] `test_repeat_default_config_initializes_editor_controls_and_selected_loop`
- **`editor_region_loop_graph_selection_workflow`**: F-PLY-02, F-GRA-06
  - [x] `test_graph_render_selects_full_region_and_outside_click_expands_boundaries`
  - [ ] `test_graph_default_auto_analysis_supports_region_selection`
- **`editor_region_loop_playback_one_shot_workflow`**: F-PLY-02
  - [ ] `test_selected_one_shot_playback_respects_region_boundaries`
  - [ ] `test_selected_one_shot_playback_warns_without_temporary_segment_when_browser_audio_rejects`
- **`editor_region_loop_playback_repeat_interactions_workflow`**: F-PLY-02
  - [ ] `test_selected_repeat_waits_configured_pause_between_html_loop_passes`
  - [ ] `test_repeat_playback_interactions_replace_clear_and_clamp_region`
  - [ ] `test_processing_during_selected_repeat_stops_playback_and_redraw_clears_selection`
- **`editor_region_loop_playback_repeat_workflow`**: F-PLY-02
  - [ ] `test_selected_repeat_loops_pauses_restarts_and_can_finish_current_pass`
  - [ ] `test_selected_repeat_restarts_from_segment_start_after_repositioned_paused_cursor`
- **`editor_region_loop_resume_workflow`**: F-PLY-04
  - [ ] `test_selected_repeat_play_after_pause_restarts_from_selection_start`
  - [ ] `test_full_region_repeat_resume_loops_from_beginning`
  - [ ] `test_hidden_full_repeat_resume_loops_from_beginning_without_graph`
  - [ ] `test_hidden_default_repeat_ended_replays_browser_audio_with_stale_field_state`
  - [ ] `test_selected_non_repeat_resume_completion_resets_to_selection_start`
- **`editor_region_loop_workflow`**: F-PLY-02
  - [x] `test_region_selection_gestures_create_replace_clamp_and_preserve_normal_cursor`
  - [x] `test_timecode_flag_updates_while_dragging_left_selection_handle`
- **`editor_region_resize_workflow`**: F-GRA-06
  - [x] `test_resize_handles_update_stopped_selection_and_preserve_graph_gestures`
  - [ ] `test_resize_while_playing_restarts_progress_from_resized_region_start`
  - [ ] `test_resize_paused_and_repeat_playback_use_updated_boundaries`
  - [ ] `test_delete_region_after_resize_uses_resized_range`
- **`editor_selection_marker_shift_workflow`**: F-GRA-07
  - [ ] `test_selection_marker_shift_buttons_track_marker_changes_and_hide_inner_pair`
  - [ ] `test_selection_marker_shift_click_moves_edge_and_keeps_html_playback_running`
- **`editor_selection_toolbar_workflow`**: F-TB-18
  - [ ] `test_selection_toolbar_appears_and_remains_visible`
  - [ ] `test_selection_toolbar_delete_hover_previews_clear_and_switch`
  - [ ] `test_selection_toolbar_play_pause_uses_selected_html_audio`
  - [ ] `test_selection_toolbar_delete_rest_keeps_selected_audio`
  - [ ] `test_selection_toolbar_shows_for_whole_clip_selection`

## M3

- **`dpdfnet_attenuation_integration`**: F-OPS-14
  - [ ] `test_settings_dialog_saves_dpdfnet_aggressiveness`
  - [ ] `test_batch_dialog_emits_saved_dpdfnet_aggressiveness`
- **`editor_deep_filter_failure_workflow`**: F-OPS-16
  - [ ] `test_standard_denoise_menu_matches_direct_deep_filter_output`
  - [ ] `test_standard_denoise_failure_leaves_note_unchanged`
- **`editor_deep_filter_pause_workflow`**: F-OPS-10
  - [ ] `test_shorten_pauses_uses_dpdfnet_analysis_and_retains_artifacts`
  - [ ] `test_shorten_pauses_invalid_source_leaves_note_unchanged`
- **`editor_deep_filter_workflow`**: F-OPS-12
  - [ ] `test_standard_denoise_menu_runs_deep_filter_and_is_undoable`
  - [ ] `test_standard_denoise_menu_click_then_undo_and_redo_restores_reference`
  - [ ] `test_standard_denoise_menu_undo_with_user_meta_settings`
  - [ ] `test_standard_denoise_menu_undo_with_user_meta_settings_on_local_sample`
  - [ ] `test_standard_denoise_menu_undo_with_user_meta_settings_and_multiple_audio_fields`

## M4

- **`editor_chorusing_auto_advance_pause_workflow`**: F-CHO-04
  - [ ] `test_play_split_auto_advance_after_paused_selected_repeat`
  - [ ] `test_play_split_auto_advance_after_split_repeat_pause`
  - [ ] `test_play_split_auto_advance_after_pausing_during_repeat_wait`
- **`editor_chorusing_markers_workflow`**: F-CHO-01
  - [ ] `test_chorusing_marker_row_is_immediately_editable_after_graph_shows`
  - [ ] `test_chorusing_marker_placement_uses_zoomed_viewport`
  - [ ] `test_chorusing_marker_rail_does_not_steal_top_of_graph_cursor_drag`
- **`editor_chorusing_playback_workflow`**: F-CHO-02, F-CHO-03
  - [ ] `test_chorusing_marker_navigation_selects_suffixes_for_normal_play`
  - [ ] `test_chorusing_auto_advance_walks_suffixes_without_manual_navigation`
  - [ ] `test_chorusing_auto_advance_uses_live_html_progress_boundaries`
  - [ ] `test_chorusing_auto_advance_handles_navigation_and_marker_edits`
- **`editor_voice_recording_comparison_workflow`**: F-REC
  - [ ] `test_editor_voice_recording_comparison_workflow`

## M5

- **`browser_audio_export_workflow`**: F-EXP
  - [ ] `test_browser_audio_export_zip_leaves_note_fields_unchanged`
  - [ ] `test_browser_audio_export_combined_mp3_leaves_note_fields_unchanged`
  - [ ] `test_browser_audio_export_normalized_zip_writes_mp3_entries_and_leaves_note_fields_unchanged`
  - [ ] `test_browser_audio_export_normalized_combined_mp3_leaves_note_fields_unchanged`
- **`browser_batch_modal_smoke`**: F-BAT-06
  - [ ] `test_browser_batch_dialog_runs_and_finishes_real_modal_loop`
- **`browser_batch_operations_workflow`**: F-BAT-01..04
  - [ ] `test_browser_batch_convert_writes_decodable_requested_codec`
  - [ ] `test_browser_batch_remove_pauses_shortens_decoded_tone_silence_tone`
  - [ ] `test_browser_batch_standard_denoise_changes_decoded_noisy_pcm`
  - [ ] `test_browser_batch_graph_appends_real_svg_to_selected_target_field`
  - [ ] `test_browser_batch_default_preset_changes_decoded_audio_semantics`
- **`browser_batch_race_workflow`**: F-BAT-05
  - [ ] `test_batch_dialog_running_controls_explain_disabled_tooltip`
- **`browser_batch_workflow`**: F-BAT
  - [ ] `test_browser_batch_simple_transforms_change_decoded_audio_semantics`
  - [ ] `test_browser_batch_reduce_size_renders_smaller_mp3_from_selected_row`
  - [ ] `test_browser_batch_multi_note_partial_failure_keeps_missing_media_unchanged`
  - [ ] `test_browser_batch_multi_field_note_changes_only_selected_source_field`
  - [ ] `test_browser_batch_cancel_stops_before_the_next_selected_note`
- **`processing_presets`**: F-PRE
  - [ ] `test_settings_dialog_constructs_and_saves_processing_preset`
  - [ ] `test_editor_runs_processing_preset_against_current_field`
- **`trigger_action_workflows`**: F-TRG
  - [ ] `test_editor_edit_trigger_converts_once_across_later_text_edits`
  - [ ] `test_add_trigger_runs_graph_only_preset_and_replaces_target`
- **`trigger_automation`**: F-TRG
  - [ ] `test_user_created_add_trigger_converts_audio_on_added_card`

## M6

- **`reviewer_audio_editor_workflow_answer_actions`**: F-REV-01, F-REV-03, F-REV-04
  - [ ] `test_reviewer_audio_editor_answer_workflow`
- **`reviewer_audio_editor_workflow_template_filters`**: F-REV-02, F-ENT-07
  - [ ] `test_reviewer_audio_panel_template_filter_opens_controls`
  - [ ] `test_reviewer_audio_panel_template_filter_opens_front_field_controls`
  - [ ] `test_reviewer_audio_panel_template_filter_ignores_disabled_setting`

## M7

- **`editor_integration`**: F-TB-03, F-TB-20
  - [ ] `test_visible_editor_buttons_can_hide_settings`
  - [ ] `test_editor_settings_save_refreshes_current_editor_button_modes`
  - [ ] `test_editor_settings_close_without_save_reports_closed_status`
- **`settings_dialog_diagnostics`**: F-SET-05, F-RUN
  - [ ] `test_diagnostics_can_reveal_support_report_and_open_log_file`
  - [ ] `test_diagnostics_can_open_check_media`
- **`settings_dialog_shell`**: F-SET-01
  - [ ] `test_tools_menu_action_opens_settings_dialog`
  - [ ] `test_settings_dialog_uses_anki_dark_theme_classes_and_readable_colors`
  - [ ] `test_initial_state_is_embedded`
  - [ ] `test_initial_state_shape`
- **`settings_hidden_warning`**: F-SET-02
  - [ ] `test_hidden_settings_warning_expands_thumbnail_in_qt_webview`
- **`settings_save_flows`**: F-SET, F-SPL-06
  - [ ] `test_show_graph_by_default_checkbox_toggles_and_saves_in_one_session`
  - [ ] `test_pitch_hum_default_mode_select_saves_in_one_session`
  - [ ] `test_share_target_select_saves_in_one_session`
  - [ ] `test_toolbar_button_mode_toggle_saves_in_one_session`
