//! Output policy as the original's audio_output_policy.py resolved it (F-OPS-03, F-OPS-04).

use snappy_ops::{resolve_output_policy, visible_extension, SourceMeta};
use snappy_protocol::OutputFormat;

fn meta(ext: &str, codec: &str, rate: u32, channels: u32, bit_rate: Option<u64>) -> SourceMeta {
    SourceMeta {
        visible_format: Some(ext.to_owned()),
        codec: Some(codec.to_owned()),
        sample_rate: Some(rate),
        channels: Some(channels),
        bit_rate,
        bits_per_raw_sample: None,
        sample_fmt: None,
    }
}

fn args(requested: OutputFormat, source: &SourceMeta) -> (String, Vec<String>) {
    let policy = resolve_output_policy(requested, source);
    (policy.format, policy.codec_args)
}

#[test]
fn mp3_keeps_the_source_bitrate_rate_and_channels() {
    let (format, argv) = args(OutputFormat::Source, &meta("mp3", "mp3", 44100, 1, Some(64000)));
    assert_eq!(format, "mp3");
    assert_eq!(
        argv,
        ["-codec:a", "libmp3lame", "-b:a", "64k", "-ar", "44100", "-ac", "1"]
    );
}

#[test]
fn mp3_without_a_bitrate_uses_quality_four() {
    let (_, argv) = args(OutputFormat::Source, &meta("mp3", "mp3", 48000, 2, None));
    assert_eq!(
        argv,
        ["-codec:a", "libmp3lame", "-q:a", "4", "-ar", "48000", "-ac", "2"]
    );
}

#[test]
fn bitrates_round_half_to_even_like_python() {
    let (_, argv) = args(OutputFormat::Source, &meta("mp3", "mp3", 44100, 1, Some(128_500)));
    assert_eq!(argv[3], "128k");
    let (_, argv) = args(OutputFormat::Source, &meta("mp3", "mp3", 44100, 1, Some(127_500)));
    assert_eq!(argv[3], "128k");
    let (_, argv) = args(OutputFormat::Source, &meta("mp3", "mp3", 44100, 1, Some(300)));
    assert_eq!(argv[3], "1k");
}

#[test]
fn every_preservable_source_format_has_the_originals_codec() {
    let cases: [(&str, &str, &[&str]); 8] = [
        ("m4a", "aac", &["-codec:a", "aac", "-b:a", "192k"]),
        ("aac", "aac", &["-codec:a", "aac", "-b:a", "192k", "-f", "adts"]),
        ("wav", "pcm_s16le", &["-codec:a", "pcm_s16le"]),
        ("flac", "flac", &["-codec:a", "flac", "-compression_level", "5"]),
        ("ogg", "vorbis", &["-codec:a", "libvorbis", "-b:a", "128k"]),
        ("ogg", "opus", &["-codec:a", "libopus", "-b:a", "128k"]),
        ("opus", "opus", &["-codec:a", "libopus", "-b:a", "128k"]),
        ("webm", "opus", &["-codec:a", "libopus", "-b:a", "128k"]),
    ];
    for (ext, codec, expected) in cases {
        let rate = if codec == "opus" { 48000 } else { 22050 }; // Opus decodes at 48 kHz, whatever was recorded
        let (format, argv) = args(OutputFormat::Source, &meta(ext, codec, rate, 1, None));
        assert_eq!(format, ext);
        let mut want: Vec<String> = expected.iter().map(|s| (*s).to_owned()).collect();
        want.extend(["-ar", &rate.to_string(), "-ac", "1"].map(String::from));
        assert_eq!(argv, want, "{ext}/{codec}");
    }
}

#[test]
fn vorbis_in_oga_and_webm_stays_vorbis() {
    // C7: the original asked libopus for the Vorbis source's rate (e.g. 44.1 kHz), which Opus
    // cannot encode, so these files could not be edited. Like .ogg, a Vorbis source keeps Vorbis.
    for ext in ["oga", "webm"] {
        let (format, argv) = args(OutputFormat::Source, &meta(ext, "vorbis", 44100, 2, None));
        assert_eq!(format, ext);
        assert_eq!(
            argv,
            ["-codec:a", "libvorbis", "-b:a", "128k", "-ar", "44100", "-ac", "2"],
            "{ext}"
        );
        let (_, argv) = args(OutputFormat::Source, &meta(ext, "opus", 48000, 2, None));
        assert_eq!(argv[1], "libopus", "{ext}");
    }
}

