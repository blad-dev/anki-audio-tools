//! Pitch Hum (F-OPS-19, F-OPS-20): the pitch and loudness Praat found, cleaned up, and the hum made of them (original:
//! `audio_pitch_hum_frames.py`, `audio_pitch_hum_synthesis.py`).

use std::f64::consts::TAU;

use crate::graph::nearest;

/// The hum is made at this rate, with one channel.
pub const HUM_SAMPLE_RATE: u32 = 22_050;
const BASE_AMPLITUDE: f64 = 0.24;
const RAMP_MS: f64 = 15.0;
const HARMONICS: [f64; 3] = [0.72, 0.2, 0.08];
const NASAL_HARMONICS: [f64; 3] = [0.88, 0.09, 0.03];
const NASAL_ONSET_MS: f64 = 70.0;
const NASAL_FADE_IN_MS: f64 = 15.0;
/// Voiced parts with a shorter break between them have one onset.
const NASAL_DROPOUT_MERGE_S: f64 = 0.12;
const SPIKE_RATIO: f64 = 1.8;
const MIN_VOICED_ISLAND_MS: f64 = 30.0;

/// One of Praat's pitch frames.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Frame {
    pub time_s: f64,
    /// None where there is no voice.
    pub pitch_hz: Option<f64>,
    pub intensity_db: Option<f64>,
}

/// The frames of a clip, in the order of their times, without obvious mistakes of the pitch analysis.
#[derive(Debug, Clone, PartialEq)]
pub struct Frames {
    frames: Vec<Frame>,
    /// How loud the hum is in each frame.
    amplitudes: Vec<f64>,
}

impl Frames {
    /// From Praat's series: a frequency of 0 has no voice, and each frame takes the intensity nearest in time.
    pub fn from_praat(
        pitch_times: &[f64],
        frequencies: &[f64],
        intensity_times: &[f64],
        intensities: &[f64],
        (floor_hz, ceiling_hz): (f64, f64),
    ) -> Frames {
        let frames = pitch_times
            .iter()
            .zip(frequencies)
            .map(|(&time_s, &frequency)| Frame {
                time_s,
                pitch_hz: (frequency > 0.0).then_some(frequency),
                intensity_db: nearest(time_s, intensity_times, intensities),
            })
            .collect();
        Frames::clean(frames, (floor_hz, ceiling_hz))
    }

    /// Pitches are brought into the range; octave jumps of one frame and voiced parts under 30 ms lose their pitch.
    pub fn clean(mut frames: Vec<Frame>, (floor_hz, ceiling_hz): (f64, f64)) -> Frames {
        for frame in &mut frames {
            frame.pitch_hz = frame.pitch_hz.map(|hz| hz.clamp(floor_hz, ceiling_hz));
        }
        let frames = without_short_islands(smooth(&without_octave_spikes(&frames)));
        let voiced = frames.iter().filter(|f| f.pitch_hz.is_some());
        let max_intensity_db = voiced.filter_map(|f| f.intensity_db).reduce(f64::max);
        // At most 14 dB below the loudest voiced frame.
        let amplitude = |frame: &Frame| match (frame.intensity_db, max_intensity_db) {
            (Some(db), Some(max)) => BASE_AMPLITUDE * 10f64.powf((db - max) / 20.0).clamp(0.2, 1.0),
            _ => BASE_AMPLITUDE,
        };
        let amplitudes = frames.iter().map(amplitude).collect();
        Frames { frames, amplitudes }
    }

    pub fn as_slice(&self) -> &[Frame] {
        &self.frames
    }

    /// Voiced stretches in seconds, those with a short break between them joined.
    fn voiced_segments(&self, duration_s: f64) -> Vec<(f64, f64)> {
        let mut segments: Vec<(f64, f64)> = Vec::new();
        for (index, frame) in self.frames.iter().enumerate() {
            if frame.pitch_hz.is_none() {
                continue;
            }
            let start = frame.time_s.clamp(0.0, duration_s);
            let next = self.frames.get(index + 1);
            let end = next.map_or(duration_s, |next| next.time_s.clamp(start, duration_s));
            if end <= start {
                continue;
            }
            match segments.last_mut() {
                Some(last) if start - last.1 <= NASAL_DROPOUT_MERGE_S => last.1 = last.1.max(end),
                _ => segments.push((start, end)),
            }
        }
        segments
    }
}

