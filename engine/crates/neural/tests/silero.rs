//! Silero VAD hears the speech the original's `sherpa-onnx-vad` printed (F-OPS-10).
//! tests/goldens/silero* come from that program: make_silero_goldens.sh.

mod common;

use std::ops::Range;
use std::sync::atomic::AtomicI32;

use common::samples;
use snappy_neural::{NeuralError, Silero, SileroSettings};

fn speech(model: &mut Silero, samples: &[i16]) -> Vec<Range<usize>> {
    model.speech(samples, &AtomicI32::new(0)).unwrap()
}

const NORMAL: SileroSettings = SileroSettings {
    threshold: 0.5,
    min_silence_seconds: 0.45,
    min_speech_seconds: 0.1,
};

#[test]
fn hears_the_speech_the_original_program_heard() {
    let input = samples("silero_in.wav");
    let printed = include_str!("goldens/silero.txt");
    let mut runs = 0;
    let mut want: Vec<&str> = Vec::new();
    let mut got: Vec<String> = Vec::new();
    for line in printed.lines() {
        if line.contains("--") {
            want.push(line);
            continue;
        }
        let numbers: Vec<f64> = line.split(' ').map(|number| number.parse().unwrap()).collect();
        let settings = SileroSettings {
            threshold: numbers[0],
            min_silence_seconds: numbers[1],
            min_speech_seconds: numbers[2],
        };
        let found = speech(&mut Silero::load(settings).unwrap(), &input);
        got.extend(found.iter().map(Silero::printed));
        runs += 1;
    }
    assert_eq!(runs, 4);
    assert_eq!(got, want);
}

#[test]
fn the_speech_is_what_the_original_program_wrote() {
    let input = samples("silero_in.wav");
    let settings = SileroSettings {
        threshold: 0.85,
        min_silence_seconds: 0.15,
        min_speech_seconds: 0.04,
    };
    let found = speech(&mut Silero::load(settings).unwrap(), &input);
    let written: Vec<i16> = found
        .into_iter()
        .flat_map(|part| input[part].to_vec())
        .map(Silero::written)
        .collect();
    assert_eq!(written, samples("silero_out.wav"));
}

#[test]
fn one_model_hears_clip_after_clip() {
    let input = samples("silero_in.wav");
    let mut model = Silero::load(NORMAL).unwrap();
    let first = speech(&mut model, &input);
    assert!(!first.is_empty());
    assert_eq!(
        speech(&mut model, &input[..20_000]),
        speech(&mut Silero::load(NORMAL).unwrap(), &input[..20_000])
    );
    assert_eq!(speech(&mut model, &input), first);
}

#[test]
fn a_clip_in_pieces_has_the_same_speech() {
    let input = samples("silero_in.wav");
    let mut model = Silero::load(NORMAL).unwrap();
    let whole = speech(&mut model, &input);
    for length in [160, 512, 1_000, 70_000] {
        let mut hearing = model.hear();
        let mut before = 0;
        for piece in input.chunks(length) {
            let found = hearing.piece(piece);
            assert_eq!(found, &whole[..found.len()]);
            before = found.len();
        }
        assert!(before > 0, "nothing before the end");
        assert_eq!(hearing.finish(), whole, "{length}");
    }
}

#[test]
fn a_clip_too_short_to_judge_has_no_speech() {
    let mut model = Silero::load(NORMAL).unwrap();
    for length in [0, 1, 512, 513] {
        assert!(speech(&mut model, &vec![9_000; length]).is_empty(), "{length}");
    }
}

#[test]
fn a_threshold_the_original_program_refused_is_refused() {
    for threshold in [0.0, 0.009, 1.0] {
        let settings = SileroSettings { threshold, ..NORMAL };
        assert!(
            matches!(Silero::load(settings), Err(NeuralError::Failed(_))),
            "{threshold}"
        );
    }
}

#[test]
fn a_cancelled_job_stops_and_leaves_the_model_usable() {
    let input = samples("silero_in.wav");
    let mut model = Silero::load(NORMAL).unwrap();
    assert_eq!(model.speech(&input, &AtomicI32::new(1)), Err(NeuralError::Cancelled));
    assert_eq!(
        speech(&mut model, &input),
        speech(&mut Silero::load(NORMAL).unwrap(), &input)
    );
}
