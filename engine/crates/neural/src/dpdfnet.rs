//! DPDFNet with what the original's `dpdfnet enhance --attn-limit-db` did around it (F-OPS-14): NOTES.md. That program
//! worked on the whole clip at once; this gives the same sound frame by frame.

use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::Arc;

use realfft::num_complex::Complex32;
use realfft::{ComplexToReal, RealFftPlanner, RealToComplex};

use crate::litert::Interpreter;
use crate::NeuralError;

const WINDOW: usize = 320;
const HOP: usize = WINDOW / 2;
const BINS: usize = HOP + 1;
const SPECTRUM_SCALE: f32 = 1.0 / WINDOW as f32;
/// The model's sound comes this many frames after its input.
const LATE_FRAMES: usize = 4;
/// Half a window of padding, then the model's delay.
const SKIPPED: usize = HOP + LATE_FRAMES * HOP;

#[repr(align(16))]
struct Aligned<T: ?Sized>(T);

static MODEL: &Aligned<[u8]> = &Aligned(*include_bytes!(env!("SNAPPY_DPDFNET_MODEL")));

/// The loaded model, for one clip: its state cannot be cleared (LiteRT's reset leaves the model's variables).
pub struct DpdfNet {
    interpreter: Interpreter,
    forward: Arc<dyn RealToComplex<f32>>,
    inverse: Arc<dyn ComplexToReal<f32>>,
    window: [f32; WINDOW],
}

impl DpdfNet {
    pub const SAMPLE_RATE: u32 = 16_000;

    pub fn load() -> Result<Self, NeuralError> {
        let mut planner = RealFftPlanner::new();
        Ok(Self {
            interpreter: Interpreter::new(&MODEL.0)?,
            forward: planner.plan_fft_forward(WINDOW),
            inverse: planner.plan_fft_inverse(WINDOW),
            window: std::array::from_fn(|i| {
                let sin = (std::f64::consts::FRAC_PI_2 * (i as f64 + 0.5) / HOP as f64).sin();
                (std::f64::consts::FRAC_PI_2 * sin * sin).sin() as f32
            }),
        })
    }

    /// Gives `sink` the cleaned clip (16 kHz mono) piece by piece, as long as the noisy one. At most `limit_db` of the
    /// noise goes. Polls `cancel`.
    pub fn clean(
        mut self,
        samples: &[f32],
        limit_db: f64,
        cancel: &AtomicI32,
        sink: &mut dyn FnMut(&[i16]),
    ) -> Result<(), NeuralError> {
        let alpha = 10f64.powf(-limit_db / 20.0) as f32;
        // Half a window mirrored at the start, a window of silence at the end, and half a window more of it, mirrored.
        let at = |index: usize| samples.get(index.abs_diff(HOP)).copied().unwrap_or(0.0);
        let frames = 1 + (samples.len() + WINDOW) / HOP;

        let mut time = self.forward.make_input_vec();
        let mut spectrum = self.forward.make_output_vec();
        let mut late = [[Complex32::ZERO; BINS]; LATE_FRAMES]; // the last noisy spectra, a ring
        let (mut input, mut output) = ([0f32; 2 * BINS], [0f32; 2 * BINS]);
        let (mut sum, mut weight) = ([0f32; WINDOW], [0f32; WINDOW]);
        let (mut skip, mut left) = (SKIPPED, samples.len());
        let mut give = |sound: &[f32], weight: &[f32]| {
            let skipped = skip.min(sound.len());
            skip -= skipped;
            let piece: Vec<i16> = sound[skipped..]
                .iter()
                .zip(&weight[skipped..])
                .take(left)
                .map(|(s, w)| {
                    let s = if *w > f32::EPSILON { s / w } else { *s };
                    ((s / SPECTRUM_SCALE).clamp(-1.0, 1.0) * 32767.0) as i16
                })
                .collect();
            left -= piece.len();
            sink(&piece);
            left
        };

        for frame in 0..frames {
            if cancel.load(Ordering::Relaxed) != 0 {
                return Err(NeuralError::Cancelled);
            }
            for (i, (to, window)) in time.iter_mut().zip(&self.window).enumerate() {
                *to = at(frame * HOP + i) * window;
            }
            self.forward.process(&mut time, &mut spectrum).map_err(failed)?;
            for (to, bin) in input.as_chunks_mut::<2>().0.iter_mut().zip(&mut spectrum) {
                *bin *= SPECTRUM_SCALE;
                *to = [bin.re, bin.im];
            }
            self.interpreter.run(&input, &mut output)?;

            let noisy = &mut late[frame % LATE_FRAMES];
            for ((bin, clean), noisy) in spectrum.iter_mut().zip(output.as_chunks::<2>().0).zip(noisy) {
                let mixed = *noisy * alpha + Complex32::new(clean[0], clean[1]) * (1.0 - alpha);
                *noisy = *bin;
                *bin = mixed;
            }
            // Real signals have none there; numpy's irfft ignores it, realfft calls it an error.
            spectrum[0].im = 0.0;
            spectrum[BINS - 1].im = 0.0;
            self.inverse.process(&mut spectrum, &mut time).map_err(failed)?;
            for (i, window) in self.window.iter().enumerate() {
                sum[i] += time[i] / WINDOW as f32 * window;
                weight[i] += window * window;
            }
            give(&sum[..HOP], &weight[..HOP]);
            for half in [&mut sum, &mut weight] {
                half.copy_within(HOP.., 0);
                half[HOP..].fill(0.0);
            }
        }
        let missing = give(&sum[..HOP], &weight[..HOP]);
        sink(&vec![0; missing]);
        Ok(())
    }
}

fn failed(error: impl std::fmt::Display) -> NeuralError {
    NeuralError::Failed(error.to_string())
}
