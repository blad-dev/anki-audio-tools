//! The graph's analysis options and postprocessing, as the original computed them
//! (original: prosody_settings.py, prosody_types.py, prosody_praat.py; F-GRA-11).
//! Praat produces the raw series; this turns them into what the graph draws.

use snappy_protocol::GraphSettings;

/// The parameters of Praat's `To Pitch (ac)` and `To Intensity`, and the smoothing window.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct AnalysisOptions {
    pub time_step_s: f64,
    pub pitch_floor_hz: f64,
    pub pitch_ceiling_hz: f64,
    pub max_number_of_candidates: u32,
    pub silence_threshold: f64,
    pub voicing_threshold: f64,
    pub octave_cost: f64,
    pub octave_jump_cost: f64,
    pub voiced_unvoiced_cost: f64,
    pub smooth_window: u32,
}

pub fn analysis_options(settings: &GraphSettings) -> AnalysisOptions {
    let range = settings.voice_range.level();
    let condition = settings.recording_condition.level();
    let smoothness = settings.smoothness.level();
    let lock = settings.voice_lock.level();
    AnalysisOptions {
        time_step_s: smoothness.time_step_s,
        pitch_floor_hz: range.pitch_floor_hz,
        pitch_ceiling_hz: range.pitch_ceiling_hz,
        max_number_of_candidates: 15,
        silence_threshold: condition.silence_threshold,
        voicing_threshold: condition.voicing_threshold,
        octave_cost: lock.octave_cost,
        octave_jump_cost: lock.octave_jump_cost,
        voiced_unvoiced_cost: lock.voiced_unvoiced_cost,
        smooth_window: smoothness.smooth_window,
    }
}

/// The graph's series, one entry per pitch frame, rounded as the original's payload.
#[derive(Debug, Clone, PartialEq)]
pub struct Prosody {
    pub pitch_min_hz: Option<f64>,
    pub pitch_max_hz: Option<f64>,
    pub times_ms: Vec<i64>,
    /// None where unvoiced (the original's `voiced` flag is exactly `pitch != None`).
    pub pitch_hz: Vec<Option<f64>>,
    /// 0..1 between the 5th and 95th percentile of the frames' intensities.
    pub intensity: Vec<f64>,
}

#[derive(Clone, Copy)]
struct Point {
    time_ms: i64,
    pitch_hz: Option<f64>,
    intensity_db: Option<f64>,
}

/// Python's `round(x, digits)`: round half to even on the exact binary value. Rust's
/// fixed-precision formatting rounds the same way, and parsing back gives the nearest double.
pub fn py_round(x: f64, digits: usize) -> f64 {
    format!("{x:.digits$}").parse().expect("a formatted float parses")
}

/// From Praat's pitch frames (0 Hz = unvoiced) and intensity frames (dB), both with their times
/// in seconds: nearest intensity per pitch frame, short dropouts bridged, pitch smoothed,
/// intensity normalized, values rounded.
pub fn prosody(
    pitch_times: &[f64],
    pitch_values: &[f64],
    intensity_times: &[f64],
    intensity_values: &[f64],
    settings: &GraphSettings,
) -> Prosody {
    let points: Vec<Point> = pitch_times
        .iter()
        .zip(pitch_values)
        .map(|(&time_s, &frequency)| Point {
            time_ms: (time_s * 1000.0).round_ties_even() as i64,
            pitch_hz: (frequency > 0.0).then_some(frequency),
            intensity_db: nearest(time_s, intensity_times, intensity_values),
        })
        .collect();
    let connected = connect_short_dropouts(points, i64::from(settings.connect_short_dropouts_ms));
    let points = smooth_pitch(&connected, analysis_options(settings).smooth_window);
    let intensity = normalized_intensity(&points);
    let voiced = || points.iter().filter_map(|p| p.pitch_hz);
    // Python's min/max keep the first of equal values; with floats that is the same number.
    let pitch_min = voiced().reduce(|a, b| if b < a { b } else { a });
    let pitch_max = voiced().reduce(|a, b| if b > a { b } else { a });
    Prosody {
        pitch_min_hz: pitch_min.map(|v| py_round(v, 2)),
        pitch_max_hz: pitch_max.map(|v| py_round(v, 2)),
        times_ms: points.iter().map(|p| p.time_ms).collect(),
        pitch_hz: points.iter().map(|p| p.pitch_hz.map(|v| py_round(v, 2))).collect(),
        intensity: intensity.into_iter().map(|v| py_round(v, 3)).collect(),
    }
}

