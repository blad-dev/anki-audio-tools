//! Silero VAD (F-OPS-10) on sherpa-onnx's C API, fed as the original's `sherpa-onnx-vad` fed it: NOTES.md.

use std::ffi::{c_char, c_void, CString};
use std::io::Write;
use std::ops::Range;
use std::path::{Path, PathBuf};
use std::ptr::NonNull;
use std::sync::atomic::{AtomicI32, AtomicU32, Ordering};

use crate::NeuralError;

static MODEL: &[u8] = include_bytes!(env!("SNAPPY_SILERO_MODEL"));

/// The samples the model judges at once.
const WINDOW: usize = 512;
const MAX_SPEECH_SECONDS: f32 = 20.0;
const BUFFER_SECONDS: f32 = 60.0;

#[repr(C)]
struct ModelConfig {
    model: *const c_char,
    threshold: f32,
    min_silence_duration: f32,
    min_speech_duration: f32,
    window_size: i32,
    max_speech_duration: f32,
}

#[repr(C)]
struct Config {
    silero_vad: ModelConfig,
    sample_rate: i32,
    num_threads: i32,
    provider: *const c_char,
    debug: i32,
    ten_vad: ModelConfig,
}

#[repr(C)]
struct Segment {
    start: i32,
    samples: *mut f32,
    n: i32,
}

extern "C" {
    fn SherpaOnnxCreateVoiceActivityDetector(config: *const Config, buffer_seconds: f32) -> *const c_void;
    fn SherpaOnnxDestroyVoiceActivityDetector(detector: *const c_void);
    fn SherpaOnnxVoiceActivityDetectorAcceptWaveform(detector: *const c_void, samples: *const f32, n: i32);
    fn SherpaOnnxVoiceActivityDetectorEmpty(detector: *const c_void) -> i32;
    fn SherpaOnnxVoiceActivityDetectorFlush(detector: *const c_void);
    fn SherpaOnnxVoiceActivityDetectorFront(detector: *const c_void) -> *const Segment;
    fn SherpaOnnxVoiceActivityDetectorPop(detector: *const c_void);
    fn SherpaOnnxVoiceActivityDetectorReset(detector: *const c_void);
    fn SherpaOnnxDestroySpeechSegment(segment: *const Segment);
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SileroSettings {
    /// How sure the model must be that it hears speech, 0 to 1.
    pub threshold: f64,
    pub min_silence_seconds: f64,
    pub min_speech_seconds: f64,
}

/// The loaded model, for one clip after the other.
pub struct Silero {
    detector: NonNull<c_void>,
    settings: SileroSettings,
}

// SAFETY: a detector is not tied to the thread that made it; `&mut` keeps its calls one after the other.
unsafe impl Send for Silero {}

impl Drop for Silero {
    fn drop(&mut self) {
        // SAFETY: made by SherpaOnnxCreateVoiceActivityDetector and not used again.
        unsafe { SherpaOnnxDestroyVoiceActivityDetector(self.detector.as_ptr()) }
    }
}

impl Silero {
    pub const SAMPLE_RATE: u32 = 16_000;

    pub fn load(settings: SileroSettings) -> Result<Self, NeuralError> {
        // The library's own checks, which would print; 0.01 is below its limit once it is a float.
        let [threshold, silence, speech] = [
            settings.threshold,
            settings.min_silence_seconds,
            settings.min_speech_seconds,
        ]
        .map(|number| number as f32);
        if !(0.01..1.0).contains(&f64::from(threshold)) || silence <= 0.0 || speech <= 0.0 {
            return Err(NeuralError::Failed(
                "Silero VAD needs a threshold from 0.02 to below 1, and lengths above 0.".to_owned(),
            ));
        }
        let failed = || NeuralError::Failed("Could not start Silero VAD pause analysis.".to_owned());
        let file = ModelFile::write().map_err(|_| failed())?;
        let model = file.0.to_str().and_then(|path| CString::new(path).ok());
        let model = model.ok_or_else(failed)?;
        let none = ModelConfig {
            model: std::ptr::null(),
            threshold: 0.0,
            min_silence_duration: 0.0,
            min_speech_duration: 0.0,
            window_size: 0,
            max_speech_duration: 0.0,
        };
        let config = Config {
            silero_vad: ModelConfig {
                model: model.as_ptr(),
                threshold,
                min_silence_duration: silence,
                min_speech_duration: speech,
                window_size: WINDOW as i32,
                max_speech_duration: MAX_SPEECH_SECONDS,
            },
            sample_rate: Self::SAMPLE_RATE as i32,
            num_threads: 1,
            provider: c"cpu".as_ptr(),
            debug: 0,
            ten_vad: none,
        };
        // SAFETY: the config and its strings live until the call returns; the library copies them.
        let detector = unsafe { SherpaOnnxCreateVoiceActivityDetector(&config, BUFFER_SECONDS) };
        let detector = NonNull::new(detector.cast_mut()).ok_or_else(failed)?;
        Ok(Self { detector, settings })
    }

    pub fn settings(&self) -> SileroSettings {
        self.settings
    }

    /// Where in `samples` (16 kHz mono) there is speech, in order. Polls `cancel`.
    pub fn speech(&mut self, samples: &[i16], cancel: &AtomicI32) -> Result<Vec<Range<usize>>, NeuralError> {
        let mut hearing = self.hear();
        for piece in samples.chunks(WINDOW) {
            if cancel.load(Ordering::Relaxed) != 0 {
                return Err(NeuralError::Cancelled);
            }
            hearing.piece(piece);
        }
        Ok(hearing.finish())
    }

    /// Listens to a new clip that comes in pieces.
    pub fn hear(&mut self) -> Hearing<'_> {
        // SAFETY: the detector is alive, and `&mut self` keeps other calls away.
        unsafe { SherpaOnnxVoiceActivityDetectorReset(self.detector.as_ptr()) };
        Hearing {
            model: self,
            waiting: Vec::new(),
            found: Vec::new(),
        }
    }

    /// The line the program printed for a part with speech.
    pub fn printed(part: &Range<usize>) -> String {
        let seconds = |samples: usize| samples as f32 / Self::SAMPLE_RATE as f32;
        let start = seconds(part.start);
        format!("{start:.3} -- {:.3}", start + seconds(part.len()))
    }

    /// A sample as the program wrote it to its output.
    pub fn written(sample: i16) -> i16 {
        (f32::from(sample) / 32768.0 * 32767.0) as i16
    }
}

