//! Shorten Pauses: which silences are cut, and the filter graph that cuts them (F-OPS-10). The numbers match the
//! original's planning code to the millisecond (tests/pauses.rs).

use crate::{atempo_filters, Edit};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Interval {
    pub start_ms: u64,
    pub end_ms: u64,
}

impl Interval {
    fn new(start_ms: u64, end_ms: u64, duration_ms: u64) -> Self {
        let start_ms = start_ms.min(duration_ms);
        Self {
            start_ms,
            end_ms: end_ms.min(duration_ms).max(start_ms),
        }
    }

    fn len_ms(self) -> u64 {
        self.end_ms - self.start_ms
    }
}

/// What an edit leaves out and what it keeps, both in order.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PausePlan {
    pub cut: Vec<Interval>,
    pub keep: Vec<Interval>,
}

/// Python's `max(0, round(seconds * 1000))`.
fn ms(seconds: f64) -> u64 {
    (seconds * 1000.0).round_ties_even().max(0.0) as u64
}

/// In order, without empty ones, and with those that touch or overlap joined.
fn merged(mut intervals: Vec<Interval>) -> Vec<Interval> {
    intervals.retain(|i| i.end_ms > i.start_ms);
    intervals.sort_by_key(|i| (i.start_ms, i.end_ms));
    let mut out: Vec<Interval> = Vec::with_capacity(intervals.len());
    for interval in intervals {
        match out.last_mut() {
            Some(last) if interval.start_ms <= last.end_ms => last.end_ms = last.end_ms.max(interval.end_ms),
            _ => out.push(interval),
        }
    }
    out
}

/// The parts of the clip that none of `intervals` (merged) covers.
fn gaps(intervals: &[Interval], duration_ms: u64) -> Vec<Interval> {
    let mut out = Vec::new();
    let mut cursor = 0;
    for interval in intervals {
        if interval.start_ms > cursor {
            out.push(Interval::new(cursor, interval.start_ms, duration_ms));
        }
        cursor = cursor.max(interval.end_ms);
    }
    if cursor < duration_ms {
        out.push(Interval::new(cursor, duration_ms, duration_ms));
    }
    out
}

/// silencedetect's silences in seconds; one the clip ends in has no end.
pub fn silences_found(found: &[(f64, Option<f64>)], duration_ms: u64) -> Vec<Interval> {
    let interval =
        |&(start, end): &(f64, Option<f64>)| Interval::new(ms(start), end.map_or(duration_ms, ms), duration_ms);
    merged(found.iter().map(interval).collect())
}

/// The silences around the speech Silero found, in seconds.
pub fn silences_between_speech(speech: &[(f64, f64)], duration_ms: u64) -> Vec<Interval> {
    let interval = |&(start, end): &(f64, f64)| Interval::new(ms(start), ms(end), duration_ms);
    gaps(&merged(speech.iter().map(interval).collect()), duration_ms)
}

/// Speech shorter than `min_speech_ms` between two silences is cut with them; then a silence shorter than
/// `min_silence_ms` stays. Something is always kept: the first millisecond when all of the clip is silent.
pub fn cut_pauses(silences: &[Interval], duration_ms: u64, min_silence_ms: u64, min_speech_ms: u64) -> PausePlan {
    let mut cut: Vec<Interval> = Vec::with_capacity(silences.len());
    for &silence in silences {
        match cut.last_mut() {
            Some(last) if silence.start_ms - last.end_ms < min_speech_ms.max(1) => last.end_ms = silence.end_ms,
            _ => cut.push(silence),
        }
    }
    cut.retain(|silence| silence.len_ms() >= min_silence_ms.max(1));
    let mut keep = gaps(&cut, duration_ms);
    if keep.is_empty() && duration_ms > 0 {
        keep.push(Interval::new(0, 1, duration_ms));
    }
    PausePlan { cut, keep }
}

/// The filter graph that plays the kept parts one after another, then applies the field's volume and speed (F-OPS-07).
/// One unnamed input and output.
pub fn pause_filter_graph(keep: &[Interval], edit: &Edit) -> String {
    let first = [Interval { start_ms: 0, end_ms: 1 }];
    let keep = if keep.is_empty() { &first[..] } else { keep };
    let s = |ms: u64| ms as f64 / 1000.0;
    let mut chains = Vec::with_capacity(keep.len() + 3);
    if keep.len() > 1 {
        let outputs: String = (0..keep.len()).map(|index| format!("[src{index}]")).collect();
        chains.push(format!("asplit={}{outputs}", keep.len()));
    }
    for (index, part) in keep.iter().enumerate() {
        let source = if keep.len() > 1 {
            format!("[src{index}]")
        } else {
            String::new()
        };
        chains.push(format!(
            "{source}atrim=start={:.3}:end={:.3},asetpts=PTS-STARTPTS[a{index}]",
            s(part.start_ms),
            s(part.end_ms)
        ));
    }
    let inputs: String = (0..keep.len()).map(|index| format!("[a{index}]")).collect();
    chains.push(format!("{inputs}concat=n={}:v=0:a=1[cat]", keep.len()));
    let mut output = Vec::new();
    if edit.volume_db.abs() >= 1e-6 {
        output.push(format!("volume={:.2}dB", edit.volume_db));
    }
    if (edit.speed - 1.0).abs() >= 1e-6 {
        output.extend(atempo_filters(edit.speed));
    }
    if output.is_empty() {
        output.push("anull".to_owned());
    }
    chains.push(format!("[cat]{}", output.join(",")));
    chains.join(";")
}
