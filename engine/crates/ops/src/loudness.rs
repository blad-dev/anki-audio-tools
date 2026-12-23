//! Same Loudness (SPEC C17): how loud a clip sounds (ITU-R BS.1770-4), and the samples at the loudness wanted.

/// What Export's "Normalize volume" aims at (F-EXP-03): LUFS, and the highest peak in dBFS.
pub const TARGET_LUFS: f64 = -16.0;
pub const PEAK_DB: f64 = -1.5;
/// Less than this nobody hears.
pub const NEAR_LU: f64 = 0.5;
/// As much as Volume + may add in all.
pub const MOST_GAIN_DB: f64 = 40.0;

const BLOCK_S: f64 = 0.4;
const HOP_S: f64 = 0.1;
const SILENCE_LUFS: f64 = -70.0;
const RELATIVE_GATE_LU: f64 = -10.0;
/// Half the time over which the limiter turns the volume down and up again around a peak.
const LIMITER_S: f64 = 0.02;

pub fn from_db(db: f64) -> f64 {
    10f64.powf(db / 20.0)
}

struct Biquad {
    b: [f64; 3],
    a: [f64; 2],
}

impl Biquad {
    fn run(&self, samples: &mut [f64]) {
        let (mut z1, mut z2) = (0.0, 0.0);
        for x in samples {
            let y = self.b[0] * *x + z1;
            z1 = self.b[1] * *x - self.a[0] * y + z2;
            z2 = self.b[2] * *x - self.a[1] * y;
            *x = y;
        }
    }
}

/// The standard's two filters, which it gives for 48 kHz, for any rate: the head's shelf, then the high-pass.
fn k_weighting(rate: f64) -> [Biquad; 2] {
    let (q, vh) = (0.707_175_236_955_419_6, from_db(3.999_843_853_973_347));
    let vb = vh.powf(0.499_666_774_154_541_6);
    let k = (std::f64::consts::PI * 1_681.974_450_955_533 / rate).tan();
    let a0 = 1.0 + k / q + k * k;
    let shelf = Biquad {
        b: [
            (vh + vb * k / q + k * k) / a0,
            2.0 * (k * k - vh) / a0,
            (vh - vb * k / q + k * k) / a0,
        ],
        a: [2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0],
    };
    let q = 0.500_327_037_323_877_3;
    let k = (std::f64::consts::PI * 38.135_470_876_024_44 / rate).tan();
    let a0 = 1.0 + k / q + k * k;
    let high_pass = Biquad {
        b: [1.0, -2.0, 1.0],
        a: [2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0],
    };
    [shelf, high_pass]
}

/// The integrated loudness in LUFS; None for silence. A clip shorter than the standard's block of 0.4 s, such as a
/// single word, is one block. Mono counts as the two speakers it is played on, so that it sounds as loud as stereo.
pub fn loudness(channels: &[Vec<f64>], sample_rate: u32) -> Option<f64> {
    let rate = f64::from(sample_rate);
    let length = channels.first().map_or(0, Vec::len);
    if length == 0 {
        return None;
    }
    let weights: &[f64] = match channels.len() {
        1 => &[2.0],
        6 => &[1.0, 1.0, 1.0, 0.0, 1.41, 1.41], // the bass speaker does not count
        _ => &[],
    };
    let mut energy = vec![0.0; length];
    for (index, channel) in channels.iter().enumerate() {
        let weight = weights.get(index).copied().unwrap_or(1.0);
        let mut heard = channel.clone();
        k_weighting(rate).iter().for_each(|filter| filter.run(&mut heard));
        for (sum, x) in energy.iter_mut().zip(&heard) {
            *sum += weight * x * x;
        }
    }
    let block = ((rate * BLOCK_S) as usize).clamp(1, length);
    let hop = ((rate * HOP_S) as usize).max(1);
    let blocks: Vec<f64> = (0..=length - block)
        .step_by(hop)
        .map(|start| energy[start..start + block].iter().sum::<f64>() / block as f64)
        .collect();
    let lufs = |power: f64| 10.0 * power.log10() - 0.691;
    let mean_over = |gate: f64| {
        let loud: Vec<f64> = blocks.iter().copied().filter(|power| lufs(*power) > gate).collect();
        (!loud.is_empty()).then(|| loud.iter().sum::<f64>() / loud.len() as f64)
    };
    let gate = lufs(mean_over(SILENCE_LUFS)?) + RELATIVE_GATE_LU;
    mean_over(gate.max(SILENCE_LUFS)).map(lufs)
}

