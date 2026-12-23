//! The `analyze` method: Praat's pitch and intensity for the graph (F-GRA-01, F-GRA-10, F-GRA-11).
//!
//! Files Praat reads itself (WAV, AIFF, FLAC, MP3) go through its own readers, as
//! `parselmouth.Sound(path)` did in the original; the rest is decoded with FFmpeg and handed to
//! Praat as samples (SPEC §5.1). The series then go through the original's postprocessing.

use std::fs::File;
use std::io::{BufReader, Read, Seek};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Instant, SystemTime};

use snappy_media::MediaError;
use snappy_ops::graph::{analysis_options, prosody, AnalysisOptions, Prosody};
use snappy_ops::svg::graph_svg;
use snappy_praat::{IntensityParams, PitchParams, Series, Sound};
use snappy_protocol::{
    AnalysisDecoder, AnalyzeParams, AnalyzeResult, ErrorCode, GraphSettings, SvgParams, SvgResult,
    GRAPH_CONNECT_SHORT_DROPOUTS_MS_RANGE,
};

use crate::jobs::{Failure, ProbeCache};

pub(crate) type FileKey = (PathBuf, u64, Option<SystemTime>);
type Key = (FileKey, GraphSettings);

/// Decoded PCM of the active clip is kept if it is at most this long (SPEC §5.1 caches).
const ACTIVE_CLIP_MAX_MS: u64 = 60_000;

/// The analysis LRU of 32 results keyed by file and settings, and the active clip's Sound.
#[derive(Default)]
pub struct Analyses {
    results: Mutex<Vec<(Key, AnalyzeResult)>>,
    active: Mutex<Option<(FileKey, Arc<Sound>, AnalysisDecoder)>>,
    running: Mutex<Vec<Key>>,
    finished: Condvar,
}

/// The right to analyze one file with one set of settings; given back when dropped.
struct Claim<'a> {
    analyses: &'a Analyses,
    key: &'a Key,
}

impl Drop for Claim<'_> {
    fn drop(&mut self) {
        self.analyses.running.lock().unwrap().retain(|key| key != self.key);
        self.analyses.finished.notify_all();
    }
}

impl Analyses {
    const CAPACITY: usize = 32;

    /// Waits while the same analysis runs, so that a Graph click during its prefetch (P5) takes that result.
    fn claim<'a>(&'a self, key: &'a Key) -> Claim<'a> {
        let mut running = self
            .finished
            .wait_while(self.running.lock().unwrap(), |running| running.contains(key))
            .unwrap();
        running.push(key.clone());
        Claim { analyses: self, key }
    }

    fn cached(&self, key: &Key) -> Option<AnalyzeResult> {
        let mut results = self.results.lock().unwrap();
        let index = results.iter().position(|(k, _)| k == key)?;
        let entry = results.remove(index);
        let result = entry.1.clone();
        results.push(entry);
        Some(result)
    }

    fn store(&self, key: Key, result: &AnalyzeResult) {
        let mut results = self.results.lock().unwrap();
        results.retain(|(k, _)| *k != key);
        results.push((key, result.clone()));
        if results.len() > Self::CAPACITY {
            results.remove(0);
        }
    }

