//! Pitch Hum (F-OPS-19, F-OPS-20): the clip's pitch and loudness as a hum (original: `audio_pitch_hum.py`).

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI32, Ordering};

use snappy_ops::graph::analysis_options;
use snappy_ops::hum::{hum, hum_of_sine, Frames, HUM_SAMPLE_RATE};
use snappy_ops::{resolve_output_policy, OutputPolicy, SourceMeta};
use snappy_praat::{Series, SineParams};
use snappy_protocol::{ErrorCode, GraphSettings, PitchHumMode, RenderParams};

use crate::analysis::{file_key, intensity_params, pitch_and_intensity, pitch_params, Analyses};
use crate::denoise::{argv, text, wav};
use crate::jobs::{encode, Failure, Probed};

pub(crate) struct Hummed {
    pub(crate) output: PathBuf,
    pub(crate) format: String,
    pub(crate) command: Vec<String>,
}

/// The original probed its own 16-bit WAV, so it asked the encoder for that WAV's 353 kbit/s: MP3 and AAC take their
/// highest rate then. Vorbis and Opus refuse it, so the original could not hum Ogg files; here Vorbis gets its highest
/// rate for this sound, and Opus, which has no 22.05 kHz, the next one it has at the usual 128 kbit/s (SPEC C10).
fn policy_of(p: &RenderParams, source: &SourceMeta) -> OutputPolicy {
    let made = SourceMeta {
        visible_format: source.visible_format.clone(),
        codec: source.codec.clone(),
        sample_rate: Some(HUM_SAMPLE_RATE),
        channels: Some(1),
        bit_rate: Some(u64::from(HUM_SAMPLE_RATE) * 16),
        bits_per_raw_sample: None,
        sample_fmt: Some("s16".to_owned()),
    };
    let policy = resolve_output_policy(p.format, &made);
    let (bit_rate, sample_rate) = match policy.encoder.as_str() {
        "libvorbis" => (Some(80_000), made.sample_rate),
        "libopus" => (None, Some(24_000)),
        _ => return policy,
    };
    let accepted = SourceMeta {
        bit_rate,
        sample_rate,
        ..made
    };
    resolve_output_policy(p.format, &accepted)
}

pub(crate) fn pitch_hum(
    p: &RenderParams,
    mode: PitchHumMode,
    settings: &GraphSettings,
    source: &Probed,
    analyses: &Analyses,
    cancel: &AtomicI32,
    announce: &dyn Fn(&[String]),
) -> Result<Hummed, Failure> {
    let samples = samples_of(p, mode, settings, source, analyses, cancel).map_err(|failure| match failure.code {
        ErrorCode::GraphAnalysisFailed => Failure::audio(failure.message),
        _ => failure,
    })?;
    let policy = policy_of(p, &source.meta);
    let output = Path::new(&p.output_dir).join(format!("{}{}", p.output_stem, policy.extension));
    let name = match mode {
        PitchHumMode::Direct => "pitch_hum.wav",
        PitchHumMode::PitchTier => "pitch_tier.wav",
    };
    let made = Path::new(&p.output_dir).join(name);
    let mut command = argv(&["ffmpeg", "-y", "-i", &text(&made), "-vn"]);
    command.extend(policy.codec_args.iter().cloned());
    command.push(text(&output));
    announce(&command);
    let bytes = wav(HUM_SAMPLE_RATE, &samples);
    let mut rest = bytes.as_slice();
    let mut read = |buf: &mut [u8]| {
        let count = buf.len().min(rest.len());
        buf[..count].copy_from_slice(&rest[..count]);
        rest = &rest[count..];
        Some(count)
    };
    encode(&made, Some(&mut read), &output, "anull", &policy, cancel)?;
    Ok(Hummed {
        output,
        format: policy.format,
        command,
    })
}

fn samples_of(
    p: &RenderParams,
    mode: PitchHumMode,
    settings: &GraphSettings,
    source: &Probed,
    analyses: &Analyses,
    cancel: &AtomicI32,
) -> Result<Vec<i16>, Failure> {
    let check = || match cancel.load(Ordering::SeqCst) {
        0 => Ok(()),
        _ => Err(Failure::new(ErrorCode::Cancelled, "cancelled")),
    };
    let key = file_key(Path::new(&p.source))?;
    let (sound, _) = analyses.sound(&key, source.result.duration_ms, cancel)?;
    check()?;
    let options = analysis_options(settings);
    let frames = |pitch: Series, intensity: Series| {
        let range = (options.pitch_floor_hz, options.pitch_ceiling_hz);
        Frames::from_praat(&pitch.times, &pitch.values, &intensity.times, &intensity.values, range)
    };
    let info = sound.info();
    let duration_s = info.xmax - info.xmin;
    Ok(match mode {
        PitchHumMode::Direct => {
            let (pitch, intensity) = pitch_and_intensity(&sound, &options)?;
            check()?;
            hum(&frames(pitch, intensity), duration_s)
        }
        PitchHumMode::PitchTier => {
            let sine = SineParams {
                time_step: options.time_step_s,
                pitch_floor: options.pitch_floor_hz,
                pitch_ceiling: options.pitch_ceiling_hz,
                sample_rate: f64::from(HUM_SAMPLE_RATE),
            };
            let (pitch, intensity, sine) = sound
                .pitch_ac_intensity_and_sine(&pitch_params(&options), &intensity_params(&options), &sine)
                .map_err(|error| Failure::audio(error.to_string()))?;
            check()?;
            hum_of_sine(&sine, &frames(pitch, intensity), duration_s)
        }
    })
}