/// The intensity frame closest in time; the earlier one on a tie (Python's `min` by distance).
/// Praat's frame times ascend, so only the two frames around `time_s` can be closest.
pub(crate) fn nearest(time_s: f64, times: &[f64], values: &[f64]) -> Option<f64> {
    if times.is_empty() || values.is_empty() {
        return None;
    }
    let after = times.partition_point(|&t| t < time_s);
    let index = match (after.checked_sub(1), after < times.len()) {
        (Some(before), true) => {
            if (times[before] - time_s).abs() <= (times[after] - time_s).abs() {
                before
            } else {
                after
            }
        }
        (Some(before), false) => before,
        (None, _) => after,
    };
    values.get(index).copied()
}

/// Unvoiced runs whose voiced neighbours are at most `max_gap_ms` apart get the straight line
/// between them (original: `_connect_short_dropouts`).
fn connect_short_dropouts(mut points: Vec<Point>, max_gap_ms: i64) -> Vec<Point> {
    if max_gap_ms <= 0 || points.len() < 3 {
        return points;
    }
    let mut index = 1;
    while index < points.len() - 1 {
        if points[index].pitch_hz.is_some() {
            index += 1;
            continue;
        }
        let gap_start = index;
        while index < points.len() && points[index].pitch_hz.is_none() {
            index += 1;
        }
        if index >= points.len() {
            continue;
        }
        let (before, after) = (points[gap_start - 1], points[index]);
        let (Some(from), Some(to)) = (before.pitch_hz, after.pitch_hz) else {
            continue;
        };
        if after.time_ms - before.time_ms > max_gap_ms {
            continue;
        }
        let span = (after.time_ms - before.time_ms).max(1) as f64;
        for point in &mut points[gap_start..index] {
            let ratio = (point.time_ms - before.time_ms) as f64 / span;
            point.pitch_hz = Some(from + (to - from) * ratio);
        }
    }
    points
}

/// Each voiced frame becomes the mean of the voiced frames within window/2 on either side,
/// summed in order (original: `_smooth_pitch`).
fn smooth_pitch(points: &[Point], window: u32) -> Vec<Point> {
    if window <= 1 {
        return points.to_vec();
    }
    let radius = (window / 2) as usize;
    let mut result = points.to_vec();
    for (index, point) in points.iter().enumerate() {
        if point.pitch_hz.is_none() {
            continue;
        }
        let nearby = &points[index.saturating_sub(radius)..(index + radius + 1).min(points.len())];
        let (sum, count) = nearby
            .iter()
            .filter_map(|p| p.pitch_hz)
            .fold((0.0, 0u32), |(sum, count), v| (sum + v, count + 1));
        result[index].pitch_hz = Some(sum / f64::from(count));
    }
    result
}

/// original: `normalize_intensity`, with `_percentile`'s linear interpolation.
fn normalized_intensity(points: &[Point]) -> Vec<f64> {
    let mut values: Vec<f64> = points
        .iter()
        .filter_map(|p| p.intensity_db)
        .filter(|v| v.is_finite())
        .collect();
    if values.is_empty() {
        return vec![0.0; points.len()];
    }
    values.sort_by(f64::total_cmp);
    let (low, high) = (percentile(&values, 5), percentile(&values, 95));
    if high <= low {
        return points
            .iter()
            .map(|p| if p.intensity_db.is_some() { 0.5 } else { 0.0 })
            .collect();
    }
    points
        .iter()
        .map(|p| match p.intensity_db {
            Some(v) if v.is_finite() => ((v - low) / (high - low)).clamp(0.0, 1.0),
            _ => 0.0,
        })
        .collect()
}

fn percentile(sorted: &[f64], percentile: usize) -> f64 {
    if sorted.len() == 1 {
        return sorted[0];
    }
    let position = ((sorted.len() - 1) * percentile) as f64 / 100.0;
    let (lower, upper) = (position.floor(), position.ceil());
    if lower == upper {
        return sorted[position as usize];
    }
    let weight = position - lower;
    sorted[lower as usize] * (1.0 - weight) + sorted[upper as usize] * weight
}
