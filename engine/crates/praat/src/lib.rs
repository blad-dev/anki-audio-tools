//! Praat 6.1.38, linked statically as parselmouth 0.4.7 builds it (SPEC D7): sounds from
//! Praat's own readers or from samples, `To Pitch (ac)`, `To Intensity` and the sine of a PitchTier,
//! with the results parselmouth gives (tests/goldens.rs).
//!
//! Praat keeps global state, so every call into it holds one process-wide lock.

use std::ffi::{c_char, c_int, CStr, CString};
use std::path::Path;
use std::ptr::NonNull;
use std::sync::{Mutex, MutexGuard};
use std::thread::ScopedJoinHandle;

mod ffi {
    use std::ffi::{c_char, c_int};

    #[repr(C)]
    pub struct SaePraatSound {
        _private: [u8; 0],
    }

    #[repr(C)]
    #[derive(Default)]
    pub struct SaePraatSoundInfo {
        pub channels: usize,
        pub frames: usize,
        pub sample_rate: f64,
        pub xmin: f64,
        pub xmax: f64,
    }

    #[repr(C)]
    pub struct SaePraatPitchParams {
        pub time_step: f64,
        pub pitch_floor: f64,
        pub pitch_ceiling: f64,
        pub max_candidates: c_int,
        pub very_accurate: c_int,
        pub silence_threshold: f64,
        pub voicing_threshold: f64,
        pub octave_cost: f64,
        pub octave_jump_cost: f64,
        pub voiced_unvoiced_cost: f64,
    }

    #[repr(C)]
    pub struct SaePraatSeries {
        pub times: *mut f64,
        pub values: *mut f64,
        pub len: usize,
    }

    extern "C" {
        pub fn sae_praat_sound_read(path: *const c_char, err: *mut c_char, err_len: usize) -> *mut SaePraatSound;
        pub fn sae_praat_sound_from_samples(
            channels: *const *const f64,
            channel_count: usize,
            frames: usize,
            sample_rate: f64,
            err: *mut c_char,
            err_len: usize,
        ) -> *mut SaePraatSound;
        pub fn sae_praat_sound_free(sound: *mut SaePraatSound);
        pub fn sae_praat_sound_info(sound: *const SaePraatSound, info: *mut SaePraatSoundInfo);
        pub fn sae_praat_sound_channel(sound: *const SaePraatSound, channel: usize) -> *const f64;
        pub fn sae_praat_pitch_ac(
            sound: *const SaePraatSound,
            params: *const SaePraatPitchParams,
            out: *mut SaePraatSeries,
            err: *mut c_char,
            err_len: usize,
        ) -> c_int;
        pub fn sae_praat_intensity(
            sound: *const SaePraatSound,
            minimum_pitch: f64,
            time_step: f64,
            subtract_mean: c_int,
            out: *mut SaePraatSeries,
            err: *mut c_char,
            err_len: usize,
        ) -> c_int;
        pub fn sae_praat_pitch_tier_sine(
            sound: *const SaePraatSound,
            time_step: f64,
            pitch_floor: f64,
            pitch_ceiling: f64,
            sample_rate: f64,
            out: *mut SaePraatSeries,
            err: *mut c_char,
            err_len: usize,
        ) -> c_int;
        pub fn sae_praat_series_free(series: *mut SaePraatSeries);
    }
}

static PRAAT: Mutex<()> = Mutex::new(());

fn praat() -> MutexGuard<'static, ()> {
    // A panic while holding the lock leaves Praat itself consistent: its calls catch errors.
    PRAAT.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

const ERR_LEN: usize = 1024;

/// Praat's error message.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error(pub String);

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

fn error_from(buffer: &[c_char; ERR_LEN]) -> Error {
    // SAFETY: the shim always NUL-terminates within ERR_LEN (and the buffer starts zeroed).
    let message = unsafe { CStr::from_ptr(buffer.as_ptr()) };
    Error(message.to_string_lossy().trim().to_owned())
}

/// `Sound: To Pitch (ac)` arguments. The defaults are parselmouth's `to_pitch_ac` defaults.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PitchParams {
    /// Seconds between frames; 0 lets Praat choose (0.75 / pitch_floor).
    pub time_step: f64,
    pub pitch_floor: f64,
    pub pitch_ceiling: f64,
    pub max_candidates: u32,
    pub very_accurate: bool,
    pub silence_threshold: f64,
    pub voicing_threshold: f64,
    pub octave_cost: f64,
    pub octave_jump_cost: f64,
    pub voiced_unvoiced_cost: f64,
}

impl Default for PitchParams {
    fn default() -> Self {
        Self {
            time_step: 0.0,
            pitch_floor: 75.0,
            pitch_ceiling: 600.0,
            max_candidates: 15,
            very_accurate: false,
            silence_threshold: 0.03,
            voicing_threshold: 0.45,
            octave_cost: 0.01,
            octave_jump_cost: 0.35,
            voiced_unvoiced_cost: 0.14,
        }
    }
}