pub fn peak(channels: &[Vec<f64>]) -> f64 {
    channels.iter().flatten().fold(0.0, |most, x| most.max(x.abs()))
}

/// The lowest (``min``) of each value and those up to ``half`` before and after it.
fn lowest_around(values: &[f64], half: usize) -> Vec<f64> {
    let mut lowest = Vec::with_capacity(values.len());
    let mut candidates = std::collections::VecDeque::new();
    let mut next = 0;
    for at in 0..values.len() {
        while next < values.len() && next <= at + half {
            while candidates
                .back()
                .is_some_and(|&last: &usize| values[last] >= values[next])
            {
                candidates.pop_back();
            }
            candidates.push_back(next);
            next += 1;
        }
        while candidates.front().is_some_and(|&first| first + half < at) {
            candidates.pop_front();
        }
        lowest.push(values[candidates[0]]);
    }
    lowest
}

/// ``channels`` times ``gain``, turned down smoothly around the peaks that would pass ``ceiling``.
fn limited(channels: &[Vec<f64>], gain: f64, ceiling: f64, half: usize) -> Vec<Vec<f64>> {
    let length = channels.first().map_or(0, Vec::len);
    let wanted: Vec<f64> = (0..length)
        .map(|at| {
            let loudest = channels.iter().fold(0.0f64, |most, c| most.max(c[at].abs())) * gain;
            if loudest > ceiling {
                ceiling / loudest
            } else {
                1.0
            }
        })
        .collect();
    let lowest = lowest_around(&wanted, half);
    // The mean of what is at most the wanted gain at each of these places is at most that itself.
    let mut sums = Vec::with_capacity(length + 1);
    sums.push(0.0);
    for value in &lowest {
        sums.push(sums[sums.len() - 1] + value);
    }
    let gains: Vec<f64> = (0..length)
        .map(|at| {
            let (from, to) = (at.saturating_sub(half), (at + half + 1).min(length));
            gain * ((sums[to] - sums[from]) / (to - from) as f64).min(wanted[at])
        })
        .collect();
    let louder = |channel: &Vec<f64>| channel.iter().zip(&gains).map(|(x, gain)| x * gain).collect();
    channels.iter().map(louder).collect()
}

/// How a clip gets the loudness wanted.
#[derive(Debug, PartialEq)]
pub enum Louder {
    /// It has it.
    Already,
    /// By this gain alone, in dB.
    Gain(f64),
    /// By this gain, with the peaks held back: the samples.
    Limited(f64, Vec<Vec<f64>>),
}

