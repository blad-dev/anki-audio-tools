//! The graph's postprocessing equals the original's, value for value (F-GRA-11).
//! tests/goldens/graph.json comes from the original's own code: make_graph_goldens.py.

use serde_json::Value;
use snappy_ops::graph::{analysis_options, prosody};
use snappy_protocol::GraphSettings;

fn goldens() -> Value {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/goldens/graph.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn floats(value: &Value) -> Vec<f64> {
    value.as_array().unwrap().iter().map(|v| v.as_f64().unwrap()).collect()
}

#[test]
fn every_setting_resolves_to_the_original_praat_options() {
    let goldens = goldens();
    let sets = goldens["options"].as_array().unwrap();
    assert_eq!(sets.len(), 5 * 6 * 4 * 3);
    for set in sets {
        let settings: GraphSettings = serde_json::from_value(set["settings"].clone()).unwrap();
        let options = analysis_options(&settings);
        let want = &set["options"];
        let got = serde_json::json!({
            "time_step_s": options.time_step_s,
            "pitch_floor_hz": options.pitch_floor_hz,
            "pitch_ceiling_hz": options.pitch_ceiling_hz,
            "max_number_of_candidates": options.max_number_of_candidates,
            "silence_threshold": options.silence_threshold,
            "voicing_threshold": options.voicing_threshold,
            "octave_cost": options.octave_cost,
            "octave_jump_cost": options.octave_jump_cost,
            "voiced_unvoiced_cost": options.voiced_unvoiced_cost,
            "smooth_window": options.smooth_window,
        });
        assert_eq!(&got, want, "{}", set["settings"]);
    }
}

#[test]
fn postprocessing_matches_the_original_exactly() {
    let goldens = goldens();
    for case in goldens["cases"].as_array().unwrap() {
        let name = case["name"].as_str().unwrap();
        let settings: GraphSettings = serde_json::from_value(case["settings"].clone()).unwrap();
        let got = prosody(
            &floats(&case["pitch_times"]),
            &floats(&case["pitch_values"]),
            &floats(&case["intensity_times"]),
            &floats(&case["intensity_values"]),
            &settings,
        );
        let want = &case["expected"];
        assert_eq!(got.pitch_min_hz, want["pitch_min_hz"].as_f64(), "{name}: pitch_min_hz");
        assert_eq!(got.pitch_max_hz, want["pitch_max_hz"].as_f64(), "{name}: pitch_max_hz");
        let times: Vec<i64> = want["times_ms"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_i64().unwrap())
            .collect();
        assert_eq!(got.times_ms, times, "{name}: times_ms");
        let pitch: Vec<Option<f64>> = want["pitch_hz"].as_array().unwrap().iter().map(Value::as_f64).collect();
        assert_eq!(got.pitch_hz, pitch, "{name}: pitch_hz");
        assert_eq!(got.intensity, floats(&want["intensity"]), "{name}: intensity");
    }
}

#[test]
fn rounding_is_pythons_round_half_even_on_the_exact_value() {
    use snappy_ops::graph::py_round;
    for (x, digits, want) in [
        (0.125, 2, 0.12),
        (0.375, 2, 0.38),
        (2.675, 2, 2.67),
        (1.005, 2, 1.0),
        (0.0005, 3, 0.001),
        (0.0025, 3, 0.003),
        (123.125, 2, 123.12),
        (0.5, 0, 0.0),
        (1.5, 0, 2.0),
    ] {
        assert_eq!(py_round(x, digits), want, "round({x}, {digits})");
    }
}

fn settings(connect_short_dropouts_ms: u32) -> GraphSettings {
    let settings = serde_json::json!({
        "voice_range": "general", "recording_condition": "auto", "smoothness": "raw", "voice_lock": "balanced",
        "connect_short_dropouts_ms": connect_short_dropouts_ms,
    });
    serde_json::from_value(settings).unwrap()
}

#[test]
fn a_dropout_is_bridged_up_to_the_very_limit() {
    let settings = settings(240);
    let bridged =
        |end_s: f64| prosody(&[0.0, 0.1, end_s], &[100.0, 0.0, 124.0], &[], &[], &settings).pitch_hz[1].is_some();
    assert!(bridged(0.24) && !bridged(0.241));
}

#[test]
fn intensity_that_is_missing_or_no_number_is_zero() {
    let settings = settings(0);
    let of = |times: &[f64], values: &[f64]| prosody(&[0.0, 0.1, 0.2], &[100.0; 3], times, values, &settings).intensity;
    assert_eq!(of(&[], &[50.0]), [0.0; 3]);
    assert_eq!(of(&[0.0, 0.1, 0.2], &[50.0, f64::NAN, 60.0]), [0.0, 0.0, 1.0]);
}
