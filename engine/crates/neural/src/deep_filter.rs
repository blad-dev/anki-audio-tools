//! Standard noise removal: what `deep-filter -D [--pf]` 0.5.6 does with a 48 kHz mono 16-bit WAV (F-OPS-12).

use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError, Sender};
use std::sync::Arc;
use std::time::Duration;

use df::tract::{DfParams, DfTract, ReduceMask, RuntimeParams};
use ndarray::{ArrayView2, ArrayViewMut2};

use crate::NeuralError;

const CANCEL_POLL: Duration = Duration::from_millis(5);

enum Reply {
    Clean(Vec<i16>),
    Done(Result<(), NeuralError>),
}

struct Job {
    samples: Vec<i16>,
    cancel: Arc<AtomicI32>,
    reply: Sender<Reply>,
}

/// A loaded model. It cannot leave the thread it was made on, so it has its own, which ends when this is dropped.
pub struct DeepFilter {
    jobs: Sender<Job>,
}

impl DeepFilter {
    pub const SAMPLE_RATE: u32 = 48_000;

    /// Unpacks and prepares the model: ~70 ms, once.
    pub fn load(post_filter: bool) -> Result<Self, NeuralError> {
        let (jobs, queue) = mpsc::channel::<Job>();
        let (ready, loaded) = mpsc::channel();
        std::thread::Builder::new()
            .name("deep-filter".into())
            .spawn(move || {
                // Never run: every clip gets a clone, so no state goes from one clip to the next.
                let pristine = match model(post_filter) {
                    Ok(model) => model,
                    Err(error) => {
                        let _ = ready.send(Err(error));
                        return;
                    }
                };
                let _ = ready.send(Ok(()));
                for job in queue {
                    let done = run(pristine.clone(), &job);
                    let _ = job.reply.send(Reply::Done(done));
                }
            })
            .map_err(failed)?;
        loaded.recv().map_err(failed)??;
        Ok(Self { jobs })
    }

    /// Gives `sink` the cleaned clip piece by piece, as the model makes it. The clip gets 30 ms shorter at its end (the
    /// model's delay is cut from its start). Polls `cancel`.
    pub fn clean(&self, samples: &[i16], cancel: &AtomicI32, sink: &mut dyn FnMut(&[i16])) -> Result<(), NeuralError> {
        let (reply, cleaned) = mpsc::channel();
        let stop = Arc::new(AtomicI32::new(cancel.load(Ordering::Relaxed)));
        let job = Job {
            samples: samples.to_vec(),
            cancel: stop.clone(),
            reply,
        };
        self.jobs.send(job).map_err(failed)?;
        loop {
            match cleaned.recv_timeout(CANCEL_POLL) {
                Ok(Reply::Clean(piece)) => sink(&piece),
                Ok(Reply::Done(result)) => return result,
                Err(RecvTimeoutError::Timeout) => stop.store(cancel.load(Ordering::Relaxed), Ordering::Relaxed),
                Err(error) => return Err(failed(error)),
            }
        }
    }
}

fn model(post_filter: bool) -> Result<DfTract, NeuralError> {
    // The program's defaults, which differ from the library's.
    let params = RuntimeParams::default()
        .with_atten_lim(100.0)
        .with_thresholds(-15.0, 35.0, 35.0)
        .with_mask_reduce(ReduceMask::MAX);
    let params = if post_filter {
        params.with_post_filter(0.02)
    } else {
        params
    };
    DfTract::new(DfParams::default(), &params).map_err(failed)
}

fn run(mut model: DfTract, job: &Job) -> Result<(), NeuralError> {
    let hop = model.hop_size;
    let mut delay = model.fft_size - hop + model.lookahead * hop;
    if job.samples.len() <= delay {
        return Err(NeuralError::TooShort);
    }
    let noisy: Vec<f32> = job
        .samples
        .iter()
        .map(|s| f32::from(*s) / f32::from(i16::MAX))
        .collect();
    let mut clean = vec![0f32; hop];
    let mut hops = noisy.chunks_exact(hop);
    for from in &mut hops {
        if job.cancel.load(Ordering::Relaxed) != 0 {
            return Err(NeuralError::Cancelled);
        }
        let from = ArrayView2::from_shape((1, hop), from).map_err(failed)?;
        let to = ArrayViewMut2::from_shape((1, hop), clean.as_mut_slice()).map_err(failed)?;
        model.process(from, to).map_err(failed)?;
        let skipped = delay.min(hop);
        delay -= skipped;
        let piece = clean[skipped..].iter().map(|s| (s * f32::from(i16::MAX)) as i16);
        let _ = job.reply.send(Reply::Clean(piece.collect()));
    }
    // A last hop that is not whole is not processed: it stays silent.
    let rest = hops.remainder().len().saturating_sub(delay);
    let _ = job.reply.send(Reply::Clean(vec![0; rest]));
    Ok(())
}

fn failed(error: impl std::fmt::Display) -> NeuralError {
    NeuralError::Failed(format!("DeepFilterNet noise removal failed: {error:#}"))
}