fn ratio(a: f64, b: f64) -> f64 {
    let (a, b) = (a.abs(), b.abs());
    a.max(b) / a.min(b).max(0.000_001)
}

fn without_octave_spikes(frames: &[Frame]) -> Vec<Frame> {
    let mut result = frames.to_vec();
    for (index, around) in frames.windows(3).enumerate() {
        if let (Some(before), Some(current), Some(after)) = (around[0].pitch_hz, around[1].pitch_hz, around[2].pitch_hz)
        {
            let jumps = ratio(current, before) > SPIKE_RATIO && ratio(current, after) > SPIKE_RATIO;
            if jumps && ratio(before, after) <= SPIKE_RATIO {
                result[index + 1].pitch_hz = None;
            }
        }
    }
    result
}

/// The median of each three voiced frames in a row.
fn smooth(frames: &[Frame]) -> Vec<Frame> {
    let mut result = frames.to_vec();
    for (index, around) in frames.windows(3).enumerate() {
        if let (Some(a), Some(b), Some(c)) = (around[0].pitch_hz, around[1].pitch_hz, around[2].pitch_hz) {
            result[index + 1].pitch_hz = Some(a.max(b).min(a.min(b).max(c)));
        }
    }
    result
}

fn without_short_islands(mut frames: Vec<Frame>) -> Vec<Frame> {
    let mut index = 0;
    while index < frames.len() {
        let start = index;
        while index < frames.len() && frames[index].pitch_hz.is_some() {
            index += 1;
        }
        // A voiced part at the clip's start or end may go on outside it.
        if start > 0 && index > start && index < frames.len() {
            let lasts_ms = ((frames[index].time_s - frames[start].time_s) * 1000.0).max(0.0);
            if lasts_ms < MIN_VOICED_ISLAND_MS {
                frames[start..index].iter_mut().for_each(|frame| frame.pitch_hz = None);
            }
        }
        index += 1;
    }
    frames
}

/// Walks through the frames in time, reading the pitch between them.
struct Reading<'a> {
    frames: &'a [Frame],
    amplitudes: &'a [f64],
    index: usize,
}

impl<'a> Reading<'a> {
    fn new(frames: &'a Frames) -> Self {
        Reading {
            frames: &frames.frames,
            amplitudes: &frames.amplitudes,
            index: 0,
        }
    }

    /// The pitch and the hum's loudness at `time_s`, which is not earlier than the last one asked for.
    fn at(&mut self, time_s: f64) -> Option<(f64, f64)> {
        while self
            .frames
            .get(self.index + 1)
            .is_some_and(|next| next.time_s <= time_s)
        {
            self.index += 1;
        }
        let frame = self.frames.get(self.index)?;
        let pitch = frame.pitch_hz?;
        let amplitude = self.amplitudes[self.index];
        let next = self
            .frames
            .get(self.index + 1)
            .filter(|next| next.time_s > frame.time_s);
        let Some((next, next_pitch)) = next.and_then(|next| Some((next, next.pitch_hz?))) else {
            return Some((pitch, amplitude));
        };
        let progress = ((time_s - frame.time_s) / (next.time_s - frame.time_s)).clamp(0.0, 1.0);
        Some((pitch + (next_pitch - pitch) * progress, amplitude))
    }
}

fn samples_of(duration_s: f64) -> usize {
    (duration_s * f64::from(HUM_SAMPLE_RATE)).round_ties_even().max(0.0) as usize
}

fn samples_in(ms: f64) -> f64 {
    (f64::from(HUM_SAMPLE_RATE) * ms / 1000.0).round_ties_even().max(1.0)
}

fn seconds(sample: usize) -> f64 {
    sample as f64 / f64::from(HUM_SAMPLE_RATE)
}

fn advance(phase: f64, pitch_hz: f64) -> f64 {
    (phase + TAU * pitch_hz / f64::from(HUM_SAMPLE_RATE)) % TAU
}

fn voice(phase: f64, harmonics: &[f64; 3]) -> f64 {
    harmonics[0] * phase.sin() + harmonics[1] * (phase * 2.0).sin() + harmonics[2] * (phase * 3.0).sin()
}

