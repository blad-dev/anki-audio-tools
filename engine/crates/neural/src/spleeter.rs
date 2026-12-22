//! Spleeter's vocals (F-OPS-15): the original's `sherpa-onnx-offline-source-separation`, a stretch of the clip at a time,
//! with silence around the clip: NOTES.md.

use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::Arc;
use std::time::Duration;

use realfft::num_complex::Complex;
use realfft::{ComplexToReal, RealFftPlanner, RealToComplex};

use crate::onnx::{Run, Session};
use crate::NeuralError;

const WINDOW: usize = 4096;
const HOP: usize = 1024;
/// The frames the models look at together, whatever comes before and after them.
const FRAMES: usize = 512;
/// The lower half of the spectrum; the program leaves the upper one silent.
const BINS: usize = 1024;
/// The squares of the windows over each other add up to this everywhere.
const OVERLAP: f32 = 1.5;
/// With this much silence before the clip, its first sample is in as many windows as all the others.
const BEFORE: usize = WINDOW - HOP;
/// The numbers given at once, about 0.1 s: whoever takes them works while the next ones are made.
const PIECE: usize = 8 * 2 * HOP;
const CANCEL_POLL: Duration = Duration::from_millis(5);

static VOCALS: &[u8] = include_bytes!(env!("SNAPPY_SPLEETER_VOCALS_MODEL"));
static ACCOMPANIMENT: &[u8] = include_bytes!(env!("SNAPPY_SPLEETER_ACCOMPANIMENT_MODEL"));

/// The two loaded models, for one clip after the other.
pub struct Spleeter {
    vocals: Session,
    accompaniment: Session,
    forward: Arc<dyn RealToComplex<f32>>,
    inverse: Arc<dyn ComplexToReal<f32>>,
    window: Vec<f32>,
}

impl Spleeter {
    pub const SAMPLE_RATE: u32 = 44_100;

    pub fn load() -> Result<Self, NeuralError> {
        let load = |model| Session::load(model, [c"x", c"y"]);
        let (vocals, accompaniment) = std::thread::scope(|scope| {
            let vocals = scope.spawn(|| load(VOCALS));
            let accompaniment = load(ACCOMPANIMENT);
            (vocals.join().expect("loading thread"), accompaniment)
        });
        let mut planner = RealFftPlanner::new();
        let turn = std::f64::consts::TAU / WINDOW as f64;
        Ok(Self {
            vocals: vocals?,
            accompaniment: accompaniment?,
            forward: planner.plan_fft_forward(WINDOW),
            inverse: planner.plan_fft_inverse(WINDOW),
            window: (0..WINDOW)
                .map(|i| (0.5 - 0.5 * (turn * i as f64).cos()) as f32)
                .collect(),
        })
    }

