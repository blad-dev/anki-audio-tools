//! Noise removal equals the original's `deep-filter -D [--pf]` (F-OPS-12, SPEC 8.3: residual at most -80 dBFS).
//! tests/goldens/deep_filter_*.wav come from that program, built from the same tag: make_deep_filter_goldens.sh.

use std::path::PathBuf;
use std::sync::atomic::AtomicI32;

use snappy_neural::{DeepFilter, NeuralError};

/// A 16-bit mono WAV's samples; the goldens have the plain 44-byte header or an extensible one.
fn samples(name: &str) -> Vec<i16> {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests/goldens")
        .join(name);
    let bytes = std::fs::read(path).unwrap();
    let data = bytes.windows(4).position(|w| w == b"data").unwrap() + 8;
    bytes[data..]
        .as_chunks::<2>()
        .0
        .iter()
        .map(|b| i16::from_le_bytes(*b))
        .collect()
}

fn residual_dbfs(a: &[i16], b: &[i16]) -> f64 {
    let sum: f64 = a
        .iter()
        .zip(b)
        .map(|(a, b)| (f64::from(*a) - f64::from(*b)).powi(2))
        .sum();
    20.0 * ((sum / a.len() as f64).sqrt() / 32768.0).max(1e-12).log10()
}

fn clean(model: &DeepFilter, samples: &[i16], cancel: i32) -> Result<Vec<i16>, NeuralError> {
    let mut clean = Vec::new();
    model.clean(samples, &AtomicI32::new(cancel), &mut |piece| {
        clean.extend_from_slice(piece)
    })?;
    Ok(clean)
}

#[test]
fn cleans_speech_as_the_original_program_does() {
    let input = samples("deep_filter_in.wav");
    for (post_filter, name) in [(false, "deep_filter_plain.wav"), (true, "deep_filter_pf.wav")] {
        let want = samples(name);
        let got = clean(&DeepFilter::load(post_filter).unwrap(), &input, 0).unwrap();
        assert_eq!(got.len(), want.len(), "{name}");
        let residual = residual_dbfs(&got, &want);
        assert!(residual <= -80.0, "{name}: {residual:.1} dBFS");
    }
}

#[test]
fn one_file_does_not_change_the_next() {
    let input = samples("deep_filter_in.wav");
    let model = DeepFilter::load(true).unwrap();
    let first = clean(&model, &input, 0).unwrap();
    assert_eq!(clean(&model, &input, 0).unwrap(), first);
}

#[test]
fn a_clip_shorter_than_the_delay_gives_an_error_and_a_cancelled_one_stops() {
    let model = DeepFilter::load(true).unwrap();
    assert!(matches!(clean(&model, &[0; 1440], 0), Err(NeuralError::TooShort)));
    assert!(matches!(clean(&model, &[0; 48_000], 1), Err(NeuralError::Cancelled)));
}
