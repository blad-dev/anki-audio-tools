//! Shorten Pauses while DPDFNet still cleans the clip its pauses are looked for in (P4): the detector hears each piece as
//! it comes, and the encoder gets what is sure to stay. The files' commands in the manifest give the same bytes one after
//! the other; if this way does not end where the final plan does, they are what runs.

use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::mpsc::{self, Sender};

use snappy_media::Reader;
use snappy_neural::DpdfNet;
use snappy_ops::pauses::{cut_pauses, kept_so_far, silences_found, silences_printed, Interval};

use crate::denoise::{clean_for_detection, pieces_reader, wav_header, Models};
use crate::jobs::Failure;

/// What the detector's demuxer and decoder may still hold of the sound it was given.
const UNHEARD_MS: u64 = 100;

pub(crate) struct Early {
    pub(crate) clean: Vec<i16>,
    pub(crate) model_ms: f64,
    /// What silencedetect printed.
    pub(crate) printed: Vec<String>,
    /// The parts of the clip the finished output holds; absent if there is none.
    pub(crate) encoded: Option<Vec<Interval>>,
}

/// Cleans the WAV `files.0` (`files.1` is a file it may use), finds its silences with `filter`, and has `encoder` write
/// what the clip's length and the shortest silence and speech leave of it (`limits`, in ms).
pub(crate) fn clean_detect_and_cut(
    files: (&Path, &Path),
    limit_db: f64,
    models: &Models,
    filter: &str,
    limits: (u64, (u64, u64)),
    encoder: impl FnOnce(&mut Reader<'_>) -> Result<(), Failure> + Send,
    cancel: &AtomicI32,
) -> Result<Early, Failure> {
    let (duration_ms, (min_silence_ms, min_speech_ms)) = limits;
    let (pieces, queue) = mpsc::channel::<Vec<u8>>();
    let _ = pieces.send(wav_header(DpdfNet::SAMPLE_RATE, None));
    let (parts, kept) = mpsc::channel::<Vec<u8>>();
    let mut cut = Cut::new(std::fs::read(files.0).unwrap_or_default(), parts);
    let (failed, abandoned) = (AtomicBool::new(false), AtomicBool::new(false));
    let mut clean = Vec::new();

    let detect = || -> Result<(Vec<String>, Option<Vec<Interval>>), Failure> {
        let printed = std::cell::RefCell::new(Vec::new());
        let mut next = pieces_reader(queue, &failed);
        let mut given = 0;
        let mut hear = |buf: &mut [u8]| {
            let heard_ms = given / (u64::from(DpdfNet::SAMPLE_RATE) * 2 / 1000);
            let found = silences_printed(&printed.borrow());
            let heard_ms = heard_ms.saturating_sub(UNHEARD_MS).min(duration_ms);
            cut.give(&kept_so_far(&found, heard_ms, min_silence_ms, min_speech_ms));
            let count = next(buf);
            given += count.unwrap_or(0) as u64;
            count
        };
        let mut print = |line| printed.borrow_mut().push(line);
        let detected = snappy_media::detect_silence(files.0, Some(&mut hear), filter, &mut print, cancel);
        let printed = printed.into_inner();
        let silences = silences_found(&silences_printed(&printed), duration_ms);
        let keep = cut_pauses(&silences, duration_ms, min_silence_ms, min_speech_ms).keep;
        let whole = detected.is_ok() && cut.give(&keep);
        abandoned.store(!whole, Ordering::SeqCst);
        drop(cut); // the encoder's end of file
        detected?;
        Ok((printed, whole.then_some(keep)))
    };

    let (model_ms, detected, encoded) = std::thread::scope(|scope| {
        let detector = scope.spawn(detect);
        let encoder = scope.spawn(|| encoder(&mut pieces_reader(kept, &abandoned)));
        let result = clean_for_detection(files.0, files.1, limit_db, models, cancel, &mut |piece| {
            clean.extend_from_slice(piece);
            let _ = pieces.send(piece.iter().flat_map(|s| s.to_le_bytes()).collect());
        });
        failed.store(result.is_err(), Ordering::SeqCst);
        drop(pieces);
        let detected = detector.join().expect("detector thread");
        (result, detected, encoder.join().expect("encoder thread"))
    });
    let model_ms = model_ms?;
    let (printed, keep) = detected?;
    Ok(Early {
        clean,
        model_ms,
        printed,
        encoded: keep.filter(|_| encoded.is_ok()),
    })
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
            kept.start == given.start && (kept.end == given.end || index == last && kept.end > given.end)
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
        let mut wav = wav_header(48_000, Some(9_600));
        wav.extend((0..4_800_u16).flat_map(u16::to_le_bytes));
        let (to, given) = mpsc::channel();
        (Cut::new(wav, to), given)
    }

    fn samples(given: &mpsc::Receiver<Vec<u8>>) -> Vec<u16> {
        assert_eq!(given.recv().unwrap(), wav_header(48_000, None));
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
    }
}
