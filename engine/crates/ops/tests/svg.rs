//! The graph image equals the original's, byte for byte (F-BAT-04).
//! tests/goldens/svg.json comes from the original's own code: make_svg_goldens.py.

use serde_json::Value;
use snappy_ops::graph::Prosody;
use snappy_ops::svg::graph_svg;

#[test]
fn the_image_matches_the_original_exactly() {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/goldens/svg.json");
    let cases: Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    assert_eq!(cases.as_array().unwrap().len(), 10);
    for case in cases.as_array().unwrap() {
        let column = |name: &str| case["track"][name].as_array().unwrap().iter();
        let track = Prosody {
            pitch_min_hz: case["track"]["pitch_min_hz"].as_f64(),
            pitch_max_hz: case["track"]["pitch_max_hz"].as_f64(),
            times_ms: column("times_ms").map(|v| v.as_i64().unwrap()).collect(),
            pitch_hz: column("pitch_hz").map(Value::as_f64).collect(),
            intensity: column("intensity").map(|v| v.as_f64().unwrap()).collect(),
        };
        let got = graph_svg(
            &track,
            case["duration_ms"].as_u64().unwrap(),
            case["source"].as_str().unwrap(),
        );
        for (got, want) in got.lines().zip(case["svg"].as_str().unwrap().lines()) {
            assert_eq!(got, want, "{}", case["name"]);
        }
        assert_eq!(got, case["svg"].as_str().unwrap(), "{}", case["name"]);
    }
}