/// Follows the frames' loudness without clicks.
struct Envelope {
    level: f64,
    step: f64,
}

impl Envelope {
    fn new() -> Self {
        Envelope {
            level: 0.0,
            step: BASE_AMPLITUDE / samples_in(RAMP_MS),
        }
    }

    fn towards(&mut self, target: f64) -> f64 {
        self.level = if self.level < target {
            target.min(self.level + self.step)
        } else {
            target.max(self.level - self.step)
        };
        self.level
    }
}

/// `direct`: a hum of three harmonics with the frames' pitch and loudness.
pub fn hum(frames: &Frames, duration_s: f64) -> Vec<i16> {
    let mut reading = Reading::new(frames);
    let mut envelope = Envelope::new();
    let mut phase = 0.0;
    let mut last_pitch = None;
    let mut pcm: Vec<i16> = (0..samples_of(duration_s))
        .map(|index| {
            let read = reading.at(seconds(index));
            let level = envelope.towards(read.map_or(0.0, |(_, amplitude)| amplitude));
            last_pitch = read.map(|(pitch, _)| pitch).or(last_pitch);
            match last_pitch {
                Some(pitch) if level > 0.0 => {
                    phase = advance(phase, pitch);
                    to_i16(voice(phase, &HARMONICS) * level)
                }
                _ => 0,
            }
        })
        .collect();
    add_nasal_onsets(&mut pcm, frames, duration_s);
    pcm
}

/// `pitch_tier`: Praat's `sine` of the PitchTier with the frames' loudness.
pub fn hum_of_sine(sine: &[f64], frames: &Frames, duration_s: f64) -> Vec<i16> {
    // A tier without a pitch makes a sine of NaNs, which no comparison finds: silence, as in the original.
    let peak = sine
        .iter()
        .map(|s| s.abs())
        .fold(0.0, |peak, s| if s > peak { s } else { peak });
    let mut reading = Reading::new(frames);
    let mut envelope = Envelope::new();
    let mut pcm: Vec<i16> = (0..samples_of(duration_s))
        .map(|index| {
            let read = reading.at(seconds(index));
            let level = envelope.towards(read.map_or(0.0, |(_, amplitude)| amplitude));
            let sample = if peak > 0.0 {
                sine.get(index).map_or(0.0, |s| s / peak)
            } else {
                0.0
            };
            to_i16(sample * level)
        })
        .collect();
    add_nasal_onsets(&mut pcm, frames, duration_s);
    pcm
}

fn to_i16(sample: f64) -> i16 {
    (sample.clamp(-1.0, 1.0) * 32767.0).round_ties_even() as i16
}

/// Every voiced stretch starts as an "m" of 70 ms that turns into the hum.
fn add_nasal_onsets(pcm: &mut [i16], frames: &Frames, duration_s: f64) {
    let rate = f64::from(HUM_SAMPLE_RATE);
    let (onset, fade_in) = (samples_in(NASAL_ONSET_MS) as usize, samples_in(NASAL_FADE_IN_MS));
    let mut reading = Reading::new(frames);
    for (start_s, end_s) in frames.voiced_segments(duration_s) {
        let sample = |time_s: f64| ((time_s * rate).round_ties_even() as usize).min(pcm.len());
        let start = sample(start_s);
        let end = sample(end_s).min(start + onset);
        let mut phase = 0.0;
        for (offset, mixed) in pcm[start..end].iter_mut().enumerate() {
            let Some((pitch, amplitude)) = reading.at(seconds(start + offset)) else {
                continue;
            };
            phase = advance(phase, pitch);
            let offset = offset as f64;
            let nasal = 1.0 - smoothstep(offset / (end - start).saturating_sub(1).max(1) as f64);
            let sound = voice(phase, &NASAL_HARMONICS) * amplitude;
            let sum = sound * smoothstep(offset / fade_in) * nasal * 32767.0 + f64::from(*mixed) * (1.0 - nasal);
            *mixed = sum.clamp(-32768.0, 32767.0).round_ties_even() as i16;
        }
    }
}

fn smoothstep(progress: f64) -> f64 {
    let progress = progress.clamp(0.0, 1.0);
    progress * progress * (3.0 - 2.0 * progress)
}
