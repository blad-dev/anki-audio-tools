//! Denoise (F-OPS-12..15): the source as the model wants it, the model, then the output format's
//! encoder, in the stages the original ran as separate programs.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::mpsc::{self, Receiver};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::Instant;

use snappy_media::Reader;
use snappy_neural::{rnnoise, DeepFilter, DpdfNet, NeuralError, Silero, SileroSettings, Spleeter, RNNOISE_SAMPLE_RATE};
use snappy_ops::{resolve_output_policy, OutputPolicy, SourceMeta};
use snappy_protocol::{
    DenoiseAlgorithm, ErrorCode, Lane, NeuralModel, OutputFormat, PauseAggressiveness, RenderParams, WarmParams,
};

use crate::jobs::{encode, Failure};

/// The loaded models (RNNoise has nothing to load). Each loads on first use, or ahead of it with `warm`, and stays
/// until `release`.
#[derive(Default)]
pub(crate) struct Models {
    deep_filter: Mutex<DeepFilters>,
    dpdfnet: Arc<Mutex<DpdfNets>>,
    silero: Arc<Mutex<Sileros>>,
    /// Any number of jobs use it at the same time.
    spleeter: Mutex<Option<Arc<Spleeter>>>,
}

/// A job takes a model out while it runs, so jobs at the same time have one each: a click never waits for a long
/// background job. One of each kind stays.
#[derive(Default)]
struct DeepFilters {
    idle: Vec<(bool, DeepFilter)>, // with or without the post-filter
    releases: u32,
}

/// A DPDFNet serves one clip only, so the next one loads when a clip is done.
#[derive(Default)]
struct DpdfNets {
    fresh: Option<DpdfNet>,
    releases: u32,
}

/// One with the settings of the last job.
#[derive(Default)]
struct Sileros {
    idle: Option<Silero>,
    releases: u32,
}

impl Models {
    /// Loading holds the pool: a job that needs the model being warmed waits for it.
    fn take_deep_filter(&self, post_filter: bool) -> Result<(DeepFilter, u32), Failure> {
        let mut pool = self.deep_filter.lock().unwrap();
        let model = match pool.idle.iter().position(|(kind, _)| *kind == post_filter) {
            Some(index) => pool.idle.swap_remove(index).1,
            None => DeepFilter::load(post_filter)?,
        };
        Ok((model, pool.releases))
    }

    fn put_back_deep_filter(&self, post_filter: bool, model: DeepFilter, releases: u32) {
        let mut pool = self.deep_filter.lock().unwrap();
        if pool.releases == releases && pool.idle.iter().all(|(kind, _)| *kind != post_filter) {
            pool.idle.push((post_filter, model));
        }
    }

    fn take_dpdfnet(&self) -> Result<(DpdfNet, u32), Failure> {
        let mut pool = self.dpdfnet.lock().unwrap();
        let model = match pool.fresh.take() {
            Some(model) => model,
            None => DpdfNet::load()?,
        };
        Ok((model, pool.releases))
    }

    /// Loads the next one without making the finished job wait.
    fn renew_dpdfnet(&self, releases: u32) {
        let pool = self.dpdfnet.clone();
        std::thread::spawn(move || {
            let mut pool = pool.lock().unwrap();
            if pool.releases == releases && pool.fresh.is_none() {
                pool.fresh = DpdfNet::load().ok(); // a failure shows when the next job loads it
            }
        });
    }

    /// Silero with these settings, to be used and put back. It loads in the background, if at all.
    pub(crate) fn take_silero(&self, settings: SileroSettings) -> JoinHandle<Result<(Silero, u32), Failure>> {
        let pool = self.silero.clone();
        std::thread::spawn(move || {
            let mut pool = pool.lock().unwrap();
            let model = match pool.idle.take().filter(|model| model.settings() == settings) {
                Some(model) => model,
                None => Silero::load(settings)?,
            };
            Ok((model, pool.releases))
        })
    }

    pub(crate) fn put_back_silero(&self, model: Silero, releases: u32) {
        let mut pool = self.silero.lock().unwrap();
        if pool.releases == releases {
            pool.idle = Some(model);
        }
    }

    fn spleeter(&self) -> Result<Arc<Spleeter>, Failure> {
        let mut loaded = self.spleeter.lock().unwrap();
        let model = match loaded.take() {
            Some(model) => model,
            None => Arc::new(Spleeter::load()?),
        };
        Ok(loaded.insert(model).clone())
    }

