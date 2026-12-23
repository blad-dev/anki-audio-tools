//! The `health` method (F-RUN-04): every codec, filter and model, tried out on a short sound made here.

use std::f64::consts::TAU;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI32, Ordering};

use serde_json::json;
use snappy_neural::{Silero, SileroSettings};
use snappy_ops::{edit_filter_chain, resolve_output_policy, Edit, SourceMeta};
use snappy_protocol::{
    AnalyzeParams, DenoiseAlgorithm, ErrorCode, ExportParams, GraphRecordingCondition, GraphSettings, GraphSmoothness,
    GraphVoiceLock, GraphVoiceRange, HealthCheck, HealthResult, Lane, OutputFormat, PauseAggressiveness,
    PauseArtifacts, PauseDetector, PausesStep, RenderParams, Step,
};

use crate::analysis::analyze;
use crate::denoise::wav_header;
use crate::emit_progress;
use crate::export::export;
use crate::jobs::{encode, render, Failure, Shared};

const SAMPLE_RATE: u32 = 44_100;
const PITCH_HZ: f64 = 150.0;
const DURATION_MS: u64 = 2000;
/// Where the sound pauses.
const PAUSE_MS: std::ops::Range<u64> = 800..1400;
/// Encoders and models may add or drop this much.
const TOLERANCE_MS: u64 = 150;

/// What one part is tried out with. The models are its own, so that none stays loaded.
struct Bench<'a> {
    id: u64,
    folder: PathBuf,
    sound: PathBuf,
    shared: Shared,
    cancel: &'a AtomicI32,
}

type Test = fn(&Bench) -> Result<(), Failure>;

pub(crate) fn health(id: u64, cancel: &AtomicI32) -> Result<HealthResult, Failure> {
    let folder = std::env::temp_dir().join(format!("snappy-health-{}-{id}", std::process::id()));
    let _ = fs::remove_dir_all(&folder); // of a process that crashed and had the same numbers
    let bench = Bench {
        id,
        sound: folder.join("sound.wav"),
        folder,
        shared: Shared::default(),
        cancel,
    };
    // Without the sound each part that needs it says why it can't work.
    let _ = fs::create_dir_all(&bench.folder).and_then(|()| fs::write(&bench.sound, sound()));
    let result = run(&bench);
    let _ = fs::remove_dir_all(&bench.folder);
    result
}

fn run(bench: &Bench) -> Result<HealthResult, Failure> {
    let tests: [(&str, Test); 16] = [
        ("MP3", |bench| bench.codec("mp3")),
        ("M4A", |bench| bench.codec("m4a")),
        ("AAC", |bench| bench.codec("aac")),
        ("WAV", |bench| bench.codec("wav")),
        ("FLAC", |bench| bench.codec("flac")),
        ("Ogg", |bench| bench.codec("ogg")),
        ("Opus", |bench| bench.codec("opus")),
        ("WebM", |bench| bench.codec("webm")),
        ("Loudness", |bench| bench.loudness()),
        ("Pitch", |bench| bench.pitch()),
        ("Pauses", |bench| bench.pauses()),
        ("Silero VAD", |bench| bench.silero()),
        ("DeepFilterNet", |bench| bench.denoise(DenoiseAlgorithm::Standard)),
        ("RNNoise", |bench| bench.denoise(DenoiseAlgorithm::Rnnoise)),
        ("DPDFNet", |bench| bench.denoise(DenoiseAlgorithm::Dpdfnet)),
        ("Spleeter", |bench| bench.denoise(DenoiseAlgorithm::VoiceOnly)),
    ];
    let count = tests.len() as f64;
    let mut checks = Vec::new();
    for (index, (name, test)) in tests.iter().enumerate() {
        emit_progress(bench.id, json!({ "fraction": index as f64 / count, "check": name }));
        let result = test(bench);
        if bench.cancel.load(Ordering::SeqCst) != 0 {
            return Err(Failure::new(ErrorCode::Cancelled, "cancelled"));
        }
        checks.push(HealthCheck {
            name: (*name).to_owned(),
            error: result.err().map(|failure| failure.message),
        });
    }
    Ok(HealthResult { checks })
}

