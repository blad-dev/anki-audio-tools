//! Which pauses are cut, and the filter graph that cuts them, equal the original's (F-OPS-10).
//! tests/goldens/pauses.json comes from the original's own code: make_pause_goldens.py.

use serde_json::Value;
use snappy_ops::pauses::{
    cut_pauses, filter_script, kept_so_far, kept_speech_so_far, limit_ms, pause_filter_graph, silencedetect_filter,
    silences_between_speech, silences_found, silences_printed, silero_flags, silero_settings_printed, speech_found,
    Interval,
};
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
            let printed = found.iter().map(|(start, end)| format!("{start} -- {}", end.unwrap()));
            silences_between_speech(&speech_found(&printed.collect::<Vec<_>>(), duration_ms), duration_ms)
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
            filter_script(&pause_filter_graph(&plan.keep, &edit)),
            case["script"].as_str().unwrap(),
            "{case}"
        );
    }
}

#[test]
fn silences_are_read_as_the_original_read_them() {
    let lines = [
        "silence_start: 0.35",
        "silence_end: 0.95 | silence_duration: 0.6",
        "silence_start: 2.26757e-05", // its pattern knows no exponents
        "silence_end: 3 | silence_duration: 3",
        "silence_end: 5.5 | silence_duration: 0.5",
        "silence_start: -0.01",
    ]
    .map(str::to_owned);
    assert_eq!(
        silences_printed(&lines),
        [
            (0.35, Some(0.95)),
            (2.26757, Some(3.0)),
            (5.0, Some(5.5)),
            (-0.01, None)
        ]
    );
}

#[test]
fn the_threshold_is_written_as_python_writes_it() {
    let written = [-45.0, -42.5, 0.0, -0.1, -33.33333333, -100.0, -0.00001234].map(|db| silencedetect_filter(db, 300));
    let want = ["-45", "-42.5", "0", "-0.1", "-33.3333", "-100", "-1.234e-05"];
    assert_eq!(written, want.map(|db| format!("silencedetect=noise={db}dB:d=0.300")));
}

/// silencedetect names a silence once it has lasted `min_silence_ms`, and its end when it ends.
#[test]
fn what_is_kept_so_far_is_the_beginning_of_what_is_kept_in_the_end() {
    let mut seed = 7_u64;
    let mut random = |below: u64| {
        seed = seed
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1_442_695_040_888_963_407);
        (seed >> 33) % below
    };
    let (mut early, mut late) = (0, 0);
    for _ in 0..2_000 {
        let (min_silence, min_speech) = (20 + random(300), 10 + random(200));
        let mut silences = Vec::new();
        let mut at = random(2) * random(400);
        while at < 3_000 {
            let end = at + min_silence + random(500);
            silences.push((at, end));
            at = end + 1 + random(500);
        }
        let duration = 3_000 + random(400);
        let seconds = |ms: u64| ms as f64 / 1000.0;
        let all: Vec<_> = silences
            .iter()
            .filter(|(start, _)| start + min_silence <= duration)
            .map(|&(start, end)| (seconds(start), (end < duration).then_some(seconds(end))))
            .collect();
        let plan = cut_pauses(&silences_found(&all, duration), duration, min_silence, min_speech);
        for heard in (0..=duration).step_by(97) {
            let found: Vec<_> = silences
                .iter()
                .filter(|(start, _)| start + min_silence <= heard)
                .map(|&(start, end)| (seconds(start), (end <= heard).then_some(seconds(end))))
                .collect();
            let sure = kept_so_far(&found, heard, min_silence, min_speech);
            for (index, part) in sure.iter().enumerate() {
                let kept = plan.keep[index];
                assert_eq!(
                    part.start_ms, kept.start_ms,
                    "{found:?} at {heard}: {sure:?} of {:?}",
                    plan.keep
                );
                assert!(
                    part.end_ms <= kept.end_ms,
                    "{found:?} at {heard}: {sure:?} of {:?}",
                    plan.keep
                );
                assert!(index + 1 == sure.len() || part.end_ms == kept.end_ms);
            }
            let length = |parts: &[Interval]| parts.iter().map(|i| i.end_ms - i.start_ms).sum::<u64>();
            early += length(&sure);
            late += length(&plan.keep) * heard / duration;
        }
    }
    assert!(early * 2 > late, "too little is known early: {early} of {late}");
}

#[test]
fn silero_gets_the_originals_flags_and_shows_its_programs_settings() {
    let flags = [
        "threshold=0.85",
        "min-silence-duration=0.15",
        "min-speech-duration=0.04",
    ];
    assert_eq!(
        silero_flags(0.85, 0.15, 0.04),
        flags.map(|flag| format!("--silero-vad-{flag}"))
    );
    // What sherpa-onnx-vad 1.13.2 printed.
    let want = r#"VadModelConfig(silero_vad=SileroVadModelConfig(model="silero_vad.onnx", threshold=0.85, min_silence_duration=0.15, min_speech_duration=0.04, max_speech_duration=20, window_size=512, neg_threshold=-1), ten_vad=TenVadModelConfig(model="", threshold=0.5, min_silence_duration=0.5, min_speech_duration=0.25, max_speech_duration=20, window_size=256), sample_rate=16000, num_threads=1, provider="cpu", debug=False)"#;
    assert_eq!(silero_settings_printed("silero_vad.onnx", 0.85, 0.15, 0.04), want);
}

/// Silero names each piece of speech when it is over.
#[test]
fn speech_found_so_far_keeps_the_beginning_of_what_is_kept_in_the_end() {
    let mut seed = 11_u64;
    let mut random = |below: u64| {
        seed = seed
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1_442_695_040_888_963_407);
        (seed >> 33) % below
    };
    let mut early = 0;
    for _ in 0..2_000 {
        let (min_silence, min_speech) = (20 + random(300), 10 + random(200));
        let (duration, mut at) = (3_000 + random(400), random(2) * random(400));
        let mut speech = Vec::new();
        while at < duration {
            let end_ms = (at + 1 + random(500)).min(duration);
            speech.push(Interval { start_ms: at, end_ms });
            at = end_ms + random(3) * random(300); // often at once
        }
        let plan = cut_pauses(
            &silences_between_speech(&speech, duration),
            duration,
            min_silence,
            min_speech,
        );
        for heard in 0..=speech.len() {
            let sure = kept_speech_so_far(&speech[..heard], min_silence, min_speech);
            for (index, part) in sure.iter().enumerate() {
                let kept = plan.keep[index];
                assert_eq!(part.start_ms, kept.start_ms, "{speech:?} {heard}");
                let whole = index + 1 < sure.len();
                assert!(
                    part.end_ms == kept.end_ms || !whole && part.end_ms < kept.end_ms,
                    "{speech:?} {heard}"
                );
            }
            early += usize::from(!sure.is_empty() && heard < speech.len());
        }
    }
    assert!(early > 5_000, "{early}");
}

#[test]
fn a_limit_is_at_least_a_millisecond() {
    assert_eq!([0.0, 0.0004, 0.3].map(limit_ms), [1, 1, 300]);
}

#[test]
fn sound_that_has_just_lasted_long_enough_is_sure() {
    let (whole, last) = ((0, 1_000), (2_000, 2_100));
    let want = [whole, last].map(|(start_ms, end_ms)| Interval { start_ms, end_ms });
    assert_eq!(kept_so_far(&[(1.0, Some(2.0))], 2_600, 500, 100), want);
    assert_eq!(kept_speech_so_far(&want, 500, 100), want);
}
