//! DPDFNet equals the original's `dpdfnet enhance --attn-limit-db 12` (F-OPS-14, SPEC 8.3: residual at most -80 dBFS).
//! tests/goldens/dpdfnet_*.wav come from that program: make_dpdfnet_goldens.py.

mod common;

use std::sync::atomic::AtomicI32;

use common::{residual_dbfs, samples};
use snappy_neural::{DpdfNet, NeuralError};

fn clean(samples: &[i16], cancel: i32) -> Result<Vec<i16>, NeuralError> {
    let samples: Vec<f32> = samples.iter().map(|s| f32::from(*s) / 32768.0).collect();
    let mut clean = Vec::new();
    DpdfNet::load()?.clean(&samples, 12.0, &AtomicI32::new(cancel), &mut |piece| {
        clean.extend_from_slice(piece)
    })?;
    Ok(clean)
}

#[test]
fn cleans_speech_as_the_original_program_does() {
    let (input, want) = (samples("dpdfnet_in.wav"), samples("dpdfnet_12.wav"));
    let got = clean(&input, 0).unwrap();
    assert_eq!(got.len(), want.len());
    let residual = residual_dbfs(&got, &want);
    assert!(residual <= -80.0, "{residual:.1} dBFS");
}

#[test]
fn any_length_stays_as_long_as_it_was() {
    let input = samples("dpdfnet_in.wav");
    for length in [0, 1, 159, 160, 161, 1000] {
        assert_eq!(clean(&input[..length], 0).unwrap().len(), length);
    }
}

#[test]
fn a_cancelled_job_stops() {
    assert_eq!(clean(&[0; 16_000], 1), Err(NeuralError::Cancelled));
}
