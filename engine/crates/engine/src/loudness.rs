//! Same Loudness (SPEC C17): every clip as loud as Export's "Normalize volume" makes it.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI32, Ordering};

use snappy_ops::loudness::{from_db, same_loudness, Louder, PEAK_DB};
use snappy_ops::{resolve_output_policy, SourceMeta};
use snappy_protocol::{ErrorCode, RenderParams};

use crate::denoise::{argv, text};
use crate::jobs::{encode, Failure};

pub(crate) struct Levelled {
    pub(crate) output: PathBuf,
    pub(crate) format: String,
    pub(crate) command: Vec<String>,
}

pub(crate) fn level(
    p: &RenderParams,
    always: bool,
    source: &SourceMeta,
    cancel: &AtomicI32,
    announce: &dyn Fn(&[String]),
) -> Result<Levelled, Failure> {
    let input = Path::new(&p.source);
    let clip = snappy_media::decode(input, cancel)?;
    let louder = same_loudness(&clip.channels, clip.sample_rate);
    if cancel.load(Ordering::SeqCst) != 0 {
        return Err(Failure::new(ErrorCode::Cancelled, "cancelled"));
    }
    // The command says what happens; the peaks are held back by our own limiter.
    let (filter, samples) = match louder {
        None => return Err(Failure::audio("There is no sound in this audio.")),
        Some(Louder::Already) if always => ("anull".to_owned(), None),
        Some(Louder::Already) => return Err(Failure::unchanged("This audio already has the usual loudness.")),
        Some(Louder::Gain(db)) => (format!("volume={db:.2}dB"), None),
        Some(Louder::Limited(db, samples)) => (
            format!("volume={db:.2}dB,alimiter=limit={:.3}:level=false", from_db(PEAK_DB)),
            Some(samples),
        ),
    };
    drop(clip.channels);
    let policy = resolve_output_policy(p.format, source);
    let output = Path::new(&p.output_dir).join(format!("{}{}", p.output_stem, policy.extension));
    let mut command = argv(&["ffmpeg", "-y", "-i", &p.source, "-vn", "-filter:a", &filter]);
    command.extend(policy.codec_args.iter().cloned());
    command.push(text(&output));
    announce(&command);
    if let Some(samples) = samples {
        let bytes = float_wav(clip.sample_rate, &samples);
        drop(samples);
        let mut rest = bytes.as_slice();
        let mut read = |buf: &mut [u8]| {
            let count = buf.len().min(rest.len());
            buf[..count].copy_from_slice(&rest[..count]);
            rest = &rest[count..];
            Some(count)
        };
        let made = Path::new(&p.output_dir).join("loudness.wav");
        encode(&made, Some(&mut read), &output, "anull", &policy, cancel)?;
    } else {
        encode(input, None, &output, &filter, &policy, cancel)?;
    }
    Ok(Levelled {
        output,
        format: policy.format,
        command,
    })
}

/// A WAV of 32-bit floats: more than any source has.
fn float_wav(sample_rate: u32, channels: &[Vec<f64>]) -> Vec<u8> {
    let (count, length) = (channels.len(), channels.first().map_or(0, Vec::len));
    let frame = count as u32 * 4;
    let data = u32::try_from(length as u64 * u64::from(frame)).unwrap_or(u32::MAX);
    let mut bytes = Vec::with_capacity(44 + length * count * 4);
    bytes.extend(b"RIFF");
    bytes.extend(data.saturating_add(36).to_le_bytes());
    bytes.extend(b"WAVEfmt ");
    bytes.extend(16u32.to_le_bytes());
    bytes.extend(3u16.to_le_bytes()); // IEEE float
    bytes.extend((count as u16).to_le_bytes());
    bytes.extend(sample_rate.to_le_bytes());
    bytes.extend((sample_rate * frame).to_le_bytes());
    bytes.extend((frame as u16).to_le_bytes());
    bytes.extend(32u16.to_le_bytes());
    bytes.extend(b"data");
    bytes.extend(data.to_le_bytes());
    for at in 0..length {
        for channel in channels {
            bytes.extend((channel[at] as f32).to_le_bytes());
        }
    }
    bytes
}