    /// The clip as a Praat sound, kept for the next analysis or hum of it.
    pub(crate) fn sound(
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

/// Whether a WAV's header promises far more sound than the file has, as of a program that wrote to a pipe or was
/// stopped. Praat believes it: it takes the memory for all of it (8 GB for a placeholder of 2 GB) and draws the rest as
/// silence. A little more, as of a download that broke off, is drawn like that, as the original drew it.
/// Sizes this close to the largest are "to the end of the file" for Praat too.
fn overstates_its_length(path: &Path) -> bool {
    const TO_THE_END: u32 = u32::MAX - 100;
    const FAR_MORE: u64 = 16 << 20;
    let data = || -> std::io::Result<Option<(u32, u64)>> {
        let mut file = BufReader::new(File::open(path)?);
        let mut form = [0; 12];
        file.read_exact(&mut form)?;
        if &form[..4] != b"RIFF" || &form[8..] != b"WAVE" {
            return Ok(None);
        }
        loop {
            let mut head = [0; 8];
            file.read_exact(&mut head)?;
            let size = u32::from_le_bytes([head[4], head[5], head[6], head[7]]);
            if &head[..4] == b"data" {
                let left = file.get_ref().metadata()?.len() - file.stream_position()?;
                return Ok(Some((size, left)));
            }
            file.seek_relative(i64::from(size) + i64::from(size % 2))?;
        }
    };
    matches!(data(), Ok(Some((size, left))) if size <= TO_THE_END && u64::from(size) > left + FAR_MORE)
}

/// Praat's own readers first, as parselmouth; FFmpeg for what they refuse (Ogg, MP4/m4a, WebM…).
fn load(path: &Path, cancel: &AtomicI32) -> Result<(Sound, AnalysisDecoder), Failure> {
    let praat_error = if overstates_its_length(path) {
        "The WAV header promises far more sound than the file has.".to_owned()
    } else {
        match Sound::read(path) {
            Ok(sound) => return Ok((sound, AnalysisDecoder::Praat)),
            Err(error) => error.to_string(),
        }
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

pub(crate) fn file_key(path: &Path) -> Result<FileKey, Failure> {
    let metadata = std::fs::metadata(path).map_err(|_| {
        Failure::new(
            ErrorCode::MediaMissing,
            format!("Audio file not found: {}", path.display()),
        )
    })?;
    Ok((path.to_path_buf(), metadata.len(), metadata.modified().ok()))
}

pub(crate) fn pitch_and_intensity(sound: &Sound, options: &AnalysisOptions) -> Result<(Series, Series), Failure> {
    let (pitch, intensity) = sound.pitch_ac_and_intensity(&pitch_params(options), &intensity_params(options));
    let failed = |error: snappy_praat::Error| graph_failure(error.to_string());
    Ok((pitch.map_err(failed)?, intensity.map_err(failed)?))
}

pub(crate) fn intensity_params(o: &AnalysisOptions) -> IntensityParams {
    IntensityParams {
        minimum_pitch: o.pitch_floor_hz,
        time_step: o.time_step_s,
        subtract_mean: true,
    }
}

pub(crate) fn pitch_params(o: &AnalysisOptions) -> PitchParams {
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
    let key = (file_key(path)?, p.settings);
    let claim = analyses.claim(&key);
    check(cancel)?;
    if let Some(mut result) = analyses.cached(&key) {
        result.cached = true;
        result.compute_ms = started.elapsed().as_secs_f64() * 1000.0;
        return Ok(result);
    }
    let duration_ms = probed.result.duration_ms;
    let (sound, decoder) = analyses.sound(&key.0, duration_ms, cancel)?;
    check(cancel)?;
    let options = analysis_options(&p.settings);
    let (pitch, intensity) = pitch_and_intensity(&sound, &options)?;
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
    analyses.store(key.clone(), &result);
    drop(claim);
    Ok(result)
}

/// The `svg` method: the graph as an image file (F-BAT-04).
pub fn svg(p: &SvgParams, cancel: &AtomicI32, probes: &ProbeCache, analyses: &Analyses) -> Result<SvgResult, Failure> {
    let started = Instant::now();
    let params = AnalyzeParams {
        path: p.path.clone(),
        settings: p.settings,
    };
    let result = analyze(&params, cancel, probes, analyses)?;
    check(cancel)?;
    let track = Prosody {
        pitch_min_hz: result.pitch_min_hz,
        pitch_max_hz: result.pitch_max_hz,
        times_ms: result.times_ms,
        pitch_hz: result.pitch_hz,
        intensity: result.intensity,
    };
    let name = Path::new(&p.path).file_name().unwrap_or_default().to_string_lossy();
    let output = Path::new(&p.output_dir).join(format!("{}.svg", p.output_stem));
    std::fs::write(&output, graph_svg(&track, result.duration_ms, &name)).map_err(|e| graph_failure(e.to_string()))?;
    Ok(SvgResult {
        output: output.to_string_lossy().into_owned(),
        compute_ms: started.elapsed().as_secs_f64() * 1000.0,
    })
}
