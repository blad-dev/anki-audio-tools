//! A damaged media file is probed and decoded, or refused, never a crash. The first byte picks the file's extension.
#![no_main]

use std::path::PathBuf;
use std::sync::atomic::AtomicI32;

const EXTENSIONS: [&str; 8] = ["mp3", "wav", "ogg", "opus", "flac", "m4a", "webm", "mp4"];

libfuzzer_sys::fuzz_target!(
    init: snappy_media::quiet_logs(),
    |data: &[u8]| {
        let Some((&first, bytes)) = data.split_first() else { return };
        let extension = EXTENSIONS[usize::from(first) % EXTENSIONS.len()];
        let path: PathBuf = std::env::temp_dir().join(format!("snappy-fuzz-{}.{extension}", std::process::id()));
        std::fs::write(&path, bytes).unwrap();
        let _ = snappy_media::probe(&path);
        let _ = snappy_media::decode(&path, &AtomicI32::new(0));
        std::fs::remove_file(&path).unwrap();
    }
);
