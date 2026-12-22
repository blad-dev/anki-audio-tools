//! RNNoise equals the original's `rnnoise-cli denoise` (F-OPS-13, SPEC 8.3: residual at most -80 dBFS).
//! tests/goldens/rnnoise.wav comes from that program: make_rnnoise_goldens.sh.

mod common;

use std::sync::atomic::AtomicI32;

use common::{residual_dbfs, samples};
use snappy_neural::{rnnoise, NeuralError};

fn clean(samples: &[i16], cancel: i32) -> Result<Vec<i16>, NeuralError> {
    let mut clean = Vec::new();
    rnnoise(samples, &AtomicI32::new(cancel), &mut |piece| {
        clean.extend_from_slice(piece)
    })?;
    Ok(clean)
}

#[test]
fn cleans_speech_as_the_original_program_does() {
    let (input, want) = (samples("deep_filter_in.wav"), samples("rnnoise.wav"));
    let got = clean(&input, 0).unwrap();
    assert_eq!(got.len(), want.len());
    let residual = residual_dbfs(&got, &want);
    assert!(residual <= -80.0, "{residual:.1} dBFS");
}

#[test]
fn any_length_stays_as_long_as_it_was() {
    let input = samples("deep_filter_in.wav");
    for length in [0, 1, 479, 480, 481, 5000] {
        assert_eq!(clean(&input[..length], 0).unwrap().len(), length);
    }
}

#[test]
fn a_cancelled_job_stops() {
    assert_eq!(clean(&[0; 48_000], 1), Err(NeuralError::Cancelled));
}
