//! The steps of an audio export (F-EXP): what the original's audio_export_rendering.py asked ffmpeg for.

use std::fs::File;
use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicI32;

use snappy_ops::{resolve_output_policy, OutputPolicy, SourceMeta};
use snappy_protocol::{ErrorCode, ExportParams, OutputFormat};

use crate::denoise::wav_header;
use crate::jobs::{encode, Failure};

const SAMPLE_RATE: u32 = 44_100;
const CHANNELS: u16 = 2;
const LOUDNORM: &str = "loudnorm=I=-16:TP=-1.5:LRA=11";

pub fn export(p: &ExportParams, cancel: &AtomicI32) -> Result<(), Failure> {
    match p {
        ExportParams::Entry { source, output } => {
            let source = existing(source)?;
            encode(
                source,
                None,
                Path::new(output),
                LOUDNORM,
                &policy(OutputFormat::Mp3),
                cancel,
            )
        }
        ExportParams::Clip {
            source,
            output,
            normalize,
        } => {
            let policy = OutputPolicy {
                sample_rate: Some(SAMPLE_RATE),
                channels: Some(CHANNELS.into()),
                ..policy(OutputFormat::Wav)
            };
            let filter = if *normalize { LOUDNORM } else { "anull" };
            encode(existing(source)?, None, Path::new(output), filter, &policy, cancel)
        }
        ExportParams::Join {
            clips,
            output,
            silence_seconds,
        } => join(clips, Path::new(output), *silence_seconds, cancel),
    }
}

/// The original's codec arguments for a conversion; the source has no say in them.
fn policy(format: OutputFormat) -> OutputPolicy {
    resolve_output_policy(format, &SourceMeta::default())
}

fn existing(source: &str) -> Result<&Path, Failure> {
    let path = Path::new(source);
    if path.is_file() {
        return Ok(path);
    }
    let message = format!("Audio file not found: {}", path.display());
    Err(Failure::new(ErrorCode::MediaMissing, message))
}

fn join(clips: &[String], output: &Path, silence_seconds: f64, cancel: &AtomicI32) -> Result<(), Failure> {
    let silence = (silence_seconds * 1000.0).round() / 1000.0 * f64::from(SAMPLE_RATE);
    let silence = silence.round() as u64 * u64::from(CHANNELS) * 2;
    let parts = clips.iter().enumerate().flat_map(|(index, clip)| {
        let pause = (index > 0 && silence > 0).then_some(Part::Silence(silence));
        pause.into_iter().chain([Part::Clip(PathBuf::from(clip))])
    });
    let mut parts = parts.collect::<Vec<_>>().into_iter();
    // Without a length, so the whole may be longer than a WAV can say.
    let mut now: Box<dyn Read> = Box::new(io::Cursor::new(wav_header(SAMPLE_RATE, CHANNELS, None)));
    let mut broken = None;
    let mut read = |buf: &mut [u8]| loop {
        let next = match now.read(buf) {
            Ok(0) => match parts.next() {
                None => return Some(0),
                Some(part) => part.open(),
            },
            Ok(count) => return Some(count),
            Err(error) => Err(error),
        };
        match next {
            Ok(part) => now = part,
            Err(error) => {
                broken = Some(error);
                return None;
            }
        }
    };
    let name = Path::new("joined.wav");
    let result = encode(
        name,
        Some(&mut read),
        output,
        "anull",
        &policy(OutputFormat::Mp3),
        cancel,
    );
    match broken {
        Some(error) => Err(Failure::audio(format!("Could not read an exported clip: {error}"))),
        None => result,
    }
}

enum Part {
    Clip(PathBuf),
    Silence(u64),
}

impl Part {
    /// Its samples.
    fn open(self) -> io::Result<Box<dyn Read>> {
        match self {
            Part::Silence(bytes) => Ok(Box::new(io::repeat(0).take(bytes))),
            Part::Clip(path) => {
                let mut file = File::open(path)?;
                file.seek(SeekFrom::Start(12))?; // RIFF, size, WAVE
                loop {
                    let mut chunk = [0; 8];
                    file.read_exact(&mut chunk)?;
                    let size = u32::from_le_bytes([chunk[4], chunk[5], chunk[6], chunk[7]]);
                    if &chunk[..4] == b"data" {
                        return Ok(Box::new(file.take(size.into())));
                    }
                    file.seek(SeekFrom::Current(i64::from(size) + i64::from(size % 2)))?;
                }
            }
        }
    }
}
