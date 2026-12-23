//! Shorten Pauses while the models still run (P4): the detector hears DPDFNet's sound piece by piece as it comes, and the
//! encoder gets what is sure to stay. The files' commands in the manifest give the same bytes one after the other; if
//! this way does not end where the final plan does, they are what runs.

use std::ops::Range;
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::time::{Duration, Instant};

use snappy_media::Reader;
use snappy_neural::{DpdfNet, NeuralError, Silero};
use snappy_ops::pauses::{
    cut_pauses, kept_so_far, kept_speech_so_far, silences_between_speech, silences_found, silences_printed,
    speech_found, Interval,
};

use crate::denoise::{clean_for_detection, pieces_reader, wav_header, Models};
use crate::jobs::Failure;

/// What silencedetect's demuxer and decoder may still hold of the sound it was given.
const UNHEARD_MS: u64 = 100;

/// Of the clip and of the pauses to look for, in ms.
#[derive(Clone, Copy)]
pub(crate) struct Lengths {
    pub(crate) clip: u64,
    pub(crate) min_silence: u64,
    pub(crate) min_speech: u64,
}

impl Lengths {
    fn keep(self, silences: &[Interval]) -> Vec<Interval> {
        cut_pauses(silences, self.clip, self.min_silence, self.min_speech).keep
    }
}

