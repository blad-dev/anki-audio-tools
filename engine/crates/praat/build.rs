//! Compiles the C ABI shim against Praat's headers and links the static Praat built by
//! third_party/build_praat.sh. SNAPPY_PRAAT_DIR overrides its folder
//! (default: third_party/build/<arch>-<os>/praat).

use std::env;
use std::path::PathBuf;

/// Praat's include folders, as parselmouth 0.4.7's praat/CMakeLists.txt lists them.
const INCLUDES: &[&str] = &[
    "external/clapack",
    "external/gsl",
    "external/glpk",
    "external/mp3",
    "external/flac",
    "external/portaudio",
    "external/espeak",
    "external/vorbis",
    "external/opusfile",
    "kar",
    "melder",
    "sys",
    "dwsys",
    "stat",
    "fon",
    "dwtools",
    "LPC",
    "EEG",
    "gram",
    "FFNet",
    "artsynth",
];

fn main() {
    let manifest = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let target_os = env::var("CARGO_CFG_TARGET_OS").unwrap();
    let dir = env::var("SNAPPY_PRAAT_DIR").map(PathBuf::from).unwrap_or_else(|_| {
        let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap();
        let os = if target_os == "macos" {
            "darwin"
        } else {
            target_os.as_str()
        };
        manifest.join(format!("../../third_party/build/{arch}-{os}/praat"))
    });
    let lib = dir.join("lib");
    let source = dir.join("source");
    assert!(
        lib.join("libpraat.a").exists() || lib.join("praat.lib").exists(),
        "static Praat not found in {}; run scripts/dev.py build-praat",
        dir.display()
    );
    println!("cargo:rerun-if-env-changed=SNAPPY_PRAAT_DIR");
    println!("cargo:rerun-if-changed=csrc/sae_praat.cpp");
    println!("cargo:rerun-if-changed=csrc/sae_praat.h");
    println!("cargo:rerun-if-changed={}", dir.join(".stamp").display());

    let mut build = cc::Build::new();
    build
        .cpp(true)
        .std("c++17")
        .cpp_link_stdlib(None)
        .file("csrc/sae_praat.cpp")
        .include("csrc");
    // System includes: warnings stay on for the shim, not for Praat's own headers.
    let praat = source.join("praat");
    let dirs = INCLUDES
        .iter()
        .map(|dir| praat.join(dir))
        .chain([source.join("extern/fmt/include")]);
    for dir in dirs {
        if target_os == "windows" {
            build.include(dir);
        } else {
            build.flag("-isystem").flag(dir.to_str().expect("UTF-8 path"));
        }
    }
    if target_os == "windows" {
        // parselmouth's options for MSVC; Praat's headers bring many warnings
        for flag in ["/permissive-", "/Zc:inline", "/utf-8", "/EHsc", "/wd4068"] {
            build.flag(flag);
        }
        for name in ["UNICODE", "NOMINMAX", "_CRT_SECURE_NO_WARNINGS"] {
            build.define(name, None);
        }
        build.warnings(false);
    }
    // Praat's public definitions (praat/CMakeLists.txt PRAAT_DEFINITIONS).
    for name in ["NO_GUI", "NO_AUDIO", "NO_GRAPHICS", "NO_NETWORK"] {
        build.define(name, None);
    }
    if target_os != "windows" {
        build.define("UNIX", None).flag("-pthread");
    }
    if target_os == "linux" {
        build.define("linux", None);
    }
    if target_os != "windows" {
        build.flag("-Wall").flag("-Wno-trigraphs");
    }
    build.compile("sae_praat");

    println!("cargo:rustc-link-search=native={}", lib.display());
    println!("cargo:rustc-link-lib=static=praat");
    println!("cargo:rustc-link-lib=static=fmt");
    match target_os.as_str() {
        "linux" => {
            println!("cargo:rustc-link-lib=stdc++");
            println!("cargo:rustc-link-lib=m");
            println!("cargo:rustc-link-lib=pthread");
        }
        "macos" => println!("cargo:rustc-link-lib=c++"),
        // MSVC's C++ library links itself; Praat's windows, never opened here, need these
        _ => {
            for name in ["user32", "gdi32", "comdlg32"] {
                println!("cargo:rustc-link-lib={name}");
            }
        }
    }
}
