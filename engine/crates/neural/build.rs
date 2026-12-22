//! Compiles RNNoise 0.2 as the original's build did (its default configuration, without run-time CPU detection) and
//! links the static LiteRT and sherpa-onnx that DPDFNet, Silero VAD and Spleeter run on. third_party/build_rnnoise.sh,
//! build_litert.sh and build_sherpa.sh make what this needs; SNAPPY_NEURAL_DIR overrides their folder (default:
//! third_party/build/<arch>-<os>).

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

    let libraries = [
        ("litert", "litert_c", &[("DPDFNET", "dpdfnet4.tflite")][..]),
        (
            "sherpa",
            "sherpa_c",
            &[
                ("SILERO", "silero_vad.onnx"),
                ("SPLEETER_VOCALS", "spleeter_vocals.onnx"),
                ("SPLEETER_ACCOMPANIMENT", "spleeter_accompaniment.onnx"),
            ],
        ),
    ];
    for (name, library, models) in libraries {
        let folder = build.join(name).join("lib");
        // On Windows they are DLLs beside the engine (third_party/windows/build.sh).
        let windows = target_os == "windows";
        let archive = folder.join(if windows {
            format!("{library}.lib")
        } else {
            format!("lib{library}.a")
        });
        assert!(
            archive.exists() && models.iter().all(|(_, file)| build.join(file).exists()),
            "{name} not found in {}; run scripts/dev.py build-{name}",
            build.display()
        );
        println!("cargo:rerun-if-changed={}", archive.display());
        for (model, file) in models {
            println!("cargo:rustc-env=SNAPPY_{model}_MODEL={}", build.join(file).display());
        }
        println!("cargo:rustc-link-search=native={}", folder.display());
        println!(
            "cargo:rustc-link-lib={}={library}",
            if windows { "dylib" } else { "static" }
        );
    }
    if target_os != "windows" {
        println!(
            "cargo:rustc-link-lib={}",
            if target_os == "macos" { "c++" } else { "stdc++" }
        );
    }
    if target_os == "macos" {
        // onnxruntime logs with NSLog, its date library reads the time zone
        println!("cargo:rustc-link-lib=framework=Foundation");
        println!("cargo:rustc-link-lib=framework=CoreFoundation");
    }

    println!("cargo:rerun-if-changed=src/onnx.c");
    cc::Build::new()
        .file("src/onnx.c")
        .include(build.join("sherpa/include"))
        .compile("snappy_onnx");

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
