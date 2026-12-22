//! On Windows, the engine's paths are UTF-8 for the C libraries too: without this manifest they would take a file name
//! for one in the system's code page.

fn main() {
    println!("cargo:rerun-if-changed=windows.manifest");
    if std::env::var("CARGO_CFG_TARGET_OS").unwrap() == "windows" {
        let folder = std::env::var("CARGO_MANIFEST_DIR").unwrap();
        println!("cargo:rustc-link-arg-bins=/MANIFEST:EMBED");
        println!("cargo:rustc-link-arg-bins=/MANIFESTINPUT:{folder}/windows.manifest");
    }
}
