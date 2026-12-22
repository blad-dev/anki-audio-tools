//! Safe wrapper over the C shim in `csrc/sae_media.c` (static FFmpeg 8.1.1).

use std::ffi::{c_char, c_int, c_void, CStr, CString};
use std::path::Path;
use std::sync::atomic::AtomicI32;

#[repr(C)]
struct SaeProbe {
    duration_us: i64,
    has_duration: i32,
    has_audio: i32,
    codec: [c_char; 32],
    sample_rate: i32,
    channels: i32,
    bit_rate: i64,
    bits_per_raw_sample: i32,
    sample_fmt: [c_char; 16],
}

#[repr(C)]
struct SaeRenderSpec {
    input: *const c_char,
    output: *const c_char,
    filters: *const c_char,
    encoder: *const c_char,
    muxer: *const c_char,
    bit_rate: i64,
    q: i32,
    sample_rate: i32,
    channels: i32,
    compression_level: i32,
    cancel: *const AtomicI32,
    read: Option<unsafe extern "C" fn(*mut c_void, *mut u8, c_int) -> c_int>,
    opaque: *mut c_void,
    log: Option<unsafe extern "C" fn(*mut c_void, *const c_char)>,
    log_opaque: *mut c_void,
}

#[repr(C)]
#[derive(Default)]
struct SaeRenderOut {
    samples_out: i64,
    sample_rate: i32,
}

#[repr(C)]
struct SaePcm {
    sample_rate: i32,
    channels: i32,
    frames: i64,
    planes: *mut *mut f64,
}

extern "C" {
    fn sae_quiet_logs();
    fn sae_decode(
        path: *const c_char,
        cancel: *const AtomicI32,
        out: *mut SaePcm,
        err: *mut c_char,
        errlen: c_int,
    ) -> c_int;
    fn sae_pcm_free(pcm: *mut SaePcm);
    fn sae_probe(path: *const c_char, out: *mut SaeProbe, err: *mut c_char, errlen: c_int) -> c_int;
    fn sae_render(spec: *const SaeRenderSpec, out: *mut SaeRenderOut, err: *mut c_char, errlen: c_int) -> c_int;
}

/// FFmpeg's AVERROR_EXIT, returned when a job was cancelled.
const AVERROR_EXIT: c_int = -(i32::from_le_bytes(*b"EXIT"));
const AVERROR_EOF: c_int = -(i32::from_le_bytes(*b"EOF "));

/// Fills the buffer from its start and says how much: 0 is the end, None stops the job as a cancel does.
pub type Reader<'a> = dyn FnMut(&mut [u8]) -> Option<usize> + 'a;

