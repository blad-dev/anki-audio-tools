//! Standard noise removal: what `deep-filter -D [--pf]` 0.5.6 does with a 48 kHz mono 16-bit WAV (F-OPS-12).

use std::sync::atomic::{AtomicI32, Ordering};

use df::tract::{DfParams, DfTract, ReduceMask, RuntimeParams};
use ndarray::{ArrayView2, ArrayViewMut2};

use crate::NeuralError;

pub struct DeepFilter {
    // Never run: every clip gets a clone, so no state goes from one clip to the next.
    plain: DfTract,
    post_filter: DfTract,
}

impl DeepFilter {
    pub const SAMPLE_RATE: u32 = 48_000;

    /// Unpacks and prepares the model: ~130 ms, once.
    pub fn load() -> Result<Self, NeuralError> {
        // The program's defaults, which differ from the library's.
        let program = || {
            RuntimeParams::default()
                .with_atten_lim(100.0)
                .with_thresholds(-15.0, 35.0, 35.0)
                .with_mask_reduce(ReduceMask::MAX)
        };
        let model = |params: RuntimeParams| DfTract::new(DfParams::default(), &params).map_err(failed);
        Ok(Self {
            plain: model(program())?,
            post_filter: model(program().with_post_filter(0.02))?,
        })
    }

    /// The cleaned clip, 30 ms shorter at its end (the model's delay is cut from its start). Polls `cancel`.
    pub fn clean(&self, samples: &[i16], post_filter: bool, cancel: &AtomicI32) -> Result<Vec<i16>, NeuralError> {
        let mut model = if post_filter {
            self.post_filter.clone()
        } else {
            self.plain.clone()
        };
        let hop = model.hop_size;
        let delay = model.fft_size - hop + model.lookahead * hop;
        if samples.len() <= delay {
            return Err(NeuralError::TooShort);
        }
        let noisy: Vec<f32> = samples.iter().map(|s| f32::from(*s) / f32::from(i16::MAX)).collect();
        // A last hop that is not whole is not processed: it stays silent.
        let mut clean = vec![0f32; noisy.len()];
        for (from, to) in noisy.chunks_exact(hop).zip(clean.chunks_exact_mut(hop)) {
            if cancel.load(Ordering::Relaxed) != 0 {
                return Err(NeuralError::Cancelled);
            }
            let from = ArrayView2::from_shape((1, hop), from).map_err(failed)?;
            let to = ArrayViewMut2::from_shape((1, hop), to).map_err(failed)?;
            model.process(from, to).map_err(failed)?;
        }
        Ok(clean[delay..]
            .iter()
            .map(|s| (s * f32::from(i16::MAX)) as i16)
            .collect())
    }
}

fn failed(error: impl std::fmt::Display) -> NeuralError {
    NeuralError::Failed(format!("DeepFilterNet noise removal failed: {error:#}"))
}
