//! Pure operation planning: filter chains and the output codec policy. No FFmpeg here.

pub mod graph;
mod policy;
mod size_reduction;

pub use policy::{resolve_output_policy, visible_extension, OutputPolicy, SourceMeta};
pub use size_reduction::size_reduction_policy;

/// `atempo` filters for a speed factor, each within atempo's 0.5–2.0 (F-OPS-07).
pub fn atempo_filters(speed: f64) -> Vec<String> {
    let mut remaining = speed;
    let mut filters = Vec::new();
    while remaining > 2.0 {
        filters.push("atempo=2.000".to_owned());
        remaining /= 2.0;
    }
    while remaining < 0.5 {
        filters.push("atempo=0.500".to_owned());
        remaining /= 0.5;
    }
    filters.push(format!("atempo={remaining:.3}"));
    filters
}

/// Python's `math.isclose(a, b)` with the default tolerances.
fn is_close(a: f64, b: f64) -> bool {
    a == b || (a - b).abs() <= 1e-9 * a.abs().max(b.abs())
}

/// The accumulating edit state of a field (F-OPS-05), as far as the standard chain uses it.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Edit {
    pub speed: f64,
    pub volume_db: f64,
}

impl Default for Edit {
    fn default() -> Self {
        Self {
            speed: 1.0,
            volume_db: 0.0,
        }
    }
}

/// The `-filter:a` chain of an edit, as the original's `build_audio_filters(duration_ms, state)`
/// without trims (F-OPS-07): `atrim,asetpts`, then `volume=XdB`, then the `atempo` steps.
pub fn edit_filter_chain(duration_ms: u64, edit: &Edit) -> String {
    let mut filters = vec![
        format!("atrim=start={:.3}:end={:.3}", 0.0, duration_ms as f64 / 1000.0),
        "asetpts=PTS-STARTPTS".to_owned(),
    ];
    if !is_close(edit.volume_db, 0.0) {
        filters.push(format!("volume={:.2}dB", edit.volume_db));
    }
    if !is_close(edit.speed, 1.0) {
        filters.extend(atempo_filters(edit.speed));
    }
    filters.join(",")
}

/// Python's `max(0, round(float("%f" % seconds) * 1000))`: the original's ffprobe duration.
pub fn duration_ms_from_us(duration_us: i64) -> u64 {
    let printed: f64 = format!("{:.6}", duration_us as f64 / 1_000_000.0)
        .parse()
        .unwrap_or(0.0);
    (printed * 1000.0).round_ties_even().max(0.0) as u64
}
