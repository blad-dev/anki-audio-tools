//! Compiles RNNoise 0.2 as the original's build did (its default configuration, without run-time CPU detection) and
//! links the static LiteRT that DPDFNet runs on. third_party/build_rnnoise.sh and build_litert.sh make what this needs;
//! SNAPPY_NEURAL_DIR overrides their folder (default: third_party/build/<arch>-<os>).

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
    let target_os = env::var("CARGO_CFG_TARGET_OS").unwrap();
    let build = env::var("SNAPPY_NEURAL_DIR").map(PathBuf::from).unwrap_or_else(|_| {
        let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap();
        let os = if target_os == "macos" {
            "darwin"
        } else {
            target_os.as_str()
        };
        PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap()).join(format!("../../third_party/build/{arch}-{os}"))
    });
    println!("cargo:rerun-if-env-changed=SNAPPY_NEURAL_DIR");

    let (litert, model) = (build.join("litert"), build.join("dpdfnet4.tflite"));
    assert!(
        litert.join("lib/liblitert_c.a").exists() && model.exists(),
        "LiteRT not found in {}; run scripts/dev.py build-litert",
        litert.display()
    );
    println!("cargo:rerun-if-changed={}", litert.join("lib/liblitert_c.a").display());
    println!("cargo:rustc-env=SNAPPY_DPDFNET_MODEL={}", model.display());
    println!("cargo:rustc-link-search=native={}", litert.join("lib").display());
    println!("cargo:rustc-link-lib=static=litert_c");
    println!(
        "cargo:rustc-link-lib={}",
        if target_os == "macos" { "c++" } else { "stdc++" }
    );

    let dir = build.join("rnnoise");
    let source = dir.join("src");
    assert!(
        source.join("os_support.h").exists(),
        "RNNoise not found in {}; run scripts/dev.py build-rnnoise",
        dir.display()
    );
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
