//! Denoise (F-OPS-12): the source as the model wants it, the model, then the output format's encoder, in the stages the
//! original ran as separate programs.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::mpsc::{self, Receiver};
use std::sync::Mutex;
use std::time::Instant;

use snappy_neural::{DeepFilter, NeuralError};
use snappy_ops::{resolve_output_policy, OutputPolicy, SourceMeta};
use snappy_protocol::{DenoiseAlgorithm, ErrorCode, OutputFormat, RenderParams, WarmParams};

use crate::jobs::{encode, Failure};

/// The loaded models. Each loads on first use, or ahead of it with `warm`, and stays until `release`.
#[derive(Default)]
pub(crate) struct Models {
    deep_filter: Mutex<Pool>,
}

/// A job takes a model out while it runs, so jobs at the same time have one each: a click never waits for a long
/// background job. One of each kind stays.
#[derive(Default)]
struct Pool {
    idle: Vec<(bool, DeepFilter)>, // with or without the post-filter
    releases: u32,
}

impl Models {
    /// Loading holds the pool: a job that needs the model being warmed waits for it.
    fn take(&self, post_filter: bool) -> Result<(DeepFilter, u32), Failure> {
        let mut pool = self.deep_filter.lock().unwrap();
        let model = match pool.idle.iter().position(|(kind, _)| *kind == post_filter) {
            Some(index) => pool.idle.swap_remove(index).1,
            None => DeepFilter::load(post_filter)?,
        };
        Ok((model, pool.releases))
    }

    fn put_back(&self, post_filter: bool, model: DeepFilter, releases: u32) {
        let mut pool = self.deep_filter.lock().unwrap();
        if pool.releases == releases && pool.idle.iter().all(|(kind, _)| *kind != post_filter) {
            pool.idle.push((post_filter, model));
        }
    }

    pub(crate) fn warm(&self, p: &WarmParams) -> Result<(), Failure> {
        match p.algorithm {
            DenoiseAlgorithm::Standard => {
                let mut pool = self.deep_filter.lock().unwrap();
                if pool.idle.iter().all(|(kind, _)| *kind != p.post_filter) {
                    pool.idle.push((p.post_filter, DeepFilter::load(p.post_filter)?));
                }
            }
        }
        Ok(())
    }

    /// A model in use goes when its job ends.
    pub(crate) fn release(&self) {
        let mut pool = self.deep_filter.lock().unwrap();
        pool.idle.clear();
        pool.releases += 1;
    }

    pub(crate) fn loaded(&self) -> Vec<DenoiseAlgorithm> {
        let standard = !self.deep_filter.lock().unwrap().idle.is_empty();
        standard.then_some(DenoiseAlgorithm::Standard).into_iter().collect()
    }
}

impl From<NeuralError> for Failure {
    fn from(error: NeuralError) -> Self {
        let code = match error {
            NeuralError::Cancelled => ErrorCode::Cancelled,
            NeuralError::TooShort | NeuralError::Failed(_) => ErrorCode::AudioProcessingFailed,
        };
        Failure::new(code, error.to_string())
    }
}

/// The file between the first two stages, removed when the job ends in any way.
struct Prepared(PathBuf);