    pub(crate) fn warm(&self, p: &WarmParams) -> Result<(), Failure> {
        match p.model {
            NeuralModel::Standard => {
                let mut pool = self.deep_filter.lock().unwrap();
                if pool.idle.iter().all(|(kind, _)| *kind != p.post_filter) {
                    pool.idle.push((p.post_filter, DeepFilter::load(p.post_filter)?));
                }
            }
            NeuralModel::Rnnoise => {}
            NeuralModel::Dpdfnet => {
                let mut pool = self.dpdfnet.lock().unwrap();
                if pool.fresh.is_none() {
                    pool.fresh = Some(DpdfNet::load()?);
                }
            }
            NeuralModel::VoiceOnly => {
                self.spleeter()?;
            }
            NeuralModel::SileroVad => {
                let mut pool = self.silero.lock().unwrap();
                if pool.idle.is_none() {
                    let normal = PauseAggressiveness::Normal.level();
                    pool.idle = Some(Silero::load(SileroSettings {
                        threshold: normal.silero_threshold,
                        min_silence_seconds: normal.silero_min_silence_seconds,
                        min_speech_seconds: normal.silero_min_speech_seconds,
                    })?);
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
        let mut pool = self.dpdfnet.lock().unwrap();
        pool.fresh = None;
        pool.releases += 1;
        let mut pool = self.silero.lock().unwrap();
        pool.idle = None;
        pool.releases += 1;
        *self.spleeter.lock().unwrap() = None;
    }

    pub(crate) fn loaded(&self) -> Vec<NeuralModel> {
        let standard = !self.deep_filter.lock().unwrap().idle.is_empty();
        let dpdfnet = self.dpdfnet.lock().unwrap().fresh.is_some();
        let silero = self.silero.lock().unwrap().idle.is_some();
        let spleeter = self.spleeter.lock().unwrap().is_some();
        let loaded = [
            (standard, NeuralModel::Standard),
            (dpdfnet, NeuralModel::Dpdfnet),
            (spleeter, NeuralModel::VoiceOnly),
            (silero, NeuralModel::SileroVad),
        ];
        loaded.iter().filter(|(is, _)| *is).map(|(_, model)| *model).collect()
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

/// The output format of DeepFilterNet's 16-bit mono result: the original probed that WAV, so it asked lossy encoders for
/// the WAV's own 768 kbit/s. MP3 and AAC take their highest rate then. Vorbis and Opus refuse it, so the original could
/// not denoise Ogg files; they get the codec the source has, at the 128 kbit/s the original used for an unknown rate.
fn deep_filter_policy(p: &RenderParams, source: &SourceMeta, sample_rate: u32) -> OutputPolicy {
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

/// What removes the noise, with its settings.
#[derive(Clone, Copy)]
pub(crate) struct Tool {
    pub(crate) algorithm: DenoiseAlgorithm,
    /// DeepFilterNet's.
    pub(crate) post_filter: bool,
    /// DPDFNet's.
    pub(crate) limit_db: f64,
}

/// The original's command lines, the names of the files between them, and how the result is encoded.
struct Stages {
    rate: u32,
    channels: u16,
    /// Absent for DPDFNet, whose program read the source itself.
    prepare: Option<Vec<String>>,
    command: Vec<String>,
    clean: PathBuf,
    raw: bool, // `clean` is headerless samples
    policy: OutputPolicy,
}

pub(crate) fn argv(args: &[&str]) -> Vec<String> {
    args.iter().map(|&arg| arg.to_owned()).collect()
}

impl Stages {
    fn new(p: &RenderParams, source: &SourceMeta, tool: Tool) -> Self {
        let named = |name: &str| Path::new(&p.output_dir).join(format!("{}_{name}", p.output_stem));
        // The source's own rate, channels and bitrate.
        let kept = || resolve_output_policy(p.format, source);
        let from_source = ["ffmpeg", "-y", "-i", &p.source, "-vn"];
        match tool.algorithm {
            DenoiseAlgorithm::Standard => {
                let noisy = text(&named("input_48k_mono.wav"));
                let prepare = [
                    &from_source[..],
                    &["-codec:a", "pcm_s16le", "-ar", "48000", "-ac", "1", &noisy],
                ]
                .concat();
                let flags: &[&str] = if tool.post_filter { &["-D", "--pf"] } else { &["-D"] };
                Stages {
                    rate: DeepFilter::SAMPLE_RATE,
                    channels: 1,
                    prepare: Some(argv(&prepare)),
                    command: argv(&[&["deep-filter"], flags, &["-o", &p.output_dir, &noisy]].concat()),
                    clean: named("cleaned.wav"),
                    raw: false,
                    policy: deep_filter_policy(p, source, DeepFilter::SAMPLE_RATE),
                }
            }
            DenoiseAlgorithm::Rnnoise => {
                let (noisy, clean) = (text(&named("input_48k_mono.s16le")), named("denoised.s16le"));
                let raw = [
                    "-ac",
                    "1",
                    "-ar",
                    "48000",
                    "-f",
                    "s16le",
                    "-codec:a",
                    "pcm_s16le",
                    &noisy,
                ];
                let command = ["rnnoise-cli", "denoise", "--input", &noisy, "--output", &text(&clean)];
                Stages {
                    rate: RNNOISE_SAMPLE_RATE,
                    channels: 1,
                    prepare: Some(argv(&[&from_source[..], &raw].concat())),
                    command: argv(&command),
                    clean,
                    raw: true,
                    policy: kept(),
                }
            }
            DenoiseAlgorithm::Dpdfnet => {
                let (clean, limit) = (named("denoised.wav"), tool.limit_db.to_string());
                let command = [
                    "dpdfnet",
                    "enhance",
                    "--attn-limit-db",
                    &limit,
                    &p.source,
                    &text(&clean),
                ];
                Stages {
                    rate: DpdfNet::SAMPLE_RATE,
                    channels: 1,
                    prepare: None,
                    command: argv(&command),
                    clean,
                    raw: false,
                    policy: kept(),
                }
            }
            DenoiseAlgorithm::VoiceOnly => {
                let (mixed, clean) = (text(&named("input_44k_stereo.wav")), named("vocals.wav"));
                let stereo = ["-ac", "2", "-ar", "44100", "-codec:a", "pcm_s16le", &mixed];
                let command = [
                    "sherpa-spleeter",
                    "--spleeter-vocals=vocals.fp16.onnx",
                    "--spleeter-accompaniment=accompaniment.fp16.onnx",
                    &format!("--input-wav={mixed}"),
                    &format!("--output-vocals-wav={}", text(&clean)),
                    &format!("--output-accompaniment-wav={}", text(&named("accompaniment.wav"))),
                    "--num-threads=1",
                ];
                Stages {
                    rate: Spleeter::SAMPLE_RATE,
                    channels: 2,
                    prepare: Some(argv(&[&from_source[..], &stereo].concat())),
                    command: argv(&command),
                    clean,
                    raw: false,
                    policy: kept(),
                }
            }
        }
    }

    fn encode_command(&self, output: &Path) -> Vec<String> {
        let rate = self.rate.to_string();
        let raw = ["-f", "s16le", "-ar", &rate, "-ac", "1"];
        let mut command = argv(&["ffmpeg", "-y"]);
        command.extend(argv(if self.raw { &raw } else { &[] }));
        command.extend(argv(&["-i", &text(&self.clean), "-vn"]));
        command.extend(self.policy.codec_args.iter().cloned());
        command.push(text(output));
        command
    }
}

pub(crate) type Sink<'a> = &'a mut dyn FnMut(&[i16]);

pub(crate) fn denoise(
    p: &RenderParams,
    source: &SourceMeta,
    tool: Tool,
    lane: Lane,
    models: &Models,
    cancel: &AtomicI32,
    announce: &dyn Fn(&[String]),
) -> Result<Denoised, Failure> {
    let stages = Stages::new(p, source, tool);
    announce(stages.prepare.as_ref().unwrap_or(&stages.command));
    let prepared = Path::new(&p.output_dir).join(format!("{}_noisy.wav", p.output_stem));
    let form = (stages.rate, stages.channels);
    let source = Path::new(&p.source);
    let samples = || {
        let samples = prepare(source, &prepared, form, cancel)?;
        announce(&stages.command);
        Ok::<_, Failure>(samples)
    };

    let policy = &stages.policy;
    let output = Path::new(&p.output_dir).join(format!("{}{}", p.output_stem, policy.extension));
    let encoding = || announce(&stages.encode_command(&output));
    let encoder = |reader: &mut Reader<'_>| encode(&stages.clean, Some(reader), &output, "anull", policy, cancel);
    let model_ms = match tool.algorithm {
        DenoiseAlgorithm::Standard => {
            let noisy = samples()?;
            let (model, releases) = models.take_deep_filter(tool.post_filter)?;
            let clean = |sink: Sink<'_>| {
                let result = model.clean(&noisy, cancel, sink);
                models.put_back_deep_filter(tool.post_filter, model, releases);
                result
            };
            run(form, clean, encoder, &encoding)?
        }
        DenoiseAlgorithm::Rnnoise => {
            let noisy = samples()?;
            run(form, |sink| rnnoise(&noisy, cancel, sink), encoder, &encoding)?
        }
        DenoiseAlgorithm::Dpdfnet => {
            let noisy = prepare_floats(source, &prepared, cancel)?;
            let (model, releases) = models.take_dpdfnet()?;
            let clean = |sink: Sink<'_>| model.clean(&noisy, tool.limit_db, cancel, sink);
            let result = run(form, clean, encoder, &encoding);
            models.renew_dpdfnet(releases);
            result?
        }
        DenoiseAlgorithm::VoiceOnly => {
            let mixed = samples()?;
            let model = models.spleeter()?;
            let at_once = lane == Lane::Interactive; // several files at once are enough in the background
            let separate = |sink: Sink<'_>| model.separate(&mixed, at_once, cancel, sink);
            run(form, separate, encoder, &encoding)?
        }
    };
    Ok(Denoised {
        output,
        format: stages.policy.format,
        command: stages.command,
        model_ms,
    })
}

/// Gives `sink` the sound a pause detector hears, cleaned with DPDFNet as its program did, at `DpdfNet::SAMPLE_RATE`;
/// returns the model's time. `scratch` is a file it may use.
pub(crate) fn clean_for_detection(
    source: &Path,
    scratch: &Path,
    limit_db: f64,
    models: &Models,
    cancel: &AtomicI32,
    sink: Sink<'_>,
) -> Result<f64, Failure> {
    let noisy = prepare_floats(source, scratch, cancel)?;
    let (model, releases) = models.take_dpdfnet()?;
    let started = Instant::now();
    let result = model.clean(&noisy, limit_db, cancel, sink);
    let model_ms = started.elapsed().as_secs_f64() * 1000.0;
    models.renew_dpdfnet(releases);
    result?;
    Ok(model_ms)
}

/// The source as the models want it, 16 bits and the channels in turn. It passes through a WAV at `file`, as in the
/// original.
fn prepare(source: &Path, file: &Path, (rate, channels): (u32, u16), cancel: &AtomicI32) -> Result<Vec<i16>, Failure> {
    let file = Prepared(file.to_owned());
    write_wav(source, &file.0, (rate, channels, None), "anull", cancel)?;
    let unreadable = || Failure::new(ErrorCode::AudioProcessingFailed, "Could not prepare the audio.");
    let bytes = std::fs::read(&file.0).map_err(|_| unreadable())?;
    let samples = wav_data(&bytes).ok_or_else(unreadable)?;
    Ok(samples
        .as_chunks::<2>()
        .0
        .iter()
        .map(|s| i16::from_le_bytes(*s))
        .collect())
}

/// The source as DPDFNet wants it: one channel of floats.
///
/// Its program asked ffmpeg for floats, and ffmpeg mixes channels down to floats without lowering their level: a stereo
/// clip with the same sound on both sides comes out 3 dB louder and may go over full scale (the encoder's way back to
/// stereo takes the 3 dB off again). So the mix happens in floats here too, and the 24-bit file has room for it.
fn prepare_floats(source: &Path, file: &Path, cancel: &AtomicI32) -> Result<Vec<f32>, Failure> {
    let rate = DpdfNet::SAMPLE_RATE;
    let mix = format!("aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=mono,volume=0.125");
    let file = Prepared(file.to_owned());
    write_wav(source, &file.0, (rate, 1, Some(24)), &mix, cancel)?;
    let samples = snappy_media::decode(&file.0, cancel)?.channels.swap_remove(0);
    Ok(samples.iter().map(|s| (s * 8.0) as f32).collect())
}

fn write_wav(
    source: &Path,
    file: &Path,
    (rate, channels, bits): (u32, u16, Option<u32>),
    filters: &str,
    cancel: &AtomicI32,
) -> Result<(), Failure> {
    let wav = SourceMeta {
        sample_rate: Some(rate),
        channels: Some(channels.into()),
        bits_per_raw_sample: bits,
        ..SourceMeta::default()
    };
    let policy = resolve_output_policy(OutputFormat::Wav, &wav);
    encode(source, None, file, filters, &policy, cancel)
}

/// The samples in a WAV file: its chunk "data".
fn wav_data(bytes: &[u8]) -> Option<&[u8]> {
    let mut rest = bytes.get(12..)?;
    loop {
        let (name, size) = (rest.get(..4)?, rest.get(4..8)?);
        let size = u32::from_le_bytes(size.try_into().ok()?) as usize;
        let chunk = &rest[8..];
        if name == b"data" {
            return Some(&chunk[..size.min(chunk.len())]);
        }
        rest = chunk.get(size + size % 2..)?;
    }
}

/// Encodes the model's sound while the model makes it, so that the encoder's time is not added to the model's (P4).
/// Calls `encoding` when only the encoder is left; returns the model's time.
fn run(
    (rate, channels): (u32, u16),
    model: impl FnOnce(Sink<'_>) -> Result<(), NeuralError>,
    encoder: impl FnOnce(&mut Reader<'_>) -> Result<(), Failure> + Send,
    encoding: &dyn Fn(),
) -> Result<f64, Failure> {
    let (pieces, queue) = mpsc::channel::<Vec<u8>>();
    let _ = pieces.send(wav_header(rate, channels, None));
    let failed = AtomicBool::new(false);
    let mut read = pieces_reader(queue, &failed);
    let (cleaned, model_ms, encoded) = std::thread::scope(|scope| {
        let encoder = scope.spawn(move || encoder(&mut read));
        let started = Instant::now();
        let result = model(&mut |piece| {
            let _ = pieces.send(piece.iter().flat_map(|s| s.to_le_bytes()).collect());
        });
        let model_ms = started.elapsed().as_secs_f64() * 1000.0;
        failed.store(result.is_err(), Ordering::SeqCst);
        drop(pieces);
        encoding();
        (result, model_ms, encoder.join().expect("encoder thread"))
    });
    cleaned?;
    encoded?;
    Ok(model_ms)
}

/// Reads the pieces one after the other, waiting for each; stops the encoder when the model `failed`.
pub(crate) fn pieces_reader(
    queue: Receiver<Vec<u8>>,
    failed: &AtomicBool,
) -> impl FnMut(&mut [u8]) -> Option<usize> + Send + '_ {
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

pub(crate) fn text(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

/// A 16-bit mono WAV.
pub(crate) fn wav(sample_rate: u32, samples: &[i16]) -> Vec<u8> {
    let mut bytes = wav_header(sample_rate, 1, Some(samples.len() as u32 * 2));
    bytes.extend(samples.iter().flat_map(|s| s.to_le_bytes()));
    bytes
}

/// The header of a 16-bit WAV; without the length of its samples, as ffmpeg writes it to a pipe.
pub(crate) fn wav_header(sample_rate: u32, channels: u16, data_bytes: Option<u32>) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(44);
    bytes.extend(b"RIFF");
    bytes.extend(data_bytes.map_or(u32::MAX, |data| 36 + data).to_le_bytes());
    bytes.extend(b"WAVEfmt ");
    bytes.extend(16u32.to_le_bytes());
    bytes.extend(1u16.to_le_bytes()); // PCM
    bytes.extend(channels.to_le_bytes());
    bytes.extend(sample_rate.to_le_bytes());
    bytes.extend((sample_rate * u32::from(channels) * 2).to_le_bytes());
    bytes.extend((channels * 2).to_le_bytes());
    bytes.extend(16u16.to_le_bytes());
    bytes.extend(b"data");
    bytes.extend(data_bytes.unwrap_or(u32::MAX).to_le_bytes());
    bytes
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_prepared_wav_has_the_bits_it_was_asked_for() {
        let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../tests/e2e/fixtures/audio/forvo_Vertrag.ogg");
        for (bits, want) in [(None, 16), (Some(24), 24)] {
            let file = Prepared(std::env::temp_dir().join(format!("snappy-bits-{}-{want}.wav", std::process::id())));
            assert!(write_wav(&source, &file.0, (48_000, 1, bits), "anull", &AtomicI32::new(0)).is_ok());
            let wav = std::fs::read(&file.0).unwrap();
            assert_eq!((&wav[12..16], wav[34]), (&b"fmt "[..], want));
        }
    }
}
