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

/// Python's `max(1, round(seconds * 1000))`: the original's limits for a pause and for speech.
pub fn limit_ms(seconds: f64) -> u64 {
    ms(seconds).max(1)
}

/// The original's silencedetect filter.
pub fn silencedetect_filter(threshold_db: f64, min_silence_ms: u64) -> String {
    let seconds = min_silence_ms.max(1) as f64 / 1000.0;
    format!("silencedetect=noise={}dB:d={seconds:.3}", general(threshold_db))
}

/// Python's `f"{value:g}"`: six significant digits, without zeros at the end.
fn general(value: f64) -> String {
    if value == 0.0 {
        return "0".to_owned();
    }
    let scientific = format!("{value:.5e}");
    let (digits, exponent) = scientific.split_once('e').unwrap();
    let exponent: i32 = exponent.parse().unwrap();
    let short = |text: &str| text.trim_end_matches('0').trim_end_matches('.').to_owned();
    if (-4..6).contains(&exponent) {
        let text = format!("{value:.*}", (5 - exponent) as usize);
        if text.contains('.') {
            short(&text)
        } else {
            text
        }
    } else {
        let sign = if exponent < 0 { '-' } else { '+' };
        format!("{}e{sign}{:02}", short(digits), exponent.abs())
    }
}

/// The number after `name` as the original read it: digits with an optional fraction. An exponent is not read, so
/// FFmpeg's "2.26757e-05" (a silence from the second sample on) counts as 2.26757 s.
fn number_after(line: &str, name: &str) -> Option<f64> {
    let text = line[line.find(name)? + name.len()..].trim_start();
    let (sign, digits) = match text.strip_prefix('-') {
        Some(rest) => (-1.0, rest),
        None => (1.0, text),
    };
    let whole = digits.bytes().take_while(u8::is_ascii_digit).count();
    let fraction = match digits[whole..].strip_prefix('.') {
        Some(rest) => rest.bytes().take_while(u8::is_ascii_digit).count(),
        None => 0,
    };
    let len = if fraction > 0 { whole + 1 + fraction } else { whole };
    digits[..len].parse::<f64>().ok().map(|value| sign * value)
}

/// The silences in what silencedetect printed, for `silences_found`.
pub fn silences_printed(lines: &[String]) -> Vec<(f64, Option<f64>)> {
    let mut found = Vec::new();
    let mut open = None;
    for line in lines {
        if let Some(start) = number_after(line, "silence_start:") {
            open = Some(start);
        } else if let Some(end) = number_after(line, "silence_end:") {
            let start = open
                .take()
                .unwrap_or_else(|| end - number_after(line, "silence_duration:").unwrap_or(0.0));
            found.push((start, Some(end)));
        }
    }
    found.extend(open.map(|start| (start, None)));
    found
}

/// silencedetect's silences in seconds; one the clip ends in has no end.
pub fn silences_found(found: &[(f64, Option<f64>)], duration_ms: u64) -> Vec<Interval> {
    let interval =
        |&(start, end): &(f64, Option<f64>)| Interval::new(ms(start), end.map_or(duration_ms, ms), duration_ms);
    merged(found.iter().map(interval).collect())
}

/// The original's flags for Silero VAD's program: how sure it must be that it hears speech, and the shortest silence and
/// speech in seconds.
pub fn silero_flags(threshold: f64, min_silence_seconds: f64, min_speech_seconds: f64) -> [String; 3] {
    [
        format!("--silero-vad-threshold={}", general(threshold)),
        format!("--silero-vad-min-silence-duration={}", general(min_silence_seconds)),
        format!("--silero-vad-min-speech-duration={}", general(min_speech_seconds)),
    ]
}

/// What that program printed first: its settings.
pub fn silero_settings_printed(
    model: &str,
    threshold: f64,
    min_silence_seconds: f64,
    min_speech_seconds: f64,
) -> String {
    let float = |value: f64| general(f64::from(value as f32));
    format!(
        "VadModelConfig(silero_vad=SileroVadModelConfig(model=\"{model}\", threshold={}, min_silence_duration={}, \
         min_speech_duration={}, max_speech_duration=20, window_size=512, neg_threshold=-1), \
         ten_vad=TenVadModelConfig(model=\"\", threshold=0.5, min_silence_duration=0.5, min_speech_duration=0.25, \
         max_speech_duration=20, window_size=256), sample_rate=16000, num_threads=1, provider=\"cpu\", debug=False)",
        float(threshold),
        float(min_silence_seconds),
        float(min_speech_seconds),
    )
}

/// The speech in the lines Silero VAD's program printed ("0.540 -- 1.342", in seconds).
pub fn speech_found(printed: &[String], duration_ms: u64) -> Vec<Interval> {
    let interval = |line: &String| {
        let (start, end) = line.split_once(" -- ")?;
        Some(Interval::new(
            ms(start.parse().ok()?),
            ms(end.parse().ok()?),
            duration_ms,
        ))
    };
    merged(printed.iter().filter_map(interval).collect())
}

/// The silences around the `speech` found.
pub fn silences_between_speech(speech: &[Interval], duration_ms: u64) -> Vec<Interval> {
    gaps(&merged(speech.to_vec()), duration_ms)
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

/// `kept_so_far` for a detector that has found this `speech` and may still find more after it.
pub fn kept_speech_so_far(speech: &[Interval], min_silence_ms: u64, min_speech_ms: u64) -> Vec<Interval> {
    let mut speech = merged(speech.to_vec());
    // Speech that is too short goes with the silence after it, unless more follows at once.
    while speech.pop_if(|last| last.len_ms() < min_speech_ms.max(1)).is_some() {}
    let end_ms = speech.last().map_or(0, |last| last.end_ms);
    cut_pauses(&gaps(&speech, end_ms), end_ms, min_silence_ms, min_speech_ms).keep
}

/// What of the clip is sure to stay when the detector has heard only its first `heard_ms` and has `found` these silences
/// there: the beginning of `cut_pauses`'s `keep`, whatever comes after. For an encoder that starts early.
pub fn kept_so_far(
    found: &[(f64, Option<f64>)],
    heard_ms: u64,
    min_silence_ms: u64,
    min_speech_ms: u64,
) -> Vec<Interval> {
    const OPEN: u64 = u64::MAX; // a silence without an end yet: whatever follows it is not decided
    let silences = silences_found(found, OPEN);
    // A silence shows only once it has lasted long enough; sound after one stays only if it lasts long enough itself.
    let mut sure = heard_ms.saturating_sub(min_silence_ms);
    if let Some(last) = silences.last() {
        if last.end_ms == OPEN || sure < last.end_ms + min_speech_ms {
            sure = last.end_ms;
        }
    }
    let cut = cut_pauses(&silences, OPEN, min_silence_ms, min_speech_ms).cut;
    let mut keep = gaps(&cut, OPEN);
    keep.iter_mut().for_each(|part| part.end_ms = part.end_ms.min(sure));
    keep.retain(|part| part.start_ms < part.end_ms);
    keep
}

/// `graph` as the script the original gave ffmpeg: one chain a line, FFmpeg's input and output named.
pub fn filter_script(graph: &str) -> String {
    format!("[0:a]{}[out]\n", graph.replace(';', ";\n"))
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
    chains.push(format!("[cat]{}", after_the_cut(edit)));
    chains.join(";")
}

/// The part of the graph behind the cut: the field's volume and speed.
pub fn after_the_cut(edit: &Edit) -> String {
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
    output.join(",")
}
