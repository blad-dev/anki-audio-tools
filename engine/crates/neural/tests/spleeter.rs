//! Spleeter's vocals equal the original program's (F-OPS-15, SPEC 8.3: residual at most -80 dBFS).
//! tests/goldens/spleeter.wav comes from that program: make_spleeter_goldens.sh.

mod common;

use std::sync::atomic::{AtomicI32, Ordering};
use std::time::{Duration, Instant};

use common::{residual_dbfs, samples};
use snappy_neural::{NeuralError, Spleeter};

const LENGTH: usize = 570_001;

/// Speech on both sides, longer than the stretch the models look at.
fn clip(length: usize) -> Vec<i16> {
    let speech = samples("deep_filter_in.wav");
    let at = |i: usize| speech[i % speech.len()];
    (0..length).flat_map(|i| [at(i), at(i + 50_000) >> 1]).collect()
}

fn separate(model: &Spleeter, samples: &[i16], at_once: bool, cancel: &AtomicI32) -> Result<Vec<i16>, NeuralError> {
    let mut voices = Vec::new();
    model.separate(samples, at_once, cancel, &mut |piece| voices.extend_from_slice(piece))?;
    Ok(voices)
}

#[test]
fn separates_the_voices_as_the_original_program_does() {
    let model = Spleeter::load().unwrap();
    let want = samples("spleeter.wav");
    for at_once in [true, false] {
        // a used model gives the same
        let got = separate(&model, &clip(LENGTH), at_once, &AtomicI32::new(0)).unwrap();
        assert_eq!(got.len(), 2 * LENGTH);
        for (part, want) in [0, 510_000, LENGTH - 20_000].into_iter().zip(want.chunks(40_000)) {
            let residual = residual_dbfs(&got[2 * part..][..40_000], want);
            assert!(residual <= -80.0, "from {part}: {residual:.1} dBFS");
        }
    }
}

#[test]
fn any_length_stays_as_long_as_it_was_and_begins_and_ends_without_a_click() {
    let model = Spleeter::load().unwrap();
    for length in [0, 1, 1023, 1024, 1025, 20_000] {
        let clip = clip(length);
        let voices = separate(&model, &clip, true, &AtomicI32::new(0)).unwrap();
        assert_eq!(voices.len(), clip.len());
        let peak = |samples: &[i16]| samples.iter().map(|s| s.unsigned_abs()).max().unwrap_or(0);
        assert!(peak(&voices) <= 2 * peak(&clip), "{} of {}", peak(&voices), peak(&clip));
    }
}

#[test]
fn a_cancelled_job_stops_within_a_stretch() {
    let model = Spleeter::load().unwrap();
    let (clip, cancel) = (clip(20_000), AtomicI32::new(0));
    let began = Instant::now();
    separate(&model, &clip, true, &cancel).unwrap();
    // 300 ms or more; a slow machine may take longer to stop, but not as long as the job.
    let soon = Duration::from_millis(150).max(began.elapsed() / 2);
    for at_once in [true, false] {
        cancel.store(0, Ordering::Relaxed);
        std::thread::scope(|scope| {
            let job = scope.spawn(|| (separate(&model, &clip, at_once, &cancel), Instant::now()));
            std::thread::sleep(Duration::from_millis(60));
            let cancelled = Instant::now();
            cancel.store(1, Ordering::Relaxed);
            let (result, ended) = job.join().unwrap();
            assert_eq!(result, Err(NeuralError::Cancelled));
            let took = ended - cancelled;
            assert!(took < soon, "{took:?} of {soon:?}");
        });
    }
    cancel.store(0, Ordering::Relaxed);
    assert!(
        separate(&model, &clip, true, &cancel).is_ok(),
        "the model is still good"
    );
}
