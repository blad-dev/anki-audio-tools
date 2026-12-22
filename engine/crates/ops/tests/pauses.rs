//! Which pauses are cut, and the filter graph that cuts them, equal the original's (F-OPS-10).
//! tests/goldens/pauses.json comes from the original's own code: make_pause_goldens.py.

use serde_json::Value;
use snappy_ops::pauses::{cut_pauses, pause_filter_graph, silences_between_speech, silences_found, Interval};
use snappy_ops::Edit;

fn cases() -> Vec<Value> {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/goldens/pauses.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn intervals(value: &Value) -> Vec<Interval> {
    let pairs = value.as_array().unwrap().iter();
    pairs
        .map(|pair| Interval {
            start_ms: pair[0].as_u64().unwrap(),
            end_ms: pair[1].as_u64().unwrap(),
        })
        .collect()
}

/// The original named FFmpeg's input and output pads in a script file; the engine's graph has one of each, unnamed.
fn unnamed(script: &str) -> String {
    let graph = script.trim_end().replace(";\n", ";");
    graph.replacen("[0:a]", "", 1).trim_end_matches("[out]").to_owned()
}

#[test]
fn the_same_pauses_are_cut_in_the_same_way() {
    let cases = cases();
    assert_eq!(cases.len(), 400);
    for case in cases {
        let duration_ms = case["duration_ms"].as_u64().unwrap();
        let found: Vec<(f64, Option<f64>)> = case["found"]
            .as_array()
            .unwrap()
            .iter()
            .map(|pair| (pair[0].as_f64().unwrap(), pair[1].as_f64()))
            .collect();
        let silences = if case["kind"] == "silence" {
            silences_found(&found, duration_ms)
        } else {
            let speech: Vec<(f64, f64)> = found.iter().map(|(start, end)| (*start, end.unwrap())).collect();
            silences_between_speech(&speech, duration_ms)
        };
        assert_eq!(silences, intervals(&case["silences"]), "{case}");

        let (min_silence, min_speech) = (
            case["min_silence_ms"].as_u64().unwrap(),
            case["min_speech_ms"].as_u64().unwrap(),
        );
        let plan = cut_pauses(&silences, duration_ms, min_silence, min_speech);
        assert_eq!(plan.cut, intervals(&case["cut"]), "{case}");
        assert_eq!(plan.keep, intervals(&case["keep"]), "{case}");

        let edit = Edit {
            speed: case["speed"].as_f64().unwrap(),
            volume_db: case["volume_db"].as_f64().unwrap(),
        };
        assert_eq!(
            pause_filter_graph(&plan.keep, &edit),
            unnamed(case["script"].as_str().unwrap()),
            "{case}"
        );
    }
}
