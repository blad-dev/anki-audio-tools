//! The engine's Praat against parselmouth 0.4.7 (make_goldens.py): pitch and intensity
//! equal within 1e-9 relative (SPEC §8.3), for each of Praat's own readers and for samples
//! the engine hands over (what it does for Ogg, m4a and the rest).

use std::path::{Path, PathBuf};

use serde_json::Value;
use snappy_praat::{IntensityParams, PitchParams, Sound};

const TOLERANCE: f64 = 1e-9;

fn here() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests")
}

/// parselmouth's results on this platform: the committed ones are from Linux x86_64;
/// SNAPPY_PRAAT_GOLDENS names a folder make_goldens.py --out wrote on another platform.
fn golden(name: &str) -> Value {
    let dir = std::env::var_os("SNAPPY_PRAAT_GOLDENS").map_or_else(|| here().join("goldens"), PathBuf::from);
    let text = std::fs::read_to_string(dir.join(format!("{name}.json"))).unwrap();
    serde_json::from_str(&text).unwrap()
}

fn floats(value: &Value) -> Vec<f64> {
    value.as_array().unwrap().iter().map(|v| v.as_f64().unwrap()).collect()
}

fn assert_close(what: &str, actual: &[f64], expected: &[f64]) {
    assert_eq!(actual.len(), expected.len(), "{what}: length");
    for (i, (a, e)) in actual.iter().zip(expected).enumerate() {
        let scale = a.abs().max(e.abs());
        assert!(
            (a - e).abs() <= TOLERANCE * scale,
            "{what}[{i}]: {a} != {e} (relative {})",
            (a - e).abs() / scale
        );
    }
}

fn check(name: &str, sound: &Sound) {
    let golden = golden(name);
    let expected = &golden["sound"];
    let info = sound.info();
    assert_eq!(
        info.channels as u64,
        expected["channels"].as_u64().unwrap(),
        "{name}: channels"
    );
    assert_eq!(
        info.frames as u64,
        expected["frames"].as_u64().unwrap(),
        "{name}: frames"
    );
    assert_close(
        &format!("{name} rate"),
        &[info.sample_rate],
        &[expected["sample_rate"].as_f64().unwrap()],
    );
    assert_close(
        &format!("{name} xmax"),
        &[info.xmax],
        &[expected["xmax"].as_f64().unwrap()],
    );
    let sums: Vec<f64> = (0..info.channels).map(|c| sound.channel(c).iter().sum()).collect();
    let squares: Vec<f64> = (0..info.channels)
        .map(|c| sound.channel(c).iter().map(|x| x * x).sum())
        .collect();
    assert_close(
        &format!("{name} sample sums"),
        &sums,
        &floats(&expected["channel_sums"]),
    );
    assert_close(
        &format!("{name} sample squares"),
        &squares,
        &floats(&expected["channel_sums_of_squares"]),
    );

    for (run, value) in golden["runs"].as_object().unwrap() {
        let p = &value["params"];
        let get = |key: &str| p[key].as_f64().unwrap();
        let pitch = sound
            .pitch_ac(&PitchParams {
                time_step: get("time_step"),
                pitch_floor: get("pitch_floor"),
                pitch_ceiling: get("pitch_ceiling"),
                silence_threshold: get("silence_threshold"),
                voicing_threshold: get("voicing_threshold"),
                octave_cost: get("octave_cost"),
                octave_jump_cost: get("octave_jump_cost"),
                voiced_unvoiced_cost: get("voiced_unvoiced_cost"),
                ..PitchParams::default()
            })
            .unwrap();
        assert_close(
            &format!("{name}/{run} pitch times"),
            &pitch.times,
            &floats(&value["pitch_times"]),
        );
        assert_close(
            &format!("{name}/{run} pitch"),
            &pitch.values,
            &floats(&value["pitch_frequencies"]),
        );
        let intensity = sound
            .intensity(&IntensityParams {
                minimum_pitch: get("pitch_floor"),
                time_step: get("time_step"),
                subtract_mean: true,
            })
            .unwrap();
        assert_close(
            &format!("{name}/{run} intensity times"),
            &intensity.times,
            &floats(&value["intensity_times"]),
        );
        assert_close(
            &format!("{name}/{run} intensity"),
            &intensity.values,
            &floats(&value["intensity_values"]),
        );
    }
}

