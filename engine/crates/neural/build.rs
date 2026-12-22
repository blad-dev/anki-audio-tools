//! Compiles RNNoise 0.2 as the original's build did: its default configuration, without run-time CPU detection.
//! third_party/build_rnnoise.sh unpacks the sources; SNAPPY_RNNOISE_DIR overrides their folder.

use std::env;
use std::path::PathBuf;

const SOURCES: &[&str] = &[
    "denoise",
    "rnn",
    "pitch",
    "kiss_fft",
    "celt_lpc",
    "nnet",
    "nnet_default",
    "parse_lpcnet_weights",
    "rnnoise_data",
    "rnnoise_tables",
];

fn main() {
    let dir = env::var("SNAPPY_RNNOISE_DIR").map(PathBuf::from).unwrap_or_else(|_| {
        let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap();
        let os = match env::var("CARGO_CFG_TARGET_OS").unwrap().as_str() {
            "macos" => "darwin".to_owned(),
            os => os.to_owned(),
        };
        PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap())
            .join(format!("../../third_party/build/{arch}-{os}/rnnoise"))
    });
    let source = dir.join("src");
    assert!(
        source.join("os_support.h").exists(),
        "RNNoise not found in {}; run engine/third_party/build_rnnoise.sh",
        dir.display()
    );
    println!("cargo:rerun-if-env-changed=SNAPPY_RNNOISE_DIR");
    println!("cargo:rerun-if-changed={}", source.join("os_support.h").display());

    cc::Build::new()
        .files(SOURCES.iter().map(|name| source.join(name).with_extension("c")))
        .include(dir.join("include"))
        .include(&source)
        .define("RNNOISE_BUILD", None)
        .define("DISABLE_DEBUG_FLOAT", "1")
        .opt_level(2) // the original's, also for debug builds
        .warnings(false)
        .flag_if_supported("-fvisibility=hidden")
        .compile("rnnoise");
}
