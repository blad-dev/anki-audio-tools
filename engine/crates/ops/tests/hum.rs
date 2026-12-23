//! Pitch Hum's cleaning of Praat's frames: the original's own unit tests (original: tests/test_audio_pitch_hum.py). The
//! sound of made-up frames is compared with the original's here (make_hum_goldens.py), that of real recordings in
//! crates/engine/tests/stdio.rs.

use snappy_ops::hum::{hum, hum_of_sine, Frame, Frames, HUM_SAMPLE_RATE};

fn frames(points: &[(f64, Option<f64>)]) -> Vec<Frame> {
    let frame = |&(time_s, pitch_hz): &(f64, Option<f64>)| Frame {
        time_s,
        pitch_hz,
        intensity_db: pitch_hz.map(|_| 50.0),
    };
    points.iter().map(frame).collect()
}

fn cleaned(points: &[(f64, Option<f64>)], ceiling_hz: f64) -> Vec<Option<f64>> {
    let frames = Frames::clean(frames(points), (75.0, ceiling_hz));
    frames.as_slice().iter().map(|frame| frame.pitch_hz).collect()
}

#[test]
fn pitches_are_brought_into_the_range() {
    let points = [(0.0, Some(40.0)), (0.01, Some(1200.0)), (0.02, None)];
    assert_eq!(cleaned(&points, 500.0), [Some(75.0), Some(500.0), None]);
}

#[test]
fn a_frame_that_jumps_an_octave_loses_its_pitch() {
    let points = [
        (0.0, Some(220.0)),
        (0.01, Some(880.0)),
        (0.02, Some(225.0)),
        (0.03, Some(230.0)),
    ];
    assert_eq!(cleaned(&points, 1000.0), [Some(220.0), None, Some(225.0), Some(230.0)]);
}

#[test]
fn a_jump_from_only_one_neighbour_is_no_mistake() {
    // 180 is just as far from 100 as is still allowed, and farther from 99 and 95.
    for around in [(100.0, 99.0), (99.0, 100.0), (110.0, 95.0), (95.0, 110.0)] {
        let points = [(0.0, Some(around.0)), (0.01, Some(180.0)), (0.02, Some(around.1))];
        let median = f64::max(around.0, around.1);
        assert_eq!(cleaned(&points, 500.0)[1], Some(median), "{around:?}");
    }
}

#[test]
fn three_voiced_frames_in_a_row_give_their_median() {
    let points = [
        (0.0, Some(200.0)),
        (0.01, Some(260.0)),
        (0.02, Some(210.0)),
        (0.03, Some(220.0)),
    ];
    assert_eq!(
        cleaned(&points, 500.0),
        [Some(200.0), Some(210.0), Some(220.0), Some(220.0)]
    );
}

#[test]
fn voiced_parts_under_30_ms_are_dropped_unless_the_clip_cuts_them() {
    let points = [
        (0.0, None),
        (0.01, Some(200.0)),
        (0.02, Some(210.0)),
        (0.035, None),
        (0.08, Some(230.0)),
        (0.12, Some(240.0)),
        (0.16, Some(250.0)),
        (0.2, None),
        (0.21, Some(200.0)),
    ];
    let mut want = vec![None; 4];
    want.extend([Some(230.0), Some(240.0), Some(250.0), None, Some(200.0)]);
    assert_eq!(cleaned(&points, 500.0), want);
}

#[test]
fn a_voiced_part_of_exactly_30_ms_stays() {
    let points = [(0.0, None), (0.01, Some(200.0)), (0.02, Some(210.0)), (0.04, None)];
    assert_eq!(cleaned(&points, 500.0), [None, Some(200.0), Some(210.0), None]);
}

#[test]
fn a_break_is_silent_and_a_hum_has_the_clips_length() {
    let voice = |from: usize, to: usize| (from..to).map(|i| (i as f64 * 0.01, Some(220.0)));
    let pause = (35..70).map(|i| (i as f64 * 0.01, None));
    let points: Vec<_> = voice(0, 35).chain(pause).chain(voice(70, 105)).collect();
    let pcm = hum(&Frames::clean(frames(&points), (75.0, 500.0)), 1.05);
    let at = |seconds: f64| (seconds * f64::from(HUM_SAMPLE_RATE)) as usize;
    let rms = |part: &[i16]| (part.iter().map(|&s| f64::from(s).powi(2)).sum::<f64>() / part.len() as f64).sqrt();
    assert_eq!(pcm.len(), 23_152); // half to even
    assert!(rms(&pcm[at(0.1)..at(0.3)]) > 4000.0);
    assert_eq!(rms(&pcm[at(0.4)..at(0.65)]), 0.0);
    assert!(rms(&pcm[at(0.8)..at(1.0)]) > 4000.0);
    assert!(hum(&Frames::clean(Vec::new(), (75.0, 500.0)), 0.1)
        .iter()
        .all(|&s| s == 0));
}

fn golden(name: &str) -> Vec<u8> {
    std::fs::read(format!("{}/tests/goldens/{name}", env!("CARGO_MANIFEST_DIR"))).unwrap()
}

/// Sample for sample; a platform's own `sin` may round one the other way.
fn assert_sounds_as(got: &[i16], name: &str) {
    let want: Vec<i16> = golden(name)
        .as_chunks::<2>()
        .0
        .iter()
        .map(|&pair| i16::from_le_bytes(pair))
        .collect();
    assert_eq!(got.len(), want.len(), "{name}");
    for (index, (got, want)) in got.iter().zip(&want).enumerate() {
        assert!(got.abs_diff(*want) <= 1, "{name}, sample {index}: {got} for {want}");
    }
}

#[test]
fn the_hum_of_made_up_frames_is_the_originals() {
    let raw: serde_json::Value = serde_json::from_slice(&golden("hum.json")).unwrap();
    let floats = |name: &str| -> Vec<f64> { serde_json::from_value(raw[name].clone()).unwrap() };
    let duration_s = raw["duration_s"].as_f64().unwrap();
    let from_praat = |intensity_times: &[f64], intensities: &[f64]| {
        let (times, pitches) = (floats("pitch_times"), floats("pitch_values"));
        Frames::from_praat(&times, &pitches, intensity_times, intensities, (75.0, 500.0))
    };
    let frames = from_praat(&floats("intensity_times"), &floats("intensity_values"));
    let sine: Vec<f64> = (0..19_000)
        .map(|index| f64::from(index * 37 % 2001 - 1200) / 1000.0)
        .collect();
    assert_sounds_as(&hum(&frames, duration_s), "hum_direct.pcm");
    assert_sounds_as(&hum_of_sine(&sine, &frames, duration_s), "hum_pitch_tier.pcm");
    assert_sounds_as(&hum(&from_praat(&[], &[]), duration_s), "hum_direct_no_intensity.pcm");
}

#[test]
fn a_sine_of_nothing_is_only_the_onsets() {
    let voiced = Frames::clean(frames(&[(0.0, Some(220.0)), (0.5, Some(220.0))]), (75.0, 500.0));
    let onset = 1544; // 70 ms
    for sine in [vec![0.0; 22_050], vec![f64::NAN; 22_050]] {
        let pcm = hum_of_sine(&sine, &voiced, 1.0);
        assert!(pcm[..onset].iter().any(|&s| s != 0) && pcm[onset..].iter().all(|&s| s == 0));
    }
}
