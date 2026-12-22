//! render_from() makes the same file from bytes that arrive piece by piece as render() makes from a file.

use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicI32;

use snappy_media::{render, render_from, MediaError, RenderSpec};

fn speech() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../neural/tests/goldens/deep_filter_in.wav")
}

fn spec<'a>(input: &'a Path, output: &'a Path, encoder: &'a str) -> RenderSpec<'a> {
    RenderSpec {
        input,
        output,
        filters: "anull",
        encoder,
        muxer: None,
        bit_rate: Some(128_000),
        q: None,
        sample_rate: Some(48_000),
        channels: Some(1),
        compression_level: None,
    }
}

#[test]
fn audio_that_arrives_in_pieces_is_encoded_as_a_file_is() {
    let dir = std::env::temp_dir().join(format!("snappy-render-from-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let input = speech();
    for (extension, encoder) in [("mp3", "libmp3lame"), ("wav", "pcm_s16le"), ("m4a", "aac")] {
        let (whole, pieces) = (
            dir.join(format!("whole.{extension}")),
            dir.join(format!("pieces.{extension}")),
        );
        render(&spec(&input, &whole, encoder), &AtomicI32::new(0)).unwrap();

        let mut bytes = std::fs::read(&input).unwrap();
        let data = bytes.windows(4).position(|w| w == b"data").unwrap();
        bytes[4..8].fill(0xff); // a length nobody knows yet
        bytes[data + 4..data + 8].fill(0xff);
        let mut rest = bytes.as_slice();
        let mut reader = |buf: &mut [u8]| {
            let count = rest.len().min(buf.len()).min(961); // odd, so pieces end inside a sample
            buf[..count].copy_from_slice(&rest[..count]);
            rest = &rest[count..];
            Some(count)
        };
        let name = Path::new("made-meanwhile.wav");
        render_from(&spec(name, &pieces, encoder), &mut reader, &AtomicI32::new(0)).unwrap();
        assert!(
            std::fs::read(&whole).unwrap() == std::fs::read(&pieces).unwrap(),
            "{extension} differs"
        );
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn a_reader_can_stop_the_job() {
    let output = std::env::temp_dir().join(format!("snappy-render-stop-{}.mp3", std::process::id()));
    let result = render_from(
        &spec(Path::new("x.wav"), &output, "libmp3lame"),
        &mut |_| None,
        &AtomicI32::new(0),
    );
    assert!(matches!(result, Err(MediaError::Cancelled)), "{result:?}");
}