/// `Sound: To Intensity` arguments.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct IntensityParams {
    pub minimum_pitch: f64,
    /// Seconds between frames; 0 lets Praat choose.
    pub time_step: f64,
    pub subtract_mean: bool,
}

/// `Sound: To Manipulation`, `Extract pitch tier` and `PitchTier: To Sound (sine)` arguments. The sine has the voice's
/// pitch and goes on through the unvoiced parts; without any voice its samples are NaN.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SineParams {
    pub time_step: f64,
    pub pitch_floor: f64,
    pub pitch_ceiling: f64,
    pub sample_rate: f64,
}

/// One value per analysis frame, at the frame's centre time in seconds.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Series {
    pub times: Vec<f64>,
    pub values: Vec<f64>,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SoundInfo {
    pub channels: usize,
    pub frames: usize,
    pub sample_rate: f64,
    pub xmin: f64,
    pub xmax: f64,
}

/// A Praat Sound.
pub struct Sound {
    raw: NonNull<ffi::SaePraatSound>,
    info: SoundInfo,
}

// SAFETY: the Sound is owned by this value alone, and every Praat call holds PRAAT.
unsafe impl Send for Sound {}
unsafe impl Sync for Sound {}

impl Sound {
    /// Reads a file with Praat's own readers: WAV, AIFF, NeXT/Sun, NIST, FLAC and MP3.
    /// Anything else (Ogg, MP4/m4a…) fails with Praat's "Not an audio file." message.
    pub fn read(path: &Path) -> Result<Sound, Error> {
        let text = path
            .to_str()
            .ok_or_else(|| Error(format!("Path is not UTF-8: {}", path.display())))?;
        let c_path = CString::new(text).map_err(|_| Error("Path contains a NUL byte.".to_owned()))?;
        let mut err = [0 as c_char; ERR_LEN];
        let _praat = praat();
        // SAFETY: valid NUL-terminated path and error buffer of ERR_LEN bytes.
        let raw = unsafe { ffi::sae_praat_sound_read(c_path.as_ptr(), err.as_mut_ptr(), ERR_LEN) };
        Self::wrap(raw, &err)
    }

    /// A Sound from planar samples (one slice per channel, all the same length), starting
    /// at time 0, as parselmouth's `Sound(values, sampling_frequency)`.
    pub fn from_samples(channels: &[&[f64]], sample_rate: f64) -> Result<Sound, Error> {
        let frames = channels.first().map_or(0, |c| c.len());
        if channels.iter().any(|c| c.len() != frames) {
            return Err(Error("All channels need the same number of samples.".to_owned()));
        }
        let pointers: Vec<*const f64> = channels.iter().map(|c| c.as_ptr()).collect();
        let mut err = [0 as c_char; ERR_LEN];
        let _praat = praat();
        // SAFETY: `pointers` holds channels.len() arrays of `frames` samples each.
        let raw = unsafe {
            ffi::sae_praat_sound_from_samples(
                pointers.as_ptr(),
                pointers.len(),
                frames,
                sample_rate,
                err.as_mut_ptr(),
                ERR_LEN,
            )
        };
        Self::wrap(raw, &err)
    }

    fn wrap(raw: *mut ffi::SaePraatSound, err: &[c_char; ERR_LEN]) -> Result<Sound, Error> {
        let raw = NonNull::new(raw).ok_or_else(|| error_from(err))?;
        let mut info = ffi::SaePraatSoundInfo::default();
        // SAFETY: raw is a live sound; the caller holds PRAAT.
        unsafe { ffi::sae_praat_sound_info(raw.as_ptr(), &mut info) };
        let info = SoundInfo {
            channels: info.channels,
            frames: info.frames,
            sample_rate: info.sample_rate,
            xmin: info.xmin,
            xmax: info.xmax,
        };
        Ok(Sound { raw, info })
    }

    pub fn info(&self) -> SoundInfo {
        self.info
    }

    /// The samples of one channel (0-based).
    pub fn channel(&self, channel: usize) -> &[f64] {
        assert!(channel < self.info.channels, "channel {channel} out of range");
        // SAFETY: Praat stores each channel as `frames` contiguous doubles, alive with self;
        // nothing changes them after creation.
        unsafe {
            let data = ffi::sae_praat_sound_channel(self.raw.as_ptr(), channel);
            std::slice::from_raw_parts(data, self.info.frames)
        }
    }

    /// `To Pitch (ac)`: the selected candidate's frequency per frame, 0 where unvoiced
    /// (parselmouth's `selected_array["frequency"]`).
    pub fn pitch_ac(&self, p: &PitchParams) -> Result<Series, Error> {
        let _praat = praat();
        self.pitch_ac_held(p)
    }

    /// `To Intensity`: dB per frame.
    pub fn intensity(&self, p: &IntensityParams) -> Result<Series, Error> {
        let _praat = praat();
        self.intensity_held(p)
    }

