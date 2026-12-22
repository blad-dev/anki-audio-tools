//! Noise removal equals the original's `deep-filter -D [--pf]` (F-OPS-12, SPEC 8.3: residual at most -80 dBFS).
//! tests/goldens/deep_filter_*.wav come from that program, built from the same tag: make_deep_filter_goldens.sh.

mod common;

use std::sync::atomic::AtomicI32;

use common::{residual_dbfs, samples};
use snappy_neural::{DeepFilter, NeuralError};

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