impl Drop for Prepared {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

pub(crate) struct Denoised {
    pub(crate) output: PathBuf,
    pub(crate) format: String,
    /// The original's noise removal command.
    pub(crate) command: Vec<String>,
    pub(crate) model_ms: f64,
}

/// The output format of a model's 16-bit mono result: the original probed that WAV, so it asked lossy encoders for the
/// WAV's own 768 kbit/s. MP3 and AAC take their highest rate then. Vorbis and Opus refuse it, so the original could not
/// denoise Ogg files; they get the codec the source has, at the 128 kbit/s the original used for an unknown rate.
fn policy(p: &RenderParams, source: &SourceMeta, sample_rate: u32) -> OutputPolicy {
    let result = SourceMeta {
        visible_format: source.visible_format.clone(),
        codec: source.codec.clone(),
        sample_rate: Some(sample_rate),
        channels: Some(1),
        bit_rate: Some(u64::from(sample_rate) * 16),
        bits_per_raw_sample: None,
        sample_fmt: Some("s16".to_owned()),
    };
    let policy = resolve_output_policy(p.format, &result);
    if matches!(policy.encoder.as_str(), "libvorbis" | "libopus") {
        let unknown_rate = SourceMeta {
            bit_rate: None,
            ..result
        };
        return resolve_output_policy(p.format, &unknown_rate);
    }
    policy
}

pub(crate) fn denoise(
    p: &RenderParams,
    source: &SourceMeta,
    post_filter: bool,
    models: &Models,
    cancel: &AtomicI32,
    announce: &dyn Fn(&[String]),
) -> Result<Denoised, Failure> {
    let rate = DeepFilter::SAMPLE_RATE;
    let dir = Path::new(&p.output_dir);
    let prepared = Prepared(dir.join(format!("{}_input_48k_mono.wav", p.output_stem)));
    let wav = SourceMeta {
        visible_format: Some("wav".to_owned()),
        sample_rate: Some(rate),
        channels: Some(1),
        ..SourceMeta::default()
    };
    let prepare = resolve_output_policy(OutputFormat::Wav, &wav);
    announce(&stage_command(Path::new(&p.source), &prepared.0, &prepare));
    encode(Path::new(&p.source), None, &prepared.0, "anull", &prepare, cancel)?;
    let noisy = snappy_media::decode(&prepared.0, cancel)?;
    let noisy: Vec<i16> = noisy.channels[0].iter().map(|s| (s * 32768.0) as i16).collect();

    let mut command = vec!["deep-filter".to_owned(), "-D".to_owned()];
    if post_filter {
        command.push("--pf".to_owned());
    }
    command.extend(["-o".to_owned(), p.output_dir.clone(), text(&prepared.0)]);
    announce(&command);
    let policy = policy(p, source, rate);
    let output = dir.join(format!("{}{}", p.output_stem, policy.extension));
    let cleaned = dir.join(format!("{}_cleaned.wav", p.output_stem)); // only a name: the encoder reads it from here
    let (model, releases) = models.take(post_filter)?;

    // The encoder works while the model does, so its time is not added to the model's (P4).
    let (pieces, queue) = mpsc::channel::<Vec<u8>>();
    let _ = pieces.send(wav_header(rate));
    let failed = AtomicBool::new(false);
    let mut read = pieces_reader(queue, &failed);
    let (cleaned_ok, model_ms, encoded) = std::thread::scope(|scope| {
        let encoder = scope.spawn(|| encode(&cleaned, Some(&mut read), &output, "anull", &policy, cancel));
        let started = Instant::now();
        let result = model.clean(&noisy, cancel, &mut |piece| {
            let _ = pieces.send(piece.iter().flat_map(|s| s.to_le_bytes()).collect());
        });
        let model_ms = started.elapsed().as_secs_f64() * 1000.0;
        failed.store(result.is_err(), Ordering::SeqCst);
        drop(pieces);
        announce(&stage_command(&cleaned, &output, &policy));
        (result, model_ms, encoder.join().expect("encoder thread"))
    });
    models.put_back(post_filter, model, releases);
    cleaned_ok?;
    encoded?;
    Ok(Denoised {
        output,
        format: policy.format,
        command,
        model_ms,
    })
}

/// Reads the pieces one after the other, waiting for each; stops the encoder when the model `failed`.
fn pieces_reader(queue: Receiver<Vec<u8>>, failed: &AtomicBool) -> impl FnMut(&mut [u8]) -> Option<usize> + Send + '_ {
    let (mut piece, mut read) = (Vec::new(), 0);
    move |buf| {
        while read == piece.len() {
            match queue.recv() {
                Ok(next) => (piece, read) = (next, 0),
                Err(_) if failed.load(Ordering::SeqCst) => return None,
                Err(_) => return Some(0),
            }
        }
        let count = buf.len().min(piece.len() - read);
        buf[..count].copy_from_slice(&piece[read..read + count]);
        read += count;
        Some(count)
    }
}

fn text(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

fn stage_command(input: &Path, output: &Path, policy: &OutputPolicy) -> Vec<String> {
    let mut argv = vec!["ffmpeg".to_owned(), "-y".to_owned(), "-i".to_owned(), text(input)];
    argv.push("-vn".to_owned());
    argv.extend(policy.codec_args.iter().cloned());
    argv.push(text(output));
    argv
}

/// The header of a 16-bit mono WAV whose length is not known yet, as ffmpeg writes it to a pipe.
fn wav_header(sample_rate: u32) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(44);
    bytes.extend(b"RIFF");
    bytes.extend(u32::MAX.to_le_bytes());
    bytes.extend(b"WAVEfmt ");
    bytes.extend(16u32.to_le_bytes());
    bytes.extend(1u16.to_le_bytes()); // PCM
    bytes.extend(1u16.to_le_bytes()); // mono
    bytes.extend(sample_rate.to_le_bytes());
    bytes.extend((sample_rate * 2).to_le_bytes());
    bytes.extend(2u16.to_le_bytes());
    bytes.extend(16u16.to_le_bytes());
    bytes.extend(b"data");
    bytes.extend(u32::MAX.to_le_bytes());
    bytes
}