    /// Pitch on this thread and intensity on another, under one hold of the Praat lock (P5: a 60 s MP3
    /// takes ~94 ms instead of ~116). Both only read the Sound; Praat keeps its error text
    /// process-wide, so if both failed at once their messages could mix.
    pub fn pitch_ac_and_intensity(
        &self,
        pitch: &PitchParams,
        intensity: &IntensityParams,
    ) -> (Result<Series, Error>, Result<Series, Error>) {
        let _praat = praat();
        std::thread::scope(|scope| {
            let other = scope.spawn(|| self.intensity_held(intensity));
            let pitch = self.pitch_ac_held(pitch);
            (pitch, joined(other))
        })
    }

    /// [`Sound::pitch_ac_and_intensity`], with the PitchTier's sine on a third thread.
    pub fn pitch_ac_intensity_and_sine(
        &self,
        pitch: &PitchParams,
        intensity: &IntensityParams,
        sine: &SineParams,
    ) -> Result<(Series, Series, Vec<f64>), Error> {
        let _praat = praat();
        std::thread::scope(|scope| {
            let intensity = scope.spawn(|| self.intensity_held(intensity));
            let sine = scope.spawn(|| self.sine_held(sine));
            let pitch = self.pitch_ac_held(pitch);
            let (intensity, sine) = (joined(intensity), joined(sine));
            Ok((pitch?, intensity?, sine?.values))
        })
    }

    // The callers hold PRAAT.
    fn pitch_ac_held(&self, p: &PitchParams) -> Result<Series, Error> {
        let params = ffi::SaePraatPitchParams {
            time_step: p.time_step,
            pitch_floor: p.pitch_floor,
            pitch_ceiling: p.pitch_ceiling,
            max_candidates: c_int::try_from(p.max_candidates).unwrap_or(c_int::MAX),
            very_accurate: c_int::from(p.very_accurate),
            silence_threshold: p.silence_threshold,
            voicing_threshold: p.voicing_threshold,
            octave_cost: p.octave_cost,
            octave_jump_cost: p.octave_jump_cost,
            voiced_unvoiced_cost: p.voiced_unvoiced_cost,
        };
        self.series(|out, err| {
            // SAFETY: live sound, valid params, output and error buffer.
            unsafe { ffi::sae_praat_pitch_ac(self.raw.as_ptr(), &params, out, err, ERR_LEN) }
        })
    }

    fn intensity_held(&self, p: &IntensityParams) -> Result<Series, Error> {
        self.series(|out, err| {
            // SAFETY: live sound, valid output and error buffer.
            unsafe {
                ffi::sae_praat_intensity(
                    self.raw.as_ptr(),
                    p.minimum_pitch,
                    p.time_step,
                    c_int::from(p.subtract_mean),
                    out,
                    err,
                    ERR_LEN,
                )
            }
        })
    }

    fn sine_held(&self, p: &SineParams) -> Result<Series, Error> {
        self.series(|out, err| {
            // SAFETY: live sound, valid output and error buffer.
            unsafe {
                ffi::sae_praat_pitch_tier_sine(
                    self.raw.as_ptr(),
                    p.time_step,
                    p.pitch_floor,
                    p.pitch_ceiling,
                    p.sample_rate,
                    out,
                    err,
                    ERR_LEN,
                )
            }
        })
    }

    fn series(&self, call: impl FnOnce(*mut ffi::SaePraatSeries, *mut c_char) -> c_int) -> Result<Series, Error> {
        let mut out = ffi::SaePraatSeries {
            times: std::ptr::null_mut(),
            values: std::ptr::null_mut(),
            len: 0,
        };
        let mut err = [0 as c_char; ERR_LEN];
        if call(&mut out, err.as_mut_ptr()) == 0 {
            return Err(error_from(&err));
        }
        // SAFETY: on success the shim filled `len` times and values; we copy, then free them.
        let series = unsafe {
            Series {
                times: std::slice::from_raw_parts(out.times, out.len).to_vec(),
                values: std::slice::from_raw_parts(out.values, out.len).to_vec(),
            }
        };
        // SAFETY: allocated by the shim, freed once.
        unsafe { ffi::sae_praat_series_free(&mut out) };
        Ok(series)
    }
}

fn joined(analysis: ScopedJoinHandle<'_, Result<Series, Error>>) -> Result<Series, Error> {
    let stopped = |_| Err(Error("The analysis stopped unexpectedly.".to_owned()));
    analysis.join().unwrap_or_else(stopped)
}

impl std::fmt::Debug for Sound {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Sound").field("info", &self.info).finish()
    }
}

impl Drop for Sound {
    fn drop(&mut self) {
        let _praat = praat();
        // SAFETY: owned and freed once.
        unsafe { ffi::sae_praat_sound_free(self.raw.as_ptr()) };
    }
}