    /// `at_once` runs the two models at the same time, which takes half as long and twice the memory. Gives `sink` the voices of a clip (44.1 kHz, left and right in turn) piece by piece, as long as the clip. Heeds
    /// `cancel` within a few milliseconds.
    pub fn separate(
        &self,
        samples: &[i16],
        at_once: bool,
        cancel: &AtomicI32,
        sink: &mut dyn FnMut(&[i16]),
    ) -> Result<(), NeuralError> {
        let length = samples.len() / 2;
        let sample = |channel: usize, at: usize| {
            let at = at.checked_sub(BEFORE).filter(|at| *at < length);
            at.map_or(0.0, |at| f32::from(samples[2 * at + channel]) / 32768.0)
        };
        let frames = (BEFORE + length).div_ceil(HOP);
        let mut frame = vec![0.0; WINDOW];
        let mut scratch = self.forward.make_scratch_vec();
        let mut unscratch = self.inverse.make_scratch_vec();
        let mut masked = self.inverse.make_input_vec();
        // What the windows so far add up to, from the last frame's first sample on.
        let mut sums = [[0.0f32; WINDOW]; 2];
        let mut piece = Vec::with_capacity(2 * PIECE);
        let mut skip = BEFORE;
        let mut left = length;
        for first in (0..frames).step_by(FRAMES) {
            let count = FRAMES.min(frames - first);
            let mut spectra = vec![Complex::default(); 2 * count * (WINDOW / 2 + 1)];
            let mut loudness = vec![0.0; 2 * FRAMES * BINS];
            for (index, spectrum) in spectra.as_chunks_mut::<{ WINDOW / 2 + 1 }>().0.iter_mut().enumerate() {
                let (channel, row) = (index / count, index % count);
                let start = (first + row) * HOP;
                for (i, (value, weight)) in frame.iter_mut().zip(&self.window).enumerate() {
                    *value = sample(channel, start + i) * weight;
                }
                let done = self.forward.process_with_scratch(&mut frame, spectrum, &mut scratch);
                done.expect("the plan's lengths");
                let row = &mut loudness[(channel * FRAMES + row) * BINS..][..BINS];
                row.iter_mut().zip(&*spectrum).for_each(|(x, bin)| *x = bin.norm());
            }
            let [vocals, accompaniment] = self.stems(&loudness, at_once, cancel)?;
            for row in 0..count {
                for (channel, sum) in sums.iter_mut().enumerate() {
                    let spectrum = &spectra[(channel * count + row) * (WINDOW / 2 + 1)..];
                    let at = (channel * FRAMES + row) * BINS;
                    masked.fill(Complex::default());
                    for (i, bin) in masked[..BINS].iter_mut().enumerate() {
                        let (voice, rest) = (vocals[at + i].powi(2), accompaniment[at + i].powi(2));
                        *bin = spectrum[i] * ((voice + 0.5e-10) / (voice + rest + 1e-10));
                    }
                    masked[0].im = 0.0;
                    let done = self
                        .inverse
                        .process_with_scratch(&mut masked, &mut frame, &mut unscratch);
                    done.expect("the plan's lengths");
                    sum.copy_within(HOP.., 0);
                    sum[WINDOW - HOP..].fill(0.0);
                    for ((sum, value), weight) in sum.iter_mut().zip(&frame).zip(&self.window) {
                        *sum += value / WINDOW as f32 * weight;
                    }
                }
                // The first HOP samples have all their windows now.
                let ready = skip.min(HOP)..HOP.min(skip + left);
                skip -= ready.start;
                left -= ready.len();
                let written = |value: f32| (value / OVERLAP * 32767.0) as i16;
                piece.extend(ready.flat_map(|i| [written(sums[0][i]), written(sums[1][i])]));
                if piece.len() >= PIECE || left == 0 {
                    sink(&piece);
                    piece.clear();
                }
            }
        }
        Ok(())
    }

    /// What each model makes of the stretch.
    fn stems(&self, loudness: &[f32], at_once: bool, cancel: &AtomicI32) -> Result<[Vec<f32>; 2], NeuralError> {
        let run = Run::new()?;
        let failed = AtomicBool::new(false);
        let mut stems = [vec![0.0; loudness.len()], vec![0.0; loudness.len()]];
        let mut runs: Vec<_> = [&self.vocals, &self.accompaniment]
            .into_iter()
            .zip(&mut stems)
            .collect();
        let threads = if at_once { 2 } else { 1 };
        let (caller, working) = (std::thread::current(), AtomicI32::new(threads));
        std::thread::scope(|scope| {
            for runs in runs.chunks_mut(2 / threads as usize) {
                let (run, caller, working, failed) = (&run, &caller, &working, &failed);
                scope.spawn(move || {
                    for (model, stem) in runs {
                        if !model.run(run, loudness, stem, &[2, 1, FRAMES as i64, BINS as i64]) {
                            failed.store(true, Ordering::SeqCst);
                        }
                    }
                    working.fetch_sub(1, Ordering::SeqCst);
                    caller.unpark();
                });
            }
            while working.load(Ordering::SeqCst) > 0 {
                if cancel.load(Ordering::Relaxed) != 0 {
                    run.stop();
                    break;
                }
                std::thread::park_timeout(CANCEL_POLL);
            }
        });
        if cancel.load(Ordering::Relaxed) != 0 {
            return Err(NeuralError::Cancelled);
        }
        if failed.load(Ordering::SeqCst) {
            return Err(NeuralError::Failed("Voice Only extraction failed.".to_owned()));
        }
        Ok(stems)
    }
}
