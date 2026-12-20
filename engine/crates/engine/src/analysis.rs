//! The `analyze` method: Praat's pitch and intensity for the graph (F-GRA-01, F-GRA-10, F-GRA-11).
//!
//! Files Praat reads itself (WAV, AIFF, FLAC, MP3) go through its own readers, as
//! `parselmouth.Sound(path)` did in the original; the rest is decoded with FFmpeg and handed to
//! Praat as samples (SPEC §5.1). The series then go through the original's postprocessing.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Instant, SystemTime};

use snappy_media::MediaError;
use snappy_ops::graph::{analysis_options, prosody, AnalysisOptions};
use snappy_praat::{IntensityParams, PitchParams, Sound};
use snappy_protocol::{
    AnalysisDecoder, AnalyzeParams, AnalyzeResult, ErrorCode, GraphSettings, GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE,
};

use crate::jobs::{Failure, ProbeCache};

type FileKey = (PathBuf, u64, Option<SystemTime>);

/// Decoded PCM of the active clip is kept if it is at most this long (SPEC §5.1 caches).
const ACTIVE_CLIP_MAX_MS: u64 = 60_000;

/// The analysis LRU of 32 results keyed by file and settings, and the active clip's Sound.
#[derive(Default)]
pub struct Analyses {
    results: Mutex<Vec<((FileKey, GraphSettings), AnalyzeResult)>>,
    active: Mutex<Option<(FileKey, Arc<Sound>, AnalysisDecoder)>>,
}

impl Analyses {
    const CAPACITY: usize = 32;

    fn cached(&self, key: &(FileKey, GraphSettings)) -> Option<AnalyzeResult> {
        let mut results = self.results.lock().unwrap();
        let index = results.iter().position(|(k, _)| k == key)?;
        let entry = results.remove(index);
        let result = entry.1.clone();
        results.push(entry);
        Some(result)
    }

    fn store(&self, key: (FileKey, GraphSettings), result: &AnalyzeResult) {
        let mut results = self.results.lock().unwrap();
        results.retain(|(k, _)| *k != key);
        results.push((key, result.clone()));
        if results.len() > Self::CAPACITY {
            results.remove(0);
        }
    }

    fn sound(
        &self,
        key: &FileKey,
        duration_ms: u64,
        cancel: &AtomicI32,
    ) -> Result<(Arc<Sound>, AnalysisDecoder), Failure> {
        if let Some((active, sound, decoder)) = &*self.active.lock().unwrap() {
            if active == key {
                return Ok((sound.clone(), *decoder));
            }
        }
        let (sound, decoder) = load(&key.0, cancel)?;
        let sound = Arc::new(sound);
        if duration_ms <= ACTIVE_CLIP_MAX_MS {
            *self.active.lock().unwrap() = Some((key.clone(), sound.clone(), decoder));
        }
        Ok((sound, decoder))
    }
}

fn graph_failure(message: impl Into<String>) -> Failure {
    Failure::new(ErrorCode::GraphAnalysisFailed, message)
}

fn check(cancel: &AtomicI32) -> Result<(), Failure> {
    if cancel.load(Ordering::SeqCst) != 0 {
        return Err(Failure::new(ErrorCode::Cancelled, "cancelled"));
    }
    Ok(())
}

/// Praat's own readers first, as parselmouth; FFmpeg for what they refuse (Ogg, MP4/m4a, WebM…).
fn load(path: &Path, cancel: &AtomicI32) -> Result<(Sound, AnalysisDecoder), Failure> {
    let praat_error = match Sound::read(path) {
        Ok(sound) => return Ok((sound, AnalysisDecoder::Praat)),
        Err(error) => error,
    };
    check(cancel)?;
    let pcm = snappy_media::decode(path, cancel).map_err(|error| match error {
        MediaError::Cancelled => Failure::new(ErrorCode::Cancelled, "cancelled"),
        MediaError::Failed(message) => graph_failure(format!("{message} (Praat: {praat_error})")),
    })?;
    let planes: Vec<&[f64]> = pcm.channels.iter().map(Vec::as_slice).collect();
    let sound = Sound::from_samples(&planes, f64::from(pcm.sample_rate)).map_err(|e| graph_failure(e.to_string()))?;
    Ok((sound, AnalysisDecoder::Ffmpeg))
}

fn pitch_params(o: &AnalysisOptions) -> PitchParams {
    PitchParams {
        time_step: o.time_step_s,
        pitch_floor: o.pitch_floor_hz,
        pitch_ceiling: o.pitch_ceiling_hz,
        max_candidates: o.max_number_of_candidates,
        very_accurate: false,
        silence_threshold: o.silence_threshold,
        voicing_threshold: o.voicing_threshold,
        octave_cost: o.octave_cost,
        octave_jump_cost: o.octave_jump_cost,
        voiced_unvoiced_cost: o.voiced_unvoiced_cost,
    }
}

pub fn analyze(
    p: &AnalyzeParams,
    cancel: &AtomicI32,
    probes: &ProbeCache,
    analyses: &Analyses,
) -> Result<AnalyzeResult, Failure> {
    let started = Instant::now();
    let (low, high) = GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE;
    if !(low..=high).contains(&p.settings.connect_short_dropouts_ms) {
        return Err(Failure::new(
            ErrorCode::Protocol,
            format!("invalid params: connect_short_dropouts_ms must be {low}..={high}"),
        ));
    }
    let path = Path::new(&p.path);
    let probed = probes.get(path).map_err(|failure| match failure.code {
        ErrorCode::MediaMissing | ErrorCode::Cancelled => failure,
        _ => graph_failure(failure.message),
    })?;
    let metadata = std::fs::metadata(path).map_err(|_| {
        Failure::new(
            ErrorCode::MediaMissing,
            format!("Audio file not found: {}", path.display()),
        )
    })?;
    let file: FileKey = (path.to_path_buf(), metadata.len(), metadata.modified().ok());
    let key = (file, p.settings);
    if let Some(mut result) = analyses.cached(&key) {
        result.cached = true;
        result.compute_ms = started.elapsed().as_secs_f64() * 1000.0;
        return Ok(result);
    }
    let duration_ms = probed.result.duration_ms;
    let (sound, decoder) = analyses.sound(&key.0, duration_ms, cancel)?;
    check(cancel)?;
    let options = analysis_options(&p.settings);
    let pitch = sound
        .pitch_ac(&pitch_params(&options))
        .map_err(|e| graph_failure(e.to_string()))?;
    check(cancel)?;
    let intensity = sound
        .intensity(&IntensityParams {
            minimum_pitch: options.pitch_floor_hz,
            time_step: options.time_step_s,
            subtract_mean: true,
        })
        .map_err(|e| graph_failure(e.to_string()))?;
    let track = prosody(
        &pitch.times,
        &pitch.values,
        &intensity.times,
        &intensity.values,
        &p.settings,
    );
    let result = AnalyzeResult {
        duration_ms,
        pitch_min_hz: track.pitch_min_hz,
        pitch_max_hz: track.pitch_max_hz,
        times_ms: track.times_ms,
        pitch_hz: track.pitch_hz,
        intensity: track.intensity,
        decoder,
        cached: false,
        compute_ms: started.elapsed().as_secs_f64() * 1000.0,
    };
    analyses.store(key, &result);
    Ok(result)
}