impl Bench<'_> {
    /// Speed, volume and the format's encoder, then its decoder.
    fn codec(&self, extension: &str) -> Result<(), Failure> {
        let meta = SourceMeta {
            visible_format: Some(extension.to_owned()),
            sample_rate: Some(48_000), // Opus has no 44.1 kHz
            channels: Some(1),
            ..SourceMeta::default()
        };
        let edit = Edit {
            speed: 1.25,
            volume_db: 3.0,
        };
        let output = self.folder.join(format!("codec.{extension}"));
        let filters = edit_filter_chain(DURATION_MS, &edit);
        let policy = resolve_output_policy(OutputFormat::Source, &meta);
        encode(&self.sound, None, &output, &filters, &policy, self.cancel)?;
        self.expect(&output, DURATION_MS * 4 / 5)
    }

    fn loudness(&self) -> Result<(), Failure> {
        let output = self.folder.join("loudness.wav");
        let clip = ExportParams::Clip {
            source: path_text(&self.sound),
            output: path_text(&output),
            normalize: true,
        };
        export(&clip, self.cancel)?;
        self.expect(&output, DURATION_MS)
    }

    fn pitch(&self) -> Result<(), Failure> {
        let params = AnalyzeParams {
            path: path_text(&self.sound),
            settings: GraphSettings {
                voice_range: GraphVoiceRange::General,
                recording_condition: GraphRecordingCondition::Auto,
                smoothness: GraphSmoothness::Raw,
                voice_lock: GraphVoiceLock::Balanced,
                connect_short_dropouts_ms: 0,
            },
        };
        let found = analyze(&params, self.cancel, &self.shared.probes, &self.shared.analyses)?;
        let mut pitches: Vec<f64> = found.pitch_hz.into_iter().flatten().collect();
        pitches.sort_by(f64::total_cmp);
        match pitches.get(pitches.len() / 2) {
            Some(pitch) if (pitch - PITCH_HZ).abs() < 2.0 => Ok(()),
            Some(pitch) => Err(Failure::audio(format!(
                "found {pitch:.1} Hz instead of {PITCH_HZ:.1} Hz"
            ))),
            None => Err(Failure::audio("found no pitch")),
        }
    }

    fn pauses(&self) -> Result<(), Failure> {
        let step = Step::ShortenPauses(PausesStep {
            detector: PauseDetector::Silencedetect,
            aggressiveness: PauseAggressiveness::Normal,
            threshold: -40.0,
            min_silence_seconds: 0.2,
            min_speech_seconds: 0.1,
            preprocess_denoise: false,
            limit_db: 0.0,
            artifacts: PauseArtifacts {
                dir: path_text(&self.folder.join("pauses")),
                created_at: String::new(),
                config: serde_json::Map::new(),
            },
        });
        let duration_ms = self.render("shortened", step)?;
        if duration_ms + 100 < DURATION_MS {
            return Ok(());
        }
        Err(Failure::audio("did not find the pause"))
    }

    fn silero(&self) -> Result<(), Failure> {
        let settings = SileroSettings {
            threshold: 0.5,
            min_silence_seconds: 0.2,
            min_speech_seconds: 0.1,
        };
        Silero::load(settings)?.speech(&[0; 16_000], self.cancel)?;
        Ok(())
    }

    fn denoise(&self, algorithm: DenoiseAlgorithm) -> Result<(), Failure> {
        let step = Step::Denoise {
            algorithm,
            post_filter: false,
            limit_db: 12.0,
        };
        expect_duration(self.render("denoised", step)?, DURATION_MS)
    }

    /// The length of what `step` makes of the sound.
    fn render(&self, stem: &str, step: Step) -> Result<u64, Failure> {
        let params = RenderParams {
            source: path_text(&self.sound),
            output_dir: path_text(&self.folder),
            output_stem: stem.to_owned(),
            steps: vec![step],
            format: OutputFormat::Wav,
        };
        Ok(render(self.id, Lane::Background, &params, self.cancel, &self.shared)?.duration_ms)
    }

    /// `path` must decode to a sound about this long that is not silent.
    fn expect(&self, path: &Path, duration_ms: u64) -> Result<(), Failure> {
        let pcm = snappy_media::decode(path, self.cancel)?;
        let samples = pcm.channels.first().map(Vec::as_slice).unwrap_or_default();
        expect_duration(
            samples.len() as u64 * 1000 / u64::from(pcm.sample_rate.max(1)),
            duration_ms,
        )?;
        if samples.iter().any(|sample| sample.abs() > 0.05) {
            return Ok(());
        }
        Err(Failure::audio("the result is silent"))
    }
}

fn expect_duration(got_ms: u64, want_ms: u64) -> Result<(), Failure> {
    if got_ms.abs_diff(want_ms) <= TOLERANCE_MS {
        return Ok(());
    }
    let message = format!("the result is {got_ms} ms long instead of {want_ms} ms");
    Err(Failure::audio(message))
}

fn path_text(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

/// A WAV file: a hum with overtones, as a voice has, and a pause in it.
fn sound() -> Vec<u8> {
    let count = DURATION_MS as u32 * SAMPLE_RATE / 1000;
    let mut file = wav_header(SAMPLE_RATE, 1, Some(count * 2));
    for index in 0..count {
        let seconds = f64::from(index) / f64::from(SAMPLE_RATE);
        let loud = !PAUSE_MS.contains(&(u64::from(index) * 1000 / u64::from(SAMPLE_RATE)));
        let tone = |overtone: f64| (TAU * PITCH_HZ * overtone * seconds).sin() / overtone;
        let sample = if loud {
            0.3 * (1..=8).map(f64::from).map(tone).sum::<f64>()
        } else {
            0.0
        };
        file.extend(((sample * f64::from(i16::MAX)) as i16).to_le_bytes());
    }
    file
}