/// None for a silent clip.
pub fn same_loudness(channels: &[Vec<f64>], sample_rate: u32) -> Option<Louder> {
    let missing = TARGET_LUFS - loudness(channels, sample_rate)?;
    if missing.abs() < NEAR_LU {
        return Some(Louder::Already);
    }
    let mut gain_db = missing.min(MOST_GAIN_DB);
    let ceiling = from_db(PEAK_DB);
    if missing < 0.0 || peak(channels) * from_db(gain_db) <= ceiling {
        return Some(Louder::Gain(gain_db));
    }
    let half = (f64::from(sample_rate) * LIMITER_S) as usize;
    let mut samples = limited(channels, from_db(gain_db), ceiling, half);
    // Holding the peaks back made it quieter again.
    for _ in 0..4 {
        let missing = TARGET_LUFS - loudness(&samples, sample_rate)?;
        if missing < NEAR_LU / 2.0 || gain_db >= MOST_GAIN_DB {
            break;
        }
        gain_db = (gain_db + missing).min(MOST_GAIN_DB);
        samples = limited(channels, from_db(gain_db), ceiling, half);
    }
    Some(Louder::Limited(gain_db, samples))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine(hz: f64, amplitude: f64, seconds: f64, rate: u32) -> Vec<f64> {
        let step = std::f64::consts::TAU * hz / f64::from(rate);
        (0..(seconds * f64::from(rate)) as usize)
            .map(|n| amplitude * (step * n as f64).sin())
            .collect()
    }

    fn near(found: Option<f64>, wanted: f64) {
        let found = found.expect("a loudness");
        assert!((found - wanted).abs() < 0.15, "{found} instead of {wanted}");
    }

    #[test]
    fn a_sine_is_as_loud_as_the_standard_says_at_every_rate() {
        // BS.1770: 997 Hz at 0 dBFS on two speakers is 0 LUFS, 3 less on one.
        for rate in [16_000, 22_050, 44_100, 48_000, 96_000] {
            let tone = sine(997.0, from_db(-20.0), 3.0, rate);
            near(loudness(&[tone.clone(), tone.clone()], rate), -20.0);
            near(loudness(&[tone.clone(), vec![0.0; tone.len()]], rate), -23.0);
            near(loudness(&[tone], rate), -20.0); // mono comes out of both
        }
    }

    #[test]
    fn the_filters_are_those_of_the_standard() {
        // BS.1770-4, tables 1 and 2: for 48 kHz.
        let [shelf, high_pass] = k_weighting(48_000.0);
        let found = [shelf.b.as_slice(), &shelf.a, &high_pass.b, &high_pass.a].concat();
        let table = [
            1.535_124_859_586_97,
            -2.691_696_189_406_38,
            1.198_392_810_852_85,
            -1.690_659_293_182_41,
            0.732_480_774_215_85,
            1.0,
            -2.0,
            1.0,
            -1.990_047_454_833_98,
            0.990_072_250_366_21,
        ];
        for (value, wanted) in found.iter().zip(table) {
            assert!((value - wanted).abs() < 1e-8, "{value} instead of {wanted}");
        }
    }

    #[test]
    fn a_short_loud_part_counts_with_the_blocks_it_is_in() {
        // Blocks of 0.4 s that start every 0.1 s; the loud part lasts from 1.3 s to 1.8 s.
        let mut clip = sine(997.0, from_db(-30.0), 3.0, 48_000);
        clip[62_400..86_400].iter_mut().for_each(|x| *x *= 10.0);
        let block = |start: f64| {
            let share = ((start + 0.4).min(1.8) - start.max(1.3)).max(0.0) / 0.4;
            0.1 * share + 0.001 * (1.0 - share)
        };
        let blocks: Vec<f64> = (0..=26).map(|n| block(f64::from(n) / 10.0)).collect();
        let mean = |powers: &[f64]| powers.iter().sum::<f64>() / powers.len() as f64;
        let gate = mean(&blocks) / 10.0;
        let loud: Vec<f64> = blocks.into_iter().filter(|power| *power > gate).collect();
        near(loudness(&[clip], 48_000), 10.0 * mean(&loud).log10());
    }

    #[test]
    fn pauses_and_quiet_parts_do_not_count() {
        let mut clip = sine(997.0, from_db(-20.0), 4.0, 48_000);
        clip.extend(vec![0.0; 48_000 * 4]);
        clip.extend(sine(997.0, from_db(-50.0), 4.0, 48_000));
        near(loudness(&[clip], 48_000), -20.1);
    }

    #[test]
    fn a_word_shorter_than_a_block_has_a_loudness_and_silence_has_none() {
        near(loudness(&[sine(997.0, from_db(-30.0), 0.2, 48_000)], 48_000), -30.0);
        assert_eq!(loudness(&[vec![0.0; 48_000]], 48_000), None);
        assert_eq!(loudness(&[vec![]], 48_000), None);
        assert_eq!(loudness(&[], 48_000), None);
        assert_eq!(same_loudness(&[vec![0.0; 48_000]], 48_000), None);
    }

    #[test]
    fn the_bass_speaker_does_not_count_and_those_behind_count_more() {
        let (tone, none) = (sine(997.0, from_db(-20.0), 2.0, 48_000), vec![0.0; 96_000]);
        let only = |at: usize| {
            (0..6)
                .map(|n| if n == at { tone.clone() } else { none.clone() })
                .collect::<Vec<_>>()
        };
        assert_eq!(loudness(&only(3), 48_000), None);
        near(loudness(&only(0), 48_000), -23.0);
        near(loudness(&only(4), 48_000), -21.5);
    }

    #[test]
    fn a_gain_alone_where_nothing_would_be_cut_off() {
        let Some(Louder::Gain(gain)) = same_loudness(&[sine(997.0, from_db(-30.0), 1.0, 48_000)], 48_000) else {
            panic!("no gain alone");
        };
        assert!((gain - 14.0).abs() < 0.15, "{gain}");
        let Some(Louder::Gain(gain)) = same_loudness(&[sine(997.0, 0.9, 1.0, 48_000)], 48_000) else {
            panic!("no gain alone");
        };
        assert!((gain + 15.1).abs() < 0.15, "{gain}");
        let there = sine(997.0, from_db(TARGET_LUFS), 1.0, 48_000);
        assert_eq!(same_loudness(&[there], 48_000), Some(Louder::Already));
    }

    #[test]
    fn hardly_anything_is_not_made_noise() {
        let faint = sine(997.0, from_db(-65.0), 1.0, 48_000);
        assert_eq!(same_loudness(&[faint], 48_000), Some(Louder::Gain(MOST_GAIN_DB)));
    }

    #[test]
    fn peaks_are_held_back_and_the_rest_is_as_loud_as_wanted() {
        let rate = 48_000;
        let mut clip = sine(997.0, from_db(-30.0), 3.0, rate);
        for at in (4_800..clip.len()).step_by(24_000) {
            clip[at] = 0.7; // a click twice a second
        }
        let Some(Louder::Limited(gain, samples)) = same_loudness(&[clip.clone(), clip], rate) else {
            panic!("not limited");
        };
        assert!(gain > 14.0, "{gain}");
        near(loudness(&samples, rate), TARGET_LUFS - 0.1);
        assert!(peak(&samples) <= from_db(PEAK_DB) + 1e-9, "{}", peak(&samples));
        assert_eq!((samples.len(), samples[0].len()), (2, 3 * rate as usize));
        assert_eq!(samples[0], samples[1]);
    }

    #[test]
    fn a_loud_clip_gets_quieter_without_a_limiter() {
        let mut clip = sine(997.0, from_db(-15.0), 2.0, 48_000);
        clip[30_000] = 1.0; // still above the ceiling afterwards: it was there before
        let Some(Louder::Gain(gain)) = same_loudness(&[clip], 48_000) else {
            panic!("no gain alone");
        };
        assert!((gain + 1.0).abs() < 0.15, "{gain}");
    }

    #[test]
    fn the_limiter_is_the_mean_of_the_lowest_gains_around() {
        let length = 400;
        let channel = |seed: usize| -> Vec<f64> {
            (0..length)
                .map(|n| ((n * 7919 + seed) % 101) as f64 / if n % 37 < 3 { 60.0 } else { 300.0 })
                .collect()
        };
        let channels = [channel(3), channel(50)];
        let (gain, ceiling, half) = (2.0, 0.8, 9);
        let around = |at: usize| at.saturating_sub(half)..(at + half + 1).min(length);
        let wanted: Vec<f64> = (0..length)
            .map(|at| (ceiling / (channels[0][at].max(channels[1][at]) * gain)).min(1.0))
            .collect();
        let lowest = |at: usize| wanted[around(at)].iter().copied().fold(1.0, f64::min);
        let found = limited(&channels, gain, ceiling, half);
        for at in 0..length {
            let mean = around(at).map(lowest).sum::<f64>() / around(at).len() as f64;
            for (channel, samples) in channels.iter().zip(&found) {
                assert!((samples[at] - channel[at] * gain * mean).abs() < 1e-9, "at {at}");
            }
        }
        assert!(peak(&found) <= ceiling + 1e-9);
    }

    #[test]
    fn the_gain_grows_until_a_quarter_of_a_unit_is_missing() {
        assert!((from_db(PEAK_DB) - 0.841_4).abs() < 1e-4);
        for (every, wanted) in [(24_000, 14.374), (9_600, 15.011), (4_800, 16.680), (2_400, 25.267)] {
            let mut clip = sine(997.0, from_db(-30.0), 3.0, 48_000);
            for at in (2_000..clip.len()).step_by(every) {
                clip[at] = 0.7;
            }
            let Some(Louder::Limited(gain, samples)) = same_loudness(&[clip], 48_000) else {
                panic!("not limited");
            };
            let missing = TARGET_LUFS - loudness(&samples, 48_000).unwrap();
            assert!((gain - wanted).abs() < 1e-3, "{gain} instead of {wanted}");
            assert!((0.0..NEAR_LU / 2.0).contains(&missing), "{missing}");
        }
    }

    #[test]
    fn the_lowest_around_each_place() {
        let values = [5.0, 3.0, 4.0, 1.0, 6.0, 7.0, 8.0];
        assert_eq!(lowest_around(&values, 1), [3.0, 3.0, 1.0, 1.0, 1.0, 6.0, 7.0]);
        assert_eq!(lowest_around(&values, 0), values);
        assert_eq!(lowest_around(&values, 9), [1.0; 7]);
    }
}
