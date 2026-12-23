//! Compress Audio's plan, ported from the original's tests/test_audio_size_reduction.py (F-OPS-18).

use snappy_ops::{size_reduction_policy, SourceMeta};
use snappy_protocol::SizeReductionMode::{self, Aggressive, Gentle, Normal};

fn meta(rate: u32, channels: u32, bit_rate: Option<u64>) -> SourceMeta {
    SourceMeta {
        visible_format: Some("mp3".to_owned()),
        codec: Some("mp3".to_owned()),
        sample_rate: Some(rate),
        channels: Some(channels),
        bit_rate,
        bits_per_raw_sample: None,
        sample_fmt: None,
    }
}

/// The mode's own caps, as the popover starts them.
fn preset(mode: SizeReductionMode) -> (u32, u32, u32) {
    match mode {
        Gentle => (96, 44100, 2),
        Normal => (64, 32000, 1),
        Aggressive => (40, 22050, 1),
    }
}

fn plan(source: &SourceMeta, mode: SizeReductionMode, caps: (u32, u32, u32)) -> Result<Vec<String>, String> {
    size_reduction_policy(source, mode, caps.0, caps.1, caps.2).map(|policy| {
        assert_eq!(
            (
                policy.format.as_str(),
                policy.extension.as_str(),
                policy.encoder.as_str()
            ),
            ("mp3", ".mp3", "libmp3lame")
        );
        policy.codec_args
    })
}

#[test]
fn normal_mode_caps_the_source_by_its_profile() {
    let policy = size_reduction_policy(&meta(44100, 2, Some(128_000)), Normal, 64, 32000, 1).unwrap();
    assert_eq!(
        policy.codec_args,
        ["-codec:a", "libmp3lame", "-b:a", "64k", "-ar", "32000", "-ac", "1"]
    );
    assert_eq!(
        (policy.bit_rate, policy.sample_rate, policy.channels, policy.q),
        (Some(64_000), Some(32000), Some(1), None)
    );
}

#[test]
fn the_profile_curve_scales_a_source_bitrate_between_its_floor_and_cap() {
    // gentle: 0.80 × 100 kbps = 80, within 48–96
    assert_eq!(
        plan(&meta(44100, 2, Some(100_000)), Gentle, preset(Gentle)).unwrap()[3],
        "80k"
    );
    // normal: 0.65 × 50 = 32.5 → the 40 kbps floor, but never above the source's 50
    assert_eq!(
        plan(&meta(44100, 2, Some(50_000)), Normal, preset(Normal)).unwrap()[3],
        "40k"
    );
}

#[test]
fn an_unknown_bitrate_takes_the_cap_but_known_values_never_rise() {
    assert_eq!(
        plan(&meta(44100, 2, None), Aggressive, preset(Aggressive)).unwrap(),
        ["-codec:a", "libmp3lame", "-b:a", "40k", "-ar", "22050", "-ac", "1"]
    );
}

#[test]
fn audio_already_compact_for_the_mode_is_refused() {
    let error = plan(&meta(16000, 1, Some(24_000)), Aggressive, preset(Aggressive)).unwrap_err();
    assert_eq!(error, "Audio is already compact for aggressive size reduction.");
}

#[test]
fn explicit_advanced_caps_replace_the_profile_curve() {
    assert_eq!(
        plan(&meta(48000, 2, Some(128_000)), Normal, (80, 44100, 2)).unwrap(),
        ["-codec:a", "libmp3lame", "-b:a", "80k", "-ar", "44100", "-ac", "2"]
    );
}

#[test]
fn advanced_caps_never_raise_a_known_value() {
    let error = plan(&meta(16000, 1, Some(64_000)), Normal, (96, 44100, 2)).unwrap_err();
    assert_eq!(error, "Audio is already compact for normal size reduction.");
}

#[test]
fn caps_outside_the_settings_are_brought_into_them() {
    // 999 kbps → 320, 30000 Hz → the nearest MP3 rate 32000, 5 channels → 2
    assert_eq!(
        plan(&meta(48000, 2, Some(512_000)), Gentle, (999, 30000, 5)).unwrap(),
        ["-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "32000", "-ac", "2"]
    );
    // 1 kbps → 16, 0 channels → 1
    assert_eq!(
        plan(&meta(8000, 2, Some(64_000)), Normal, (1, 8000, 0)).unwrap()[3],
        "16k"
    );
}

#[test]
fn one_value_that_shrinks_is_enough() {
    let caps = (100, 32000, 1);
    assert!(plan(&meta(32000, 1, Some(90_000)), Normal, caps).is_err());
    for source in [
        meta(32000, 1, Some(128_000)),
        meta(44100, 1, Some(90_000)),
        meta(32000, 2, Some(90_000)),
    ] {
        assert!(plan(&source, Normal, caps).is_ok(), "{source:?}");
    }
}

#[test]
fn a_zero_in_the_sources_facts_is_as_good_as_unknown() {
    let unknown = |source: SourceMeta, rate, channels, bit_rate| SourceMeta {
        sample_rate: rate,
        channels,
        bit_rate,
        ..source
    };
    let caps = preset(Normal);
    for (zero, none) in [
        (
            meta(0, 2, Some(128_000)),
            unknown(meta(0, 2, None), None, Some(2), Some(128_000)),
        ),
        (
            meta(44100, 0, Some(128_000)),
            unknown(meta(44100, 0, None), Some(44100), None, Some(128_000)),
        ),
        (meta(44100, 2, Some(0)), meta(44100, 2, None)),
    ] {
        assert_eq!(plan(&zero, Normal, caps), plan(&none, Normal, caps), "{zero:?}");
    }
}