fn fixture(name: &str) -> PathBuf {
    here().join("fixtures").join(name)
}

#[test]
fn praat_reads_wav_like_parselmouth() {
    check(
        "vertrag_16k_mono.wav",
        &Sound::read(&fixture("vertrag_16k_mono.wav")).unwrap(),
    );
}

#[test]
fn praat_reads_flac_like_parselmouth() {
    check(
        "vertrag_22k_mono.flac",
        &Sound::read(&fixture("vertrag_22k_mono.flac")).unwrap(),
    );
}

#[test]
fn praat_reads_stereo_mp3_like_parselmouth() {
    check(
        "vertrag_44k_stereo.mp3",
        &Sound::read(&fixture("vertrag_44k_stereo.mp3")).unwrap(),
    );
}

#[test]
fn praat_analyses_handed_over_samples_like_parselmouth() {
    // Same samples as make_goldens.py synthetic().
    let segments: [(usize, f64, usize); 4] = [(50, 1.0, 2400), (40, 1.0, 2400), (0, 0.0, 1600), (64, 0.5, 3200)];
    let mut left = Vec::new();
    for (period, amplitude, length) in segments {
        for n in 0..length {
            left.push(if period == 0 {
                0.0
            } else {
                ((n % period) as f64 / period as f64 - 0.5) * amplitude
            });
        }
    }
    let right: Vec<f64> = left.iter().map(|x| x * 0.25).collect();
    check("synthetic", &Sound::from_samples(&[&left, &right], 8000.0).unwrap());
}

#[test]
fn formats_praat_cannot_read_are_refused_with_its_message() {
    // The original fell back to its own analyzer for these; the engine decodes them instead.
    let audio = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../tests/e2e/fixtures/audio");
    for name in ["forvo_Vertrag.ogg", "59ee74246d5fa0664820df3d6f5fc8bfb4bf79dd.m4a"] {
        let error = Sound::read(&audio.join(name)).expect_err(name);
        assert!(error.0.contains("Not an audio file"), "{name}: {}", error.0);
    }
    assert!(Sound::read(&audio.join("missing.wav")).is_err());
}

#[test]
fn bad_input_is_an_error_not_a_crash() {
    assert!(Sound::from_samples(&[], 8000.0).is_err());
    assert!(Sound::from_samples(&[&[0.0; 10], &[0.0; 9]], 8000.0).is_err());
    assert!(Sound::from_samples(&[&[0.0; 10]], 0.0).is_err());
    let short = Sound::from_samples(&[&[0.0; 10]], 8000.0).unwrap();
    let error = short
        .pitch_ac(&PitchParams::default())
        .expect_err("too short for pitch");
    assert!(!error.0.is_empty());
    // Praat stays usable after an error.
    check(
        "vertrag_16k_mono.wav",
        &Sound::read(&fixture("vertrag_16k_mono.wav")).unwrap(),
    );
}

#[test]
fn sounds_can_be_analysed_from_several_threads() {
    let path = fixture("vertrag_16k_mono.wav");
    let threads: Vec<_> = (0..4)
        .map(|_| {
            let path = path.clone();
            std::thread::spawn(move || {
                let sound = Sound::read(&path).unwrap();
                sound
                    .pitch_ac(&PitchParams {
                        time_step: 0.01,
                        pitch_ceiling: 500.0,
                        ..PitchParams::default()
                    })
                    .unwrap()
            })
        })
        .collect();
    let results: Vec<_> = threads.into_iter().map(|t| t.join().unwrap()).collect();
    for r in &results[1..] {
        assert_eq!(r.values, results[0].values);
    }
}
