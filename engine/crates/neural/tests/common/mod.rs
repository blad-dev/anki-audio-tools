use std::path::PathBuf;

/// A 16-bit mono WAV's samples; the goldens have the plain 44-byte header or an extensible one.
pub fn samples(name: &str) -> Vec<i16> {
    let here = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    // SNAPPY_PLATFORM_GOLDENS names a folder with those made anew on another platform (make_rnnoise_goldens.sh).
    let path = std::env::var_os("SNAPPY_PLATFORM_GOLDENS")
        .map(|folder| PathBuf::from(folder).join(name))
        .filter(|path| path.exists())
        .unwrap_or_else(|| here.join("tests/goldens").join(name));
    let bytes = std::fs::read(path).unwrap();
    let data = bytes.windows(4).position(|w| w == b"data").unwrap() + 8;
    bytes[data..]
        .as_chunks::<2>()
        .0
        .iter()
        .map(|b| i16::from_le_bytes(*b))
        .collect()
}

#[allow(dead_code)] // the voice detector is compared exactly
pub fn residual_dbfs(a: &[i16], b: &[i16]) -> f64 {
    let sum: f64 = a
        .iter()
        .zip(b)
        .map(|(a, b)| (f64::from(*a) - f64::from(*b)).powi(2))
        .sum();
    20.0 * ((sum / a.len() as f64).sqrt() / 32768.0).max(1e-12).log10()
}