unsafe extern "C" fn read_from(opaque: *mut c_void, buf: *mut u8, size: c_int) -> c_int {
    // SAFETY: opaque is the `&mut Reader` that render_from() holds for the whole call, and buf has size bytes.
    let (reader, buf) = unsafe {
        (
            &mut *opaque.cast::<&mut Reader<'_>>(),
            std::slice::from_raw_parts_mut(buf, size as usize),
        )
    };
    match reader(buf) {
        Some(0) => AVERROR_EOF,
        Some(count) => count as c_int,
        None => AVERROR_EXIT,
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MediaError {
    Cancelled,
    Failed(String),
}

impl std::fmt::Display for MediaError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            MediaError::Cancelled => f.write_str("cancelled"),
            MediaError::Failed(message) => f.write_str(message),
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct Probe {
    pub duration_us: Option<i64>,
    pub has_audio: bool,
    pub codec: String,
    pub sample_rate: i32,
    pub channels: i32,
    pub bit_rate: i64,
    pub bits_per_raw_sample: i32,
    pub sample_fmt: String,
}

/// What `ffmpeg … -filter:a <filters> <codec args> <output>` would do, in-process.
pub struct RenderSpec<'a> {
    pub input: &'a Path,
    pub output: &'a Path,
    pub filters: &'a str,
    pub encoder: &'a str,
    pub muxer: Option<&'a str>,
    pub bit_rate: Option<u64>,
    pub q: Option<i32>,
    pub sample_rate: Option<u32>,
    pub channels: Option<u32>,
    pub compression_level: Option<i32>,
}

/// Silences FFmpeg's own logging; the engine reports errors through the protocol.
pub fn quiet_logs() {
    unsafe { sae_quiet_logs() }
}

fn c_path(path: &Path) -> Result<CString, MediaError> {
    CString::new(path.to_string_lossy().as_bytes()).map_err(|_| MediaError::Failed("path contains NUL".into()))
}

fn c_text(text: &str) -> Result<CString, MediaError> {
    CString::new(text).map_err(|_| MediaError::Failed("argument contains NUL".into()))
}

fn message(buf: &[c_char]) -> String {
    unsafe { CStr::from_ptr(buf.as_ptr()) }.to_string_lossy().into_owned()
}

pub fn probe(path: &Path) -> Result<Probe, MediaError> {
    let path = c_path(path)?;
    let mut out: SaeProbe = unsafe { std::mem::zeroed() };
    let mut err = [0 as c_char; 512];
    let ret = unsafe { sae_probe(path.as_ptr(), &mut out, err.as_mut_ptr(), err.len() as c_int) };
    if ret < 0 {
        return Err(MediaError::Failed(message(&err)));
    }
    Ok(Probe {
        duration_us: (out.has_duration != 0).then_some(out.duration_us),
        has_audio: out.has_audio != 0,
        codec: message(&out.codec),
        sample_rate: out.sample_rate,
        channels: out.channels,
        bit_rate: out.bit_rate,
        bits_per_raw_sample: out.bits_per_raw_sample,
        sample_fmt: message(&out.sample_fmt),
    })
}

/// Decoded samples, one Vec per channel, at the stream's own rate.
#[derive(Debug, Clone, PartialEq)]
pub struct Pcm {
    pub sample_rate: u32,
    pub channels: Vec<Vec<f64>>,
}

/// Decodes the first audio stream to doubles, as `ffmpeg -i IN -f f64le` (no resampling or
/// remixing; integer samples scaled to [-1, 1)). Polls `cancel`.
pub fn decode(path: &Path, cancel: &AtomicI32) -> Result<Pcm, MediaError> {
    let path = c_path(path)?;
    let mut raw: SaePcm = unsafe { std::mem::zeroed() };
    let mut err = [0 as c_char; 512];
    let ret = unsafe { sae_decode(path.as_ptr(), cancel, &mut raw, err.as_mut_ptr(), err.len() as c_int) };
    if ret == AVERROR_EXIT {
        return Err(MediaError::Cancelled);
    }
    if ret < 0 {
        return Err(MediaError::Failed(message(&err)));
    }
    // SAFETY: on success planes holds `channels` arrays of `frames` doubles, freed below.
    let channels = (0..raw.channels as usize)
        .map(|c| unsafe { std::slice::from_raw_parts(*raw.planes.add(c), raw.frames as usize) }.to_vec())
        .collect();
    let pcm = Pcm {
        sample_rate: raw.sample_rate as u32,
        channels,
    };
    unsafe { sae_pcm_free(&mut raw) };
    Ok(pcm)
}

/// Renders; returns the number of output samples and their rate. Polls `cancel`.
pub fn render(spec: &RenderSpec<'_>, cancel: &AtomicI32) -> Result<(i64, i32), MediaError> {
    render_input(spec, None, None, cancel)
}

/// Renders the WAV that `reader` gives, while it is still being made; `spec.input` is only its name.
pub fn render_from(
    spec: &RenderSpec<'_>,
    mut reader: &mut Reader<'_>,
    cancel: &AtomicI32,
) -> Result<(i64, i32), MediaError> {
    render_input(spec, Some(&mut reader), None, cancel)
}

/// What `ffmpeg -i IN -af silencedetect=noise=<noise>:d=<seconds> -f null -` prints about silences goes to `print`, line
/// by line and as soon as the filter says it. With a `reader` the clip comes from there; `input` only names it.
pub fn detect_silence(
    input: &Path,
    mut reader: Option<&mut Reader<'_>>,
    filter: &str,
    print: &mut dyn FnMut(String),
    cancel: &AtomicI32,
) -> Result<(), MediaError> {
    let spec = RenderSpec {
        input,
        output: Path::new("-"),
        filters: filter,
        encoder: "pcm_s16le",
        muxer: Some("null"),
        bit_rate: None,
        q: None,
        sample_rate: None,
        channels: None,
        compression_level: None,
    };
    let mut print = print;
    render_input(&spec, reader.as_mut(), Some(&mut print), cancel).map(drop)
}

unsafe extern "C" fn print_line(print: *mut c_void, text: *const c_char) {
    // SAFETY: print is the `&mut dyn FnMut` that detect_silence() holds for the whole call, and text ends with NUL.
    let (print, text) = unsafe { (&mut *print.cast::<&mut dyn FnMut(String)>(), CStr::from_ptr(text)) };
    print(text.to_string_lossy().trim_end().to_owned());
}

fn render_input(
    spec: &RenderSpec<'_>,
    reader: Option<&mut &mut Reader<'_>>,
    log: Option<&mut &mut dyn FnMut(String)>,
    cancel: &AtomicI32,
) -> Result<(i64, i32), MediaError> {
    let input = c_path(spec.input)?;
    let output = c_path(spec.output)?;
    let filters = c_text(spec.filters)?;
    let encoder = c_text(spec.encoder)?;
    let muxer = spec.muxer.map(c_text).transpose()?;
    let raw = SaeRenderSpec {
        input: input.as_ptr(),
        output: output.as_ptr(),
        filters: filters.as_ptr(),
        encoder: encoder.as_ptr(),
        muxer: muxer.as_ref().map_or(std::ptr::null(), |m| m.as_ptr()),
        bit_rate: spec.bit_rate.unwrap_or(0) as i64,
        q: spec.q.unwrap_or(-1),
        sample_rate: spec.sample_rate.unwrap_or(0) as i32,
        channels: spec.channels.unwrap_or(0) as i32,
        compression_level: spec.compression_level.unwrap_or(-1),
        cancel: cancel as *const AtomicI32,
        read: reader.is_some().then_some(read_from as _),
        opaque: reader.map_or(std::ptr::null_mut(), |r| std::ptr::from_mut(r).cast()),
        log: log.is_some().then_some(print_line as _),
        log_opaque: log.map_or(std::ptr::null_mut(), |print| std::ptr::from_mut(print).cast()),
    };
    let mut out = SaeRenderOut::default();
    let mut err = [0 as c_char; 512];
    let ret = unsafe { sae_render(&raw, &mut out, err.as_mut_ptr(), err.len() as c_int) };
    if ret == AVERROR_EXIT {
        return Err(MediaError::Cancelled);
    }
    if ret < 0 {
        return Err(MediaError::Failed(message(&err)));
    }
    Ok((out.samples_out, out.sample_rate))
}
