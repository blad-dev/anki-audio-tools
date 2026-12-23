//! The graph as an image for a note's field (F-BAT-04): the original's prosody_svg.py, byte for byte.

use std::fmt::Write as _;

use crate::graph::Prosody;

const WIDTH: f64 = 620.0;
const HEIGHT: f64 = 150.0;
const LEFT: f64 = 44.0;
const RIGHT: f64 = 10.0;
const TOP: f64 = 10.0;
const BOTTOM: f64 = 34.0;
const BASE: f64 = HEIGHT - BOTTOM;
const PLOT_WIDTH: f64 = WIDTH - LEFT - RIGHT;
const PLOT_HEIGHT: f64 = HEIGHT - TOP - BOTTOM;
/// The name the original wrote below the plot; the analysis is Praat's here too.
const ANALYZER: &str = "praat-parselmouth";

const STYLE: &str = r##"  <style>
    .aqe-bg { fill: #ffffff; }
    .aqe-intensity { fill: #4f6f8f; opacity: 0.18; stroke: none; }
    .aqe-pitch-path { fill: none; stroke: #1f7a5c; stroke-linecap: round; stroke-linejoin: round; stroke-width: 3; filter: drop-shadow(0 0 1px #8a8f94); }
    .aqe-axis, .aqe-cursor { stroke: #4b5563; stroke-width: 1; opacity: 0.65; }
    .aqe-label { fill: #374151; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 11px; }
    .aqe-meta { fill: #6b7280; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 10px; }
    @media (prefers-color-scheme: dark) {
      .aqe-bg { fill: #1f2329; }
      .aqe-intensity { fill: #93c5fd; opacity: 0.24; }
      .aqe-pitch-path { stroke: #4ade80; filter: drop-shadow(0 0 1px #f8fafc); }
      .aqe-axis, .aqe-cursor { stroke: #cbd5e1; opacity: 0.7; }
      .aqe-label { fill: #e5e7eb; }
      .aqe-meta { fill: #cbd5e1; }
    }
  </style>
"##;

/// The image of `track`, `duration_ms` long, titled after its file `source`.
pub fn graph_svg(track: &Prosody, duration_ms: u64, source: &str) -> String {
    let length = duration_ms as f64;
    let title = escape(&format!("Audio visualization for {source}"));
    let high = track.pitch_max_hz.unwrap_or(500.0).round_ties_even();
    let low = track.pitch_min_hz.unwrap_or(75.0).round_ties_even();
    let axis = ticks(length)
        .into_iter()
        .map(|tick| axis_tick(tick, length))
        .collect::<Vec<_>>()
        .join("\n");
    format!(
        r#"<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{title}">
  <title>{title}</title>
{STYLE}  <rect class="aqe-bg" x="0" y="0" width="{WIDTH}" height="{HEIGHT}" />
  <path class="aqe-intensity" d="{intensity}" />
  <g class="aqe-pitch">
{pitch}
  </g>
  <g class="aqe-labels">
    <text class="aqe-label" x="2" y="{high_y}">{high} Hz</text>
    <text class="aqe-label" x="2" y="{BASE}">{low} Hz</text>
  </g>
  <g class="aqe-x-axis">
{axis}
  </g>
  <line class="aqe-cursor" x1="{LEFT}" x2="{LEFT}" y1="{TOP}" y2="{BASE}" />
  <text class="aqe-meta" x="{LEFT}" y="{meta_y}">{ANALYZER}</text>
</svg>
"#,
        intensity = intensity_path(track, length),
        pitch = pitch_paths(track, length).join("\n"),
        high_y = TOP + 10.0,
        meta_y = HEIGHT - 2.0,
    )
}

/// Python's html.escape.
fn escape(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}

fn x(ms: f64, length: f64) -> f64 {
    if length <= 0.0 {
        return LEFT;
    }
    LEFT + (ms / length).clamp(0.0, 1.0) * PLOT_WIDTH
}

fn intensity_path(track: &Prosody, length: f64) -> String {
    let (Some(first), Some(last), true) = (track.times_ms.first(), track.times_ms.last(), length > 0.0) else {
        return String::new();
    };
    let mut path = format!("M {:.2} {BASE:.2}", x(*first as f64, length));
    for (ms, level) in track.times_ms.iter().zip(&track.intensity) {
        let level = if level.is_finite() { level.clamp(0.0, 1.0) } else { 0.0 };
        let _ = write!(
            path,
            " L {:.2} {:.2}",
            x(*ms as f64, length),
            BASE - level * PLOT_HEIGHT
        );
    }
    let _ = write!(path, " L {:.2} {BASE:.2} Z", x(*last as f64, length));
    path
}

/// A line per voiced stretch of two frames or more.
fn pitch_paths(track: &Prosody, length: f64) -> Vec<String> {
    let y = |hz: f64| match (track.pitch_min_hz, track.pitch_max_hz) {
        (Some(low), Some(high)) if high > low => {
            TOP + (1.0 - ((hz - low) / (high - low)).clamp(0.0, 1.0)) * PLOT_HEIGHT
        }
        _ => BASE,
    };
    let frames: Vec<(i64, Option<f64>)> = track
        .times_ms
        .iter()
        .copied()
        .zip(track.pitch_hz.iter().copied())
        .collect();
    frames
        .split(|(_, hz)| hz.is_none())
        .filter(|stretch| stretch.len() > 1)
        .map(|stretch| {
            let mut path = String::new();
            for (index, (ms, hz)) in stretch.iter().enumerate() {
                let (command, hz) = (if index == 0 { "M" } else { " L" }, hz.unwrap_or_default());
                let _ = write!(path, "{command} {:.2} {:.2}", x(*ms as f64, length), y(hz));
            }
            format!(r#"    <path class="aqe-pitch-path" d="{path}" />"#)
        })
        .collect()
}

/// Start, middle and end; one tick when they are the same.
fn ticks(length: f64) -> Vec<f64> {
    if length <= 0.0 {
        return vec![0.0];
    }
    vec![0.0, length / 2.0, length]
}

fn axis_tick(ms: f64, length: f64) -> String {
    let x = x(ms, length);
    let time = if length > 0.0 && length < 2000.0 {
        format!("{} ms", ms.round_ties_even())
    } else {
        format!("{:.2}s", ms / 1000.0)
    };
    format!(
        r#"    <line class="aqe-axis" x1="{x:.2}" x2="{x:.2}" y1="{BASE}" y2="{}" />
    <text class="aqe-label" text-anchor="middle" x="{x:.2}" y="{}">{time}</text>"#,
        BASE + 4.0,
        HEIGHT - 8.0,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_clip_of_two_seconds_is_marked_in_seconds() {
        assert!(axis_tick(500.0, 1_999.0).contains(">500 ms<"));
        assert!(axis_tick(500.0, 2_000.0).contains(">0.50s<"));
    }
}
