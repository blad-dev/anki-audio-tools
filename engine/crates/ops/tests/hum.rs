//! Pitch Hum's cleaning of Praat's frames: the original's own unit tests (main: tests/test_audio_pitch_hum.py). The
//! sound itself is compared with the original's in crates/engine/tests/stdio.rs.

use snappy_ops::hum::{hum, Frame, Frames, HUM_SAMPLE_RATE};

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
