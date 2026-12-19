//! Port of the original's `audio_output_policy.py` and `audio_formats.py`.

use snappy_protocol::OutputFormat;

const PRESERVABLE: [&str; 9] = ["mp3", "m4a", "aac", "wav", "flac", "ogg", "oga", "opus", "webm"];

/// Source stream characteristics, as the original read them with ffprobe.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct SourceMeta {
    /// Extension of the source file name, lower case, without the dot.
    pub visible_format: Option<String>,
    pub codec: Option<String>,
    pub sample_rate: Option<u32>,
    pub channels: Option<u32>,
    pub bit_rate: Option<u64>,
    pub bits_per_raw_sample: Option<u32>,
    pub sample_fmt: Option<String>,
}

/// The concrete output of a render: what the ffmpeg CLI arguments say, and the same
/// settings in the form the engine's encoder needs.
#[derive(Debug, Clone, PartialEq)]
pub struct OutputPolicy {
    pub format: String,
    pub extension: String,
    /// The original's ffmpeg codec arguments, for `ffmpeg_equivalent` (C5).
    pub codec_args: Vec<String>,
    pub encoder: String,
    pub bit_rate: Option<u64>,
    pub q: Option<i32>,
    pub sample_rate: Option<u32>,
    pub channels: Option<u32>,
    pub muxer: Option<String>,
    pub compression_level: Option<i32>,
}

/// Python's `Path(name.rstrip(". \t\r\n\v\f")).suffix[1:].lower()`, or None.
pub fn visible_extension(name: &str) -> Option<String> {
    let trimmed = name.trim_end_matches(['.', ' ', '\t', '\r', '\n', '\x0b', '\x0c']);
    let file = trimmed.rsplit(['/', '\\']).next().unwrap_or("");
    let dot = file.rfind('.')?;
    if dot == 0 || dot + 1 == file.len() {
        return None;
    }
    Some(file[dot + 1..].to_lowercase())
}

pub fn resolve_output_policy(requested: OutputFormat, meta: &SourceMeta) -> OutputPolicy {
    let format = match requested {
        OutputFormat::Mp3 => "mp3",
        OutputFormat::M4a => "m4a",
        OutputFormat::Wav => "wav",
        OutputFormat::Flac => "flac",
        OutputFormat::Source => meta
            .visible_format
            .as_deref()
            .filter(|ext| PRESERVABLE.contains(ext))
            .unwrap_or("mp3"),
    }
    .to_owned();

    let mut policy = OutputPolicy {
        extension: format!(".{format}"),
        format: format.clone(),
        codec_args: Vec::new(),
        encoder: String::new(),
        bit_rate: None,
        q: None,
        sample_rate: meta.sample_rate.filter(|rate| *rate > 0),
        channels: meta.channels.filter(|channels| *channels > 0),
        muxer: None,
        compression_level: None,
    };
    match format.as_str() {
        "m4a" | "aac" => {
            policy.encode("aac");
            policy.bitrate(meta, 192_000);
            if format == "aac" {
                policy.codec_args.extend(["-f".to_owned(), "adts".to_owned()]);
                policy.muxer = Some("adts".to_owned());
            }
        }
        "wav" => {
            let high = meta.bits_per_raw_sample.unwrap_or(0) >= 24
                || matches!(meta.sample_fmt.as_deref(), Some("s32" | "s32p" | "s24"));
            policy.encode(if high { "pcm_s24le" } else { "pcm_s16le" });
        }
        "flac" => {
            policy.encode("flac");
            policy
                .codec_args
                .extend(["-compression_level".to_owned(), "5".to_owned()]);
            policy.compression_level = Some(5);
        }
        "ogg" => {
            policy.encode(if meta.codec.as_deref() == Some("opus") {
                "libopus"
            } else {
                "libvorbis"
            });
            policy.bitrate(meta, 128_000);
        }
        // C7: a Vorbis source keeps Vorbis in .oga and .webm (the original asked libopus for
        // rates Opus cannot encode, such as 44.1 kHz). The opus muxer takes Opus only.
        "oga" | "webm" if meta.codec.as_deref() == Some("vorbis") => {
            policy.encode("libvorbis");
            policy.bitrate(meta, 128_000);
        }
        "oga" | "opus" | "webm" => {
            policy.encode("libopus");
            policy.bitrate(meta, 128_000);
        }
        _ => {
            policy.encode("libmp3lame");
            match meta.bit_rate.filter(|rate| *rate > 0) {
                Some(_) => policy.bitrate(meta, 128_000),
                None => {
                    policy.codec_args.extend(["-q:a".to_owned(), "4".to_owned()]);
                    policy.q = Some(4);
                }
            }
        }
    }
    if let Some(rate) = policy.sample_rate {
        policy.codec_args.extend(["-ar".to_owned(), rate.to_string()]);
    }
    if let Some(channels) = policy.channels {
        policy.codec_args.extend(["-ac".to_owned(), channels.to_string()]);
    }
    policy
}

impl OutputPolicy {
    fn encode(&mut self, encoder: &str) {
        self.encoder = encoder.to_owned();
        self.codec_args.extend(["-codec:a".to_owned(), encoder.to_owned()]);
    }

    /// `-b:a <kbit>k` from the source bitrate (Python's round, half to even), or the fallback.
    fn bitrate(&mut self, meta: &SourceMeta, fallback: u64) {
        let kbit = match meta.bit_rate.filter(|rate| *rate > 0) {
            Some(rate) => ((rate as f64 / 1000.0).round_ties_even() as u64).max(1),
            None => fallback / 1000,
        };
        self.codec_args.extend(["-b:a".to_owned(), format!("{kbit}k")]);
        self.bit_rate = Some(kbit * 1000);
    }
}