/// What finds the pauses.
pub(crate) enum Detector<'a> {
    /// silencedetect, with this filter.
    Quiet(&'a str),
    Speech(&'a mut Silero),
}

/// What a detector found.
#[derive(Default)]
pub(crate) struct Found {
    /// The lines its program printed.
    pub(crate) printed: Vec<String>,
    /// Silero's speech, in samples.
    pub(crate) speech: Vec<Range<usize>>,
    /// Silero's own time, as far as DPDFNet did not run meanwhile.
    pub(crate) model_ms: f64,
}

pub(crate) struct Early {
    pub(crate) found: Found,
    /// The parts of the clip the finished output holds; absent if there is none.
    pub(crate) encoded: Option<Vec<Interval>>,
}

/// Has `encoder` write what `detect` hands to the cut of `wav`. `detect` returns what it found and, if the cut has all of
/// it, the final plan.
fn cut_while<T>(
    wav: &Path,
    encoder: impl FnOnce(&mut Reader<'_>) -> Result<(), Failure> + Send,
    detect: impl FnOnce(&mut Cut) -> Result<(Found, Option<Vec<Interval>>), Failure> + Send,
    meanwhile: impl FnOnce() -> Result<T, Failure>,
) -> Result<(T, Early), Failure> {
    let (parts, kept) = mpsc::channel::<Vec<u8>>();
    let mut cut = Cut::new(std::fs::read(wav).unwrap_or_default(), parts);
    let abandoned = AtomicBool::new(false);
    let abandoned = &abandoned;
    let (result, detected, encoded) = std::thread::scope(|scope| {
        let detector = scope.spawn(move || {
            let detected = detect(&mut cut);
            abandoned.store(!matches!(detected, Ok((_, Some(_)))), Ordering::SeqCst);
            detected // the cut goes here: the encoder's end of file
        });
        let encoder = scope.spawn(move || encoder(&mut pieces_reader(kept, abandoned)));
        let result = meanwhile();
        let detected = detector.join().expect("detector thread");
        (result, detected, encoder.join().expect("encoder thread"))
    });
    let result = result?;
    let (found, keep) = detected?;
    let encoded = keep.filter(|_| encoded.is_ok());
    Ok((result, Early { found, encoded }))
}

/// DPDFNet's sound and its own time.
pub(crate) struct Clean {
    pub(crate) samples: Vec<i16>,
    pub(crate) model_ms: f64,
}

/// Cleans the WAV `files.0` (`files.1` is a file it may use), finds its pauses with `detector`, and has `encoder` write
/// what stays of it.
pub(crate) fn clean_detect_and_cut(
    files: (&Path, &Path),
    limit_db: f64,
    models: &Models,
    detector: Detector<'_>,
    lengths: Lengths,
    encoder: impl FnOnce(&mut Reader<'_>) -> Result<(), Failure> + Send,
    cancel: &AtomicI32,
) -> Result<(Clean, Early), Failure> {
    let (pieces, queue) = mpsc::channel::<Vec<u8>>();
    let failed = AtomicBool::new(false);
    let cleaning = AtomicBool::new(true);
    let quiet = matches!(detector, Detector::Quiet(_));
    let detect = |cut: &mut Cut| match detector {
        Detector::Quiet(filter) => hear_quiet(files.0, filter, queue, &failed, cut, lengths, cancel),
        Detector::Speech(silero) => {
            let samples = |piece: Vec<u8>| -> Vec<i16> {
                piece
                    .as_chunks::<2>()
                    .0
                    .iter()
                    .map(|&pair| i16::from_le_bytes(pair))
                    .collect()
            };
            let result = hear_speech(silero, queue.iter().map(samples), cut, lengths, &cleaning, cancel);
            if failed.load(Ordering::SeqCst) {
                return Err(NeuralError::Cancelled.into()); // the cleaning's own error goes first
            }
            result
        }
    };
    let clean = || {
        if quiet {
            let _ = pieces.send(wav_header(DpdfNet::SAMPLE_RATE, 1, None));
        }
        let mut samples = Vec::new();
        let result = clean_for_detection(files.0, files.1, limit_db, models, cancel, &mut |piece| {
            samples.extend_from_slice(piece);
            let _ = pieces.send(piece.iter().flat_map(|s| s.to_le_bytes()).collect());
        });
        failed.store(result.is_err(), Ordering::SeqCst);
        cleaning.store(false, Ordering::SeqCst);
        drop(pieces);
        result.map(|model_ms| Clean { samples, model_ms })
    };
    cut_while(files.0, encoder, detect, clean)
}

/// Finds the speech in `samples`, the WAV `working` as Silero wants it, and has `encoder` write what stays of `working`.
pub(crate) fn detect_and_cut(
    working: &Path,
    samples: &[i16],
    silero: &mut Silero,
    lengths: Lengths,
    encoder: impl FnOnce(&mut Reader<'_>) -> Result<(), Failure> + Send,
    cancel: &AtomicI32,
) -> Result<Early, Failure> {
    let pieces = samples.chunks(Silero::SAMPLE_RATE as usize / 10).map(<[i16]>::to_vec);
    let alone = AtomicBool::new(false);
    let detect = |cut: &mut Cut| hear_speech(silero, pieces, cut, lengths, &alone, cancel);
    cut_while(working, encoder, detect, || Ok(())).map(|((), early)| early)
}

fn hear_quiet(
    source: &Path,
    filter: &str,
    queue: Receiver<Vec<u8>>,
    failed: &AtomicBool,
    cut: &mut Cut,
    lengths: Lengths,
    cancel: &AtomicI32,
) -> Result<(Found, Option<Vec<Interval>>), Failure> {
    let printed = std::cell::RefCell::new(Vec::new());
    let mut next = pieces_reader(queue, failed);
    let mut given = 0;
    let mut hear = |buf: &mut [u8]| {
        let heard_ms = given / (u64::from(DpdfNet::SAMPLE_RATE) * 2 / 1000);
        let found = silences_printed(&printed.borrow());
        let heard_ms = heard_ms.saturating_sub(UNHEARD_MS).min(lengths.clip);
        cut.give(&kept_so_far(&found, heard_ms, lengths.min_silence, lengths.min_speech));
        let count = next(buf);
        given += count.unwrap_or(0) as u64;
        count
    };
    let mut print = |line| printed.borrow_mut().push(line);
    snappy_media::detect_silence(source, Some(&mut hear), filter, &mut print, cancel)?;
    let printed = printed.into_inner();
    let keep = lengths.keep(&silences_found(&silences_printed(&printed), lengths.clip));
    let whole = cut.give(&keep);
    let found = Found {
        printed,
        ..Found::default()
    };
    Ok((found, whole.then_some(keep)))
}

/// `busy` says whether another model runs, whose time is counted already.
fn hear_speech(
    silero: &mut Silero,
    pieces: impl Iterator<Item = Vec<i16>>,
    cut: &mut Cut,
    lengths: Lengths,
    busy: &AtomicBool,
    cancel: &AtomicI32,
) -> Result<(Found, Option<Vec<Interval>>), Failure> {
    let mut model_time = Duration::ZERO;
    let mut count = |started: Instant| {
        if !busy.load(Ordering::SeqCst) {
            model_time += started.elapsed();
        }
    };
    let spoken = |parts: &[Range<usize>]| {
        let printed: Vec<String> = parts.iter().map(Silero::printed).collect();
        (speech_found(&printed, lengths.clip), printed)
    };
    let mut hearing = silero.hear();
    let mut known = 0;
    for piece in pieces {
        if cancel.load(Ordering::Relaxed) != 0 {
            return Err(NeuralError::Cancelled.into());
        }
        let started = Instant::now();
        let parts = hearing.piece(&piece);
        count(started);
        if parts.len() > known {
            known = parts.len();
            cut.give(&kept_speech_so_far(
                &spoken(parts).0,
                lengths.min_silence,
                lengths.min_speech,
            ));
        }
    }
    let started = Instant::now();
    let speech = hearing.finish();
    count(started);
    let (parts, printed) = spoken(&speech);
    let keep = lengths.keep(&silences_between_speech(&parts, lengths.clip));
    let whole = cut.give(&keep);
    let found = Found {
        printed,
        speech,
        model_ms: model_time.as_secs_f64() * 1000.0,
    };
    Ok((found, whole.then_some(keep)))
}

/// A WAV of which the encoder gets more and more parts, one after the other, as a WAV without a length.
struct Cut {
    wav: Vec<u8>,
    /// Where the samples begin and end in `wav`, their rate and the bytes of one.
    samples: std::ops::Range<usize>,
    rate: u64,
    block: usize,
    given: Vec<std::ops::Range<usize>>,
    to: Sender<Vec<u8>>,
}

impl Cut {
    fn new(wav: Vec<u8>, to: Sender<Vec<u8>>) -> Self {
        let mut cut = Cut {
            samples: 0..0,
            rate: 0,
            block: 0,
            given: Vec::new(),
            wav,
            to,
        };
        let number = |at: usize, len: usize| -> Option<usize> {
            let bytes = cut.wav.get(at..at + len)?;
            Some(bytes.iter().rev().fold(0, |sum, &byte| sum << 8 | usize::from(byte)))
        };
        let mut at = 12;
        while let (Some(name), Some(len)) = (cut.wav.get(at..at + 4), number(at + 4, 4)) {
            if name == b"fmt " {
                (cut.rate, cut.block) = (number(at + 12, 4).unwrap_or(0) as u64, number(at + 20, 2).unwrap_or(0));
            } else if name == b"data" {
                cut.samples = at + 8..(at + 8).saturating_add(len).min(cut.wav.len());
                let mut header = cut.wav[..at + 8].to_vec();
                header[4..8].fill(0xff);
                header[at + 4..].fill(0xff);
                let _ = cut.to.send(header);
                break;
            }
            at += 8 + len + len % 2;
        }
        cut
    }

    /// Hands over what `keep` has beyond what was given. False if that did not begin like `keep`, or there is no WAV.
    fn give(&mut self, keep: &[Interval]) -> bool {
        if self.block == 0 || self.samples.is_empty() || keep.len() < self.given.len() {
            return false;
        }
        // atrim's rounding: to the nearest sample
        let at = |ms: u64| {
            (((ms * self.rate + 500) / 1000) as usize * self.block + self.samples.start).min(self.samples.end)
        };
        let keep: Vec<_> = keep.iter().map(|part| at(part.start_ms)..at(part.end_ms)).collect();
        let last = self.given.len().saturating_sub(1);
        let begins_so = |(index, given): (usize, &std::ops::Range<usize>)| {
            let kept = &keep[index];
            let ends_so = if index == last {
                kept.end >= given.end
            } else {
                kept.end == given.end
            };
            kept.start == given.start && ends_so
        };
        if !self.given.iter().enumerate().all(begins_so) {
            return false;
        }
        for (index, part) in keep.iter().enumerate().skip(last) {
            let from = self.given.get(index).map_or(part.start, |given| given.end);
            if from < part.end {
                let _ = self.to.send(self.wav[from..part.end].to_vec());
            }
        }
        self.given = keep;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parts(ranges: &[(u64, u64)]) -> Vec<Interval> {
        let interval = |&(start_ms, end_ms): &(u64, u64)| Interval { start_ms, end_ms };
        ranges.iter().map(interval).collect()
    }

    /// 100 ms at 48 kHz, each sample its own number.
    fn cut() -> (Cut, mpsc::Receiver<Vec<u8>>) {
        let mut wav = wav_header(48_000, 1, Some(9_600));
        wav.extend((0..4_800_u16).flat_map(u16::to_le_bytes));
        let (to, given) = mpsc::channel();
        (Cut::new(wav, to), given)
    }

    fn samples(given: &mpsc::Receiver<Vec<u8>>) -> Vec<u16> {
        assert_eq!(given.recv().unwrap(), wav_header(48_000, 1, None));
        let bytes: Vec<u8> = given.try_iter().flatten().collect();
        bytes
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&pair| u16::from_le_bytes(pair))
            .collect()
    }

    #[test]
    fn the_encoder_gets_each_kept_sample_once_and_in_order() {
        let (mut cut, given) = cut();
        for keep in [
            &[][..],
            &[(0, 5)],
            &[(0, 10)],
            &[(0, 10), (50, 60)],
            &[(0, 10), (50, 70), (90, 100)],
        ] {
            assert!(cut.give(&parts(keep)));
        }
        let want: Vec<u16> = (0..480).chain(2_400..3_360).chain(4_320..4_800).collect();
        assert_eq!(samples(&given), want);
    }

    #[test]
    fn a_plan_that_did_not_begin_with_what_was_given_is_refused() {
        for other in [
            &[][..],
            &[(0, 5)],
            &[(1, 20)],
            &[(0, 12), (50, 60)],
            &[(0, 10), (40, 60)],
            &[(0, 10), (50, 55)],
        ] {
            let (mut cut, _given) = cut();
            assert!(cut.give(&parts(&[(0, 10), (50, 60)])));
            assert!(!cut.give(&parts(other)), "{other:?}");
        }
        assert!(!Cut::new(b"no WAV".to_vec(), mpsc::channel().0).give(&parts(&[(0, 10)])));
        let formless = [&b"RIFF    WAVEdata\x04\0\0\0"[..], &[1; 4]].concat();
        assert!(!Cut::new(formless, mpsc::channel().0).give(&parts(&[(0, 10)])));
    }

    #[test]
    fn a_plan_with_nothing_new_gives_the_encoder_nothing() {
        let (mut cut, given) = cut();
        for _ in 0..2 {
            assert!(cut.give(&parts(&[(0, 10), (50, 60)])));
        }
        assert_eq!(given.try_iter().count(), 3); // the header and the two parts, once
    }

    #[test]
    fn what_is_kept_is_what_the_pauses_leave() {
        let lengths = Lengths {
            clip: 3_000,
            min_silence: 500,
            min_speech: 100,
        };
        let silences = parts(&[(1_000, 2_000)]);
        let keep = lengths.keep(&silences);
        assert_eq!(keep, cut_pauses(&silences, 3_000, 500, 100).keep);
        assert_eq!((keep.len(), keep[0].start_ms, keep[1].end_ms), (2, 0, 3_000));
    }
}