/// A clip that comes in pieces, 16 kHz mono.
pub struct Hearing<'a> {
    model: &'a mut Silero,
    waiting: Vec<i16>,
    found: Vec<Range<usize>>,
}

impl Hearing<'_> {
    /// The next piece, of any length; returns the speech found so far, in order. A part shows when it is over.
    pub fn piece(&mut self, samples: &[i16]) -> &[Range<usize>] {
        self.waiting.extend_from_slice(samples);
        // The program never fed the end of a clip: its last window, whole or not.
        let windows = self.waiting.len().saturating_sub(1) / WINDOW;
        for window in self.waiting.as_chunks::<WINDOW>().0.iter().take(windows) {
            let window = window.map(|sample| f32::from(sample) / 32768.0);
            // SAFETY: the detector is alive, `model` is borrowed mutably, and it copies the window.
            unsafe {
                let detector = self.model.detector.as_ptr();
                SherpaOnnxVoiceActivityDetectorAcceptWaveform(detector, window.as_ptr(), WINDOW as i32);
            }
            take_segments(self.model, &mut self.found);
        }
        self.waiting.drain(..windows * WINDOW);
        &self.found
    }

    pub fn finish(mut self) -> Vec<Range<usize>> {
        // SAFETY: as in `piece`.
        unsafe { SherpaOnnxVoiceActivityDetectorFlush(self.model.detector.as_ptr()) };
        take_segments(self.model, &mut self.found);
        self.found
    }
}

fn take_segments(model: &mut Silero, found: &mut Vec<Range<usize>>) {
    let detector = model.detector.as_ptr();
    // SAFETY: the detector is alive, `model` is borrowed mutably, and every segment is read before it is freed once.
    unsafe {
        while SherpaOnnxVoiceActivityDetectorEmpty(detector) == 0 {
            let segment = SherpaOnnxVoiceActivityDetectorFront(detector);
            let (start, n) = ((*segment).start as usize, (*segment).n as usize);
            found.push(start..start + n);
            SherpaOnnxDestroySpeechSegment(segment);
            SherpaOnnxVoiceActivityDetectorPop(detector);
        }
    }
}

/// The library only reads a model from a file; this one is there while it does.
struct ModelFile(PathBuf);

impl ModelFile {
    fn write() -> std::io::Result<Self> {
        static COUNT: AtomicU32 = AtomicU32::new(0);
        let count = COUNT.fetch_add(1, Ordering::Relaxed);
        Self::at(&std::env::temp_dir().join(format!("snappy-silero-{}-{count}.onnx", std::process::id())))
    }

    fn at(path: &Path) -> std::io::Result<Self> {
        let mut file = std::fs::File::create_new(path)?;
        let made = Self(path.to_owned());
        file.write_all(MODEL)?;
        Ok(made)
    }
}

impl Drop for ModelFile {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}
