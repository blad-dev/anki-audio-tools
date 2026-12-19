//! Compiles the C shim and links the static FFmpeg built by third_party/build_ffmpeg.sh.
//! SNAPPY_FFMPEG_PREFIX overrides the prefix (default: third_party/build/<arch>-<os>/prefix).

use std::env;
use std::path::PathBuf;

fn main() {
    let manifest = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let prefix = env::var("SNAPPY_FFMPEG_PREFIX").map(PathBuf::from).unwrap_or_else(|_| {
        let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap();
        let os = match env::var("CARGO_CFG_TARGET_OS").unwrap().as_str() {
            "macos" => "darwin".to_owned(),
            other => other.to_owned(),
        };
        manifest.join(format!("../../third_party/build/{arch}-{os}/prefix"))
    });
    let include = prefix.join("include");
    let lib = prefix.join("lib");
    assert!(
        lib.join("libavcodec.a").exists(),
        "static FFmpeg not found in {}; run scripts/dev.py build-ffmpeg",
        prefix.display()
    );
    println!("cargo:rerun-if-env-changed=SNAPPY_FFMPEG_PREFIX");
    println!("cargo:rerun-if-changed=csrc/sae_media.c");
    println!("cargo:rerun-if-changed=csrc/sae_media.h");
    println!("cargo:rerun-if-changed={}", lib.join("libavcodec.a").display());

    cc::Build::new()
        .file("csrc/sae_media.c")
        .include(&include)
        .include("csrc")
        .flag_if_supported("-Wall")
        .flag_if_supported("-Wextra")
        .warnings_into_errors(true)
        .compile("sae_media");

    println!("cargo:rustc-link-search=native={}", lib.display());
    for name in [
        "avformat",
        "avfilter",
        "avcodec",
        "swresample",
        "avutil",
        "mp3lame",
        "vorbisenc",
        "vorbis",
        "opus",
        "ogg",
    ] {
        println!("cargo:rustc-link-lib=static={name}");
    }
    match env::var("CARGO_CFG_TARGET_OS").unwrap().as_str() {
        "linux" => {
            println!("cargo:rustc-link-lib=m");
            println!("cargo:rustc-link-lib=pthread");
        }
        "macos" => {
            for framework in [
                "CoreFoundation",
                "CoreAudio",
                "AudioToolbox",
                "VideoToolbox",
                "Security",
            ] {
                println!("cargo:rustc-link-lib=framework={framework}");
            }
        }
        "windows" => {
            for name in ["bcrypt", "ole32", "user32"] {
                println!("cargo:rustc-link-lib={name}");
            }
        }
        _ => {}
    }
}