#[test]
fn high_bit_depth_wav_stays_24_bit() {
    let mut source = meta("wav", "pcm_s24le", 48000, 2, None);
    source.bits_per_raw_sample = Some(24);
    assert_eq!(args(OutputFormat::Source, &source).1[1], "pcm_s24le");
    let mut source = meta("wav", "pcm_s32le", 48000, 2, None);
    source.sample_fmt = Some("s32".into());
    assert_eq!(args(OutputFormat::Source, &source).1[1], "pcm_s24le");
}

#[test]
fn other_sources_and_explicit_targets() {
    let (format, argv) = args(OutputFormat::Source, &meta("mkv", "mp3", 44100, 1, Some(1000)));
    assert_eq!((format.as_str(), argv[1].as_str()), ("mp3", "libmp3lame"));
    let (format, argv) = args(OutputFormat::Wav, &meta("mp3", "mp3", 44100, 1, Some(64000)));
    assert_eq!(format, "wav");
    assert_eq!(argv, ["-codec:a", "pcm_s16le", "-ar", "44100", "-ac", "1"]);
    let policy = resolve_output_policy(OutputFormat::M4a, &meta("mp3", "mp3", 44100, 1, None));
    assert_eq!((policy.extension.as_str(), policy.encoder.as_str()), (".m4a", "aac"));
}

#[test]
fn policy_carries_the_encoder_settings_for_the_engine() {
    let policy = resolve_output_policy(OutputFormat::Source, &meta("aac", "aac", 44100, 2, Some(96000)));
    assert_eq!(policy.encoder, "aac");
    assert_eq!(policy.bit_rate, Some(96000));
    assert_eq!(policy.muxer.as_deref(), Some("adts"));
    assert_eq!((policy.sample_rate, policy.channels), (Some(44100), Some(2)));
    let policy = resolve_output_policy(OutputFormat::Source, &meta("mp3", "mp3", 44100, 1, None));
    assert_eq!((policy.q, policy.bit_rate), (Some(4), None));
    let policy = resolve_output_policy(OutputFormat::Flac, &meta("mp3", "mp3", 44100, 1, None));
    assert_eq!(policy.compression_level, Some(5));
}

#[test]
fn visible_extension_matches_pythons_path_suffix() {
    assert_eq!(visible_extension("clip.MP3"), Some("mp3".into()));
    assert_eq!(visible_extension("dir.d/clip.mp3. "), Some("mp3".into()));
    assert_eq!(visible_extension("a.tar.ogg"), Some("ogg".into()));
    assert_eq!(visible_extension(".mp3"), None);
    assert_eq!(visible_extension("clip."), None);
    assert_eq!(visible_extension("dir.d/."), None);
    assert_eq!(visible_extension("noext"), None);
    assert_eq!(visible_extension("dir.d/noext"), None);
}

#[test]
fn a_zero_in_the_sources_facts_is_as_good_as_unknown() {
    let zero = meta("mp3", "mp3", 0, 0, Some(0));
    let unknown = SourceMeta {
        sample_rate: None,
        channels: None,
        bit_rate: None,
        ..zero.clone()
    };
    for format in [OutputFormat::Source, OutputFormat::Mp3, OutputFormat::M4a] {
        assert_eq!(args(format, &zero), args(format, &unknown));
    }
}

#[test]
fn a_rate_or_channels_the_encoder_has_not_become_the_next_it_has() {
    let fitted = |format, rate, channels| {
        let policy = resolve_output_policy(format, &meta("flac", "flac", rate, channels, None));
        let after = |name: &str| {
            let at = policy.codec_args.iter().position(|arg| arg == name).unwrap();
            policy.codec_args[at + 1].parse::<u32>().unwrap()
        };
        assert_eq!(
            (policy.sample_rate, policy.channels),
            (Some(after("-ar")), Some(after("-ac")))
        );
        (after("-ar"), after("-ac"))
    };
    assert_eq!(fitted(OutputFormat::Mp3, 96000, 6), (48000, 2));
    assert_eq!(fitted(OutputFormat::Mp3, 37800, 1), (44100, 1));
    assert_eq!(fitted(OutputFormat::Mp3, 6000, 2), (8000, 2));
    assert_eq!(fitted(OutputFormat::M4a, 192000, 6), (96000, 6));
    assert_eq!(fitted(OutputFormat::Flac, 192000, 6), (192000, 6));
    let ogg = resolve_output_policy(OutputFormat::Source, &meta("oga", "flac", 44100, 2, None));
    assert_eq!((ogg.encoder.as_str(), ogg.sample_rate), ("libopus", Some(48000)));
}
