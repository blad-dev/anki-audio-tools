//! Port of the original's `audio_size_reduction.py`: Compress Audio's MP3 settings (F-OPS-18).

use snappy_protocol::SizeReductionMode;

use crate::{OutputPolicy, SourceMeta};

/// The sample rates a cap may take: the MP3 encoder's.
const SAMPLE_RATES: [u32; 9] = [8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000];

/// A mode's loss budget: (max kbps, min kbps, bitrate multiplier, sample-rate cap, channel cap).
fn profile(mode: SizeReductionMode) -> (u32, u32, f64, u32, u32) {
    match mode {
        SizeReductionMode::Gentle => (96, 48, 0.80, 44100, 2),
        SizeReductionMode::Normal => (64, 40, 0.65, 32000, 1),
        SizeReductionMode::Aggressive => (40, 24, 0.50, 22050, 1),
    }
}

fn name(mode: SizeReductionMode) -> &'static str {
    match mode {
        SizeReductionMode::Gentle => "gentle",
        SizeReductionMode::Normal => "normal",
        SizeReductionMode::Aggressive => "aggressive",
    }
}

/// MP3 settings that make the source smaller without raising any value it is known to have.
/// The caps are brought into the settings' ranges first. When no known value would drop, the
/// error is the original's message.
pub fn size_reduction_policy(
    meta: &SourceMeta,
    mode: SizeReductionMode,
    bitrate_kbps: u32,
    sample_rate_hz: u32,
    channels: u32,
) -> Result<OutputPolicy, String> {
    let (max_kbps, min_kbps, multiplier, _, _) = profile(mode);
    let bitrate_cap = bitrate_kbps.clamp(16, 320);
    // Python's min over (distance, candidate): the lower rate wins a tie.
    let rate_cap = *SAMPLE_RATES
        .iter()
        .min_by_key(|candidate| (candidate.abs_diff(sample_rate_hz), **candidate))
        .unwrap_or(&32000);
    let channel_cap = channels.clamp(1, 2);

    let source_kbps = meta
        .bit_rate
        .filter(|rate| *rate > 0)
        .map(|rate| ((rate as f64 / 1000.0).round_ties_even() as u32).max(1));
    let target_kbps = match source_kbps {
        None => bitrate_cap,
        Some(source) => {
            let target = if bitrate_cap == max_kbps {
                // the mode's own cap keeps the profile's curve
                let scaled = (source as f64 * multiplier).round_ties_even() as u32;
                bitrate_cap.min(min_kbps.max(scaled))
            } else {
                bitrate_cap
            };
            source.min(target)
        }
    };
    let source_rate = meta.sample_rate.filter(|rate| *rate > 0);
    let source_channels = meta.channels.filter(|channels| *channels > 0);
    let target_rate = source_rate.map(|rate| rate.min(rate_cap));
    let target_channels = source_channels.map(|count| count.min(channel_cap));

    let reduced = |source: Option<u32>, target: Option<u32>| matches!((source, target), (Some(s), Some(t)) if t < s);
    if !(reduced(source_kbps, Some(target_kbps))
        || reduced(source_rate, target_rate)
        || reduced(source_channels, target_channels))
    {
        return Err(format!("Audio is already compact for {} size reduction.", name(mode)));
    }

    let mut codec_args: Vec<String> = ["-codec:a", "libmp3lame", "-b:a"].map(String::from).to_vec();
    codec_args.push(format!("{target_kbps}k"));
    if let Some(rate) = target_rate {
        codec_args.extend(["-ar".to_owned(), rate.to_string()]);
    }
    if let Some(count) = target_channels {
        codec_args.extend(["-ac".to_owned(), count.to_string()]);
    }
    Ok(OutputPolicy {
        format: "mp3".to_owned(),
        extension: ".mp3".to_owned(),
        codec_args,
        encoder: "libmp3lame".to_owned(),
        bit_rate: Some(u64::from(target_kbps) * 1000),
        q: None,
        sample_rate: target_rate,
        channels: target_channels,
        muxer: None,
        compression_level: None,
    })
}
