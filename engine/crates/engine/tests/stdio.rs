//! snappy-engine over stdio: each method as Python uses it.
//!
//! Reference outputs come from the ffmpeg/ffprobe CLI built from the same static libraries
//! (third_party/build_ffmpeg.sh), so "identical" means identical to the original's command lines.

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use serde_json::{json, Value};

fn tools() -> PathBuf {
    let prefix = std::env::var("SNAPPY_FFMPEG_PREFIX")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            let os = if cfg!(target_os = "macos") {
                "darwin"
            } else {
                std::env::consts::OS
            };
            Path::new(env!("CARGO_MANIFEST_DIR")).join(format!(
                "../../third_party/build/{}-{os}/prefix",
                std::env::consts::ARCH
            ))
        });
    prefix.join("bin")
}

fn ffmpeg(args: &[&str]) {
    let status = Command::new(tools().join("ffmpeg"))
        .args(["-nostdin", "-hide_banner", "-loglevel", "error", "-y"])
        .args(args)
        .status()
        .unwrap();
    assert!(status.success(), "ffmpeg {args:?}");
}

fn ffprobe_duration_ms(path: &Path) -> u64 {
    let out = Command::new(tools().join("ffprobe"))
        .args(["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0"])
        .arg(path)
        .output()
        .unwrap();
    let seconds: f64 = String::from_utf8(out.stdout).unwrap().trim().parse().unwrap();
    (seconds * 1000.0).round_ties_even() as u64
}

fn tone(dir: &Path, name: &str, seconds: f64, extra: &[&str]) -> PathBuf {
    let path = dir.join(name);
    let source = format!("sine=frequency=440:duration={seconds}");
    let mut args = vec!["-f", "lavfi", "-i", source.as_str()];
    args.extend_from_slice(extra);
    args.push(path.to_str().unwrap());
    ffmpeg(&args);
    path
}

/// A folder that is deleted at the end of its test.
struct TempDir(PathBuf);

impl std::ops::Deref for TempDir {
    type Target = Path;

    fn deref(&self) -> &Path {
        &self.0
    }
}

impl serde::Serialize for TempDir {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.0.serialize(serializer)
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn temp_dir(name: &str) -> TempDir {
    let dir = std::env::temp_dir().join(format!("snappy-stdio-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    TempDir(dir)
}

struct Engine {
    child: Child,
    stdin: Option<ChildStdin>,
    lines: mpsc::Receiver<Value>,
}

impl Engine {
    fn start_with(env: &[(&str, &str)]) -> Self {
        Self::launch(env).0
    }

    fn start() -> (Self, Value, Duration) {
        Self::launch(&[])
    }

    fn launch(env: &[(&str, &str)]) -> (Self, Value, Duration) {
        let mut command = Command::new(env!("CARGO_BIN_EXE_snappy-engine"));
        command.envs(env.iter().copied());
        Self::run(command)
    }

    fn run(mut command: Command) -> (Self, Value, Duration) {
        let started = Instant::now();
        let mut child = command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .unwrap();
        let stdout: ChildStdout = child.stdout.take().unwrap();
        let (tx, rx) = mpsc::channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                tx.send(serde_json::from_str::<Value>(&line).expect(&line)).unwrap();
            }
        });
        let stdin = child.stdin.take();
        let mut engine = Engine {
            child,
            stdin,
            lines: rx,
        };
        let ready = engine.next();
        (engine, ready, started.elapsed())
    }

    fn send(&mut self, message: Value) {
        let stdin = self.stdin.as_mut().unwrap();
        writeln!(stdin, "{message}").unwrap();
        stdin.flush().unwrap();
    }

    fn send_raw(&mut self, line: &str) {
        let stdin = self.stdin.as_mut().unwrap();
        writeln!(stdin, "{line}").unwrap();
        stdin.flush().unwrap();
    }

    fn next(&mut self) -> Value {
        self.lines.recv_timeout(Duration::from_secs(20)).expect("engine reply")
    }

    /// The next reply, skipping progress messages.
    fn next_reply(&mut self) -> Value {
        loop {
            let message = self.next();
            if message.get("progress").is_none() {
                return message;
            }
        }
    }

    fn call(&mut self, id: u64, method: &str, params: Value) -> Value {
        self.call_with_progress(id, method, params).1
    }

    /// The progress messages of a request, then its reply.
    fn call_with_progress(&mut self, id: u64, method: &str, params: Value) -> (Vec<Value>, Value) {
        self.send(json!({"id": id, "method": method, "params": params, "lane": "interactive"}));
        let mut progress = Vec::new();
        loop {
            let message = self.next();
            assert_eq!(message["id"], id, "{message}");
            match message.get("progress") {
                Some(value) => progress.push(value.clone()),
                None => return (progress, message),
            }
        }
    }
}

impl Drop for Engine {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[test]
fn engine_announces_protocol_one_and_its_methods() {
    let (_engine, ready, _) = Engine::start();
    assert_eq!(ready["event"], "ready");
    assert_eq!(ready["protocol"], 1);
    assert_eq!(ready["engine"], env!("CARGO_PKG_VERSION"));
    let capabilities: Vec<&str> = ready["capabilities"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c.as_str().unwrap())
        .collect();
    assert_eq!(
        capabilities,
        ["probe", "render", "analyze", "svg", "export", "warm", "stats", "health"]
    );
}

#[test]
fn probe_reports_what_ffprobe_reports() {
    let dir = temp_dir("probe");
    let stereo = tone(&dir, "stereo.mp3", 3.0, &["-ac", "2", "-ar", "48000", "-b:a", "96k"]);
    let wav = tone(&dir, "deep.wav", 1.25, &["-c:a", "pcm_s24le"]);
    let (mut engine, _, _) = Engine::start();

    let reply = engine.call(1, "probe", json!({"path": stereo}));
    let ok = &reply["ok"];
    assert_eq!(ok["duration_ms"], ffprobe_duration_ms(&stereo));
    assert_eq!(
        (
            ok["codec"].as_str(),
            ok["sample_rate"].as_u64(),
            ok["channels"].as_u64()
        ),
        (Some("mp3"), Some(48000), Some(2))
    );
    assert_eq!(
        (ok["bit_rate"].as_u64(), ok["sample_fmt"].as_str()),
        (Some(96000), Some("fltp"))
    );
    assert_eq!(ok["bits_per_raw_sample"], Value::Null);

    let ok = &engine.call(2, "probe", json!({"path": wav}))["ok"];
    assert_eq!(ok["duration_ms"], 1250);
    assert_eq!(
        (ok["codec"].as_str(), ok["bits_per_raw_sample"].as_u64()),
        (Some("pcm_s24le"), Some(24))
    );
}

/// FFmpeg gives every Ogg stream a random serial number (unless bitexact), so two CLI runs differ:
/// set the serial of each page to 0 and recompute its CRC. Everything else must stay identical.
fn normalize_ogg(mut bytes: Vec<u8>) -> Vec<u8> {
    fn crc(data: &[u8]) -> u32 {
        data.iter().fold(0u32, |mut crc, &byte| {
            crc ^= u32::from(byte) << 24;
            for _ in 0..8 {
                crc = if crc & 0x8000_0000 != 0 {
                    (crc << 1) ^ 0x04c1_1db7
                } else {
                    crc << 1
                };
            }
            crc
        })
    }
    let mut at = 0;
    while at < bytes.len() {
        assert_eq!(&bytes[at..at + 4], b"OggS", "Ogg page expected at byte {at}");
        let segments = bytes[at + 26] as usize;
        let body: usize = bytes[at + 27..at + 27 + segments].iter().map(|&n| n as usize).sum();
        let end = at + 27 + segments + body;
        bytes[at + 14..at + 18].fill(0);
        bytes[at + 22..at + 26].fill(0);
        let sum = crc(&bytes[at..end]);
        bytes[at + 22..at + 26].copy_from_slice(&sum.to_le_bytes());
        at = end;
    }
    bytes
}

/// Matroska writes random SegmentUID, TrackUID and TagTrackUID values (unless bitexact):
/// zero their payloads in the header, before the first Cluster.
fn normalize_webm(mut bytes: Vec<u8>) -> Vec<u8> {
    let header_end = bytes
        .windows(4)
        .position(|w| w == [0x1F, 0x43, 0xB6, 0x75])
        .expect("no Cluster");
    let mut at = 0;
    while at + 3 < header_end {
        if matches!(bytes[at..at + 2], [0x73, 0xA4] | [0x73, 0xC5] | [0x63, 0xC5]) {
            let size_byte = bytes[at + 2];
            let width = size_byte.leading_zeros() as usize + 1;
            assert_eq!(width, 1, "UID with a long size field at byte {at}");
            let size = (size_byte & 0x7F) as usize;
            bytes[at + 3..at + 3 + size].fill(0);
            at += 3 + size;
        } else {
            at += 1;
        }
    }
    bytes
}

/// The file bytes, with the random IDs FFmpeg's Ogg and Matroska muxers write set to fixed values.
fn comparable_bytes(path: &Path) -> Vec<u8> {
    let bytes = std::fs::read(path).unwrap();
    match path.extension().and_then(|e| e.to_str()) {
        Some("ogg" | "oga" | "opus") => normalize_ogg(bytes),
        Some("webm") => normalize_webm(bytes),
        _ => bytes,
    }
}

/// Renders `source` at 1.5x with the "source" format; see `assert_edit_matches_cli`.
/// It runs the `ffmpeg_equivalent`
/// command line through the FFmpeg CLI and checks that both files have the same bytes
/// (apart from the random stream IDs of Ogg and WebM, see `comparable_bytes`).
fn assert_render_matches_cli(engine: &mut Engine, id: u64, dir: &Path, source: &Path, expected_ext: &str) {
    assert_edit_matches_cli(
        engine,
        id,
        dir,
        source,
        expected_ext,
        json!([{"op": "speed", "speed": 1.5}]),
        ",asetpts=PTS-STARTPTS,atempo=1.500",
    );
}

/// Renders `source` with `steps` and the "source" format; the `-filter:a` chain must end
/// with `chain_tail`, and the bytes must match the CLI's for the reported command line.
fn assert_edit_matches_cli(
    engine: &mut Engine,
    id: u64,
    dir: &Path,
    source: &Path,
    expected_ext: &str,
    steps: Value,
    chain_tail: &str,
) {
    let out_dir = dir.join(format!("out{id}"));
    std::fs::create_dir_all(&out_dir).unwrap();
    let reply = engine.call(
        id,
        "render",
        json!({"source": source, "output_dir": out_dir, "output_stem": "result",
               "steps": steps, "format": "source"}),
    );
    let name = source.file_name().unwrap().to_str().unwrap();
    let ok = &reply["ok"];
    assert!(ok.is_object(), "{name}: {reply}");
    let output = PathBuf::from(ok["output"].as_str().unwrap());
    assert_eq!(output, out_dir.join(format!("result.{expected_ext}")), "{name}");
    assert_eq!(ok["format"], expected_ext, "{name}");

    let argv: Vec<String> = ok["ffmpeg_equivalent"]
        .as_array()
        .unwrap()
        .iter()
        .map(|a| a.as_str().unwrap().to_owned())
        .collect();
    assert_eq!(
        argv[..6],
        ["ffmpeg", "-y", "-i", source.to_str().unwrap(), "-vn", "-filter:a"],
        "{name}"
    );
    assert!(
        argv[6].starts_with("atrim=start=0.000:end=") && argv[6].ends_with(chain_tail),
        "{name}: {}",
        argv[6]
    );
    assert_eq!(argv.last().unwrap(), output.to_str().unwrap(), "{name}");
    let reference = dir.join(format!("reference{id}.{expected_ext}"));
    let mut cli: Vec<&str> = argv[1..argv.len() - 1].iter().map(String::as_str).collect();
    cli.push(reference.to_str().unwrap());
    ffmpeg(&cli);
    assert!(
        comparable_bytes(&output) == comparable_bytes(&reference),
        "{name}: bytes differ from the CLI ({})",
        argv.join(" ")
    );
    assert_eq!(ok["duration_ms"], ffprobe_duration_ms(&output), "{name}");
    assert!(ok["compute_ms"].as_f64().unwrap() > 0.0);
}

#[test]
fn render_speed_writes_the_same_bytes_as_the_originals_command_line() {
    let dir = temp_dir("render");
    let sources = [
        tone(&dir, "mono.mp3", 3.0, &["-metadata", "title=Tone"]),
        tone(&dir, "stereo.mp3", 3.0, &["-ac", "2", "-ar", "48000", "-b:a", "96k"]),
        tone(&dir, "clip.wav", 3.0, &[]),
        tone(&dir, "clip.m4a", 3.0, &["-c:a", "aac"]),
        tone(&dir, "clip.flac", 3.0, &[]),
    ];
    let (mut engine, _, _) = Engine::start();
    for (index, source) in sources.iter().enumerate() {
        let ext = source.extension().unwrap().to_str().unwrap();
        assert_render_matches_cli(&mut engine, 10 + index as u64, &dir, source, ext);
    }
}

#[test]
fn render_volume_and_speed_write_the_same_bytes_as_the_originals_command_line() {
    // F-OPS-05/07/09: trim, then volume, then atempo; Slower gives speeds below 1.
    let dir = temp_dir("render-edit");
    let mp3 = tone(&dir, "clip.mp3", 3.0, &["-b:a", "64k"]);
    let wav = tone(&dir, "clip.wav", 3.0, &["-ac", "2"]);
    let wav24 = tone(&dir, "clip24.wav", 3.0, &["-c:a", "pcm_s24le"]);
    let cases = [
        (
            json!([{"op": "volume", "db": -15.0}]),
            ",asetpts=PTS-STARTPTS,volume=-15.00dB",
        ),
        (
            json!([{"op": "volume", "db": 30.0}]),
            ",asetpts=PTS-STARTPTS,volume=30.00dB",
        ),
        (
            json!([{"op": "speed", "speed": 0.67}]),
            ",asetpts=PTS-STARTPTS,atempo=0.670",
        ),
        (
            json!([{"op": "volume", "db": 15.0}, {"op": "speed", "speed": 0.3}]),
            ",asetpts=PTS-STARTPTS,volume=15.00dB,atempo=0.500,atempo=0.600",
        ),
        (
            json!([{"op": "speed", "speed": 1.0}, {"op": "volume", "db": 0.0}]),
            ":end=3.000,asetpts=PTS-STARTPTS",
        ),
    ];
    let (mut engine, _, _) = Engine::start();
    for (index, (steps, tail)) in cases.iter().enumerate() {
        for (offset, (source, ext)) in [(&mp3, "mp3"), (&wav, "wav"), (&wav24, "wav")].into_iter().enumerate() {
            let id = 40 + 3 * index as u64 + offset as u64;
            assert_edit_matches_cli(&mut engine, id, &dir, source, ext, steps.clone(), tail);
        }
    }
}

#[test]
fn compress_writes_a_smaller_mp3_with_the_same_bytes_as_its_command_line() {
    // F-OPS-18: normal caps a 192 kbps 48 kHz stereo MP3 to 64 kbps, 32 kHz, mono.
    let dir = temp_dir("render-compress");
    let source = tone(&dir, "clip.mp3", 2.0, &["-ac", "2", "-ar", "48000", "-b:a", "192k"]);
    let (mut engine, _, _) = Engine::start();
    let reply = engine.call(
        1,
        "render",
        json!({"source": source, "output_dir": dir, "output_stem": "small", "format": "mp3",
               "steps": [{"op": "compress", "mode": "normal", "bitrate_kbps": 64, "sample_rate_hz": 32000, "channels": 1}]}),
    );
    let ok = &reply["ok"];
    assert_eq!(ok["format"], "mp3", "{reply}");
    let output = PathBuf::from(ok["output"].as_str().unwrap());
    let argv: Vec<String> = serde_json::from_value(ok["ffmpeg_equivalent"].clone()).unwrap();
    assert_eq!(argv[..5], ["ffmpeg", "-y", "-i", source.to_str().unwrap(), "-vn"]);
    assert_eq!(
        argv[5..argv.len() - 1],
        ["-codec:a", "libmp3lame", "-b:a", "64k", "-ar", "32000", "-ac", "1"]
    );
    let reference = dir.join("reference.mp3");
    let mut cli: Vec<&str> = argv[1..argv.len() - 1].iter().map(String::as_str).collect();
    cli.push(reference.to_str().unwrap());
    ffmpeg(&cli);
    assert!(
        std::fs::read(&output).unwrap() == std::fs::read(&reference).unwrap(),
        "{}",
        argv.join(" ")
    );
    assert!(std::fs::metadata(&output).unwrap().len() < std::fs::metadata(&source).unwrap().len());
}

#[test]
fn convert_takes_the_whole_clip() {
    // F-OPS-17: no filter, as in the original. 1.0004 s are 48019 samples; a cut at the duration in ms loses 19.
    let dir = temp_dir("render-convert");
    let source = tone(&dir, "clip.wav", 1.0004, &["-ac", "1", "-ar", "48000"]);
    let (mut engine, _, _) = Engine::start();
    let reply = engine.call(
        1,
        "render",
        json!({"source": source, "output_dir": dir, "output_stem": "converted", "format": "flac", "steps": []}),
    );
    let argv: Vec<String> = serde_json::from_value(reply["ok"]["ffmpeg_equivalent"].clone()).unwrap();
    assert_eq!(
        argv[..6],
        ["ffmpeg", "-y", "-i", source.to_str().unwrap(), "-vn", "-codec:a"]
    );
    let samples = |path: &str| {
        let wav = dir.join("decoded.wav");
        ffmpeg(&["-y", "-i", path, "-bitexact", wav.to_str().unwrap()]);
        std::fs::metadata(&wav).unwrap().len()
    };
    assert_eq!(
        samples(reply["ok"]["output"].as_str().unwrap()),
        samples(source.to_str().unwrap())
    );
}

#[test]
fn compress_refuses_audio_that_is_already_compact_and_writes_nothing() {
    let dir = temp_dir("render-compact");
    let source = tone(&dir, "clip.mp3", 1.0, &["-ac", "1", "-ar", "16000", "-b:a", "24k"]);
    let (mut engine, _, _) = Engine::start();
    let reply = engine.call(
        1,
        "render",
        json!({"source": source, "output_dir": dir, "output_stem": "small", "format": "mp3",
               "steps": [{"op": "compress", "mode": "aggressive", "bitrate_kbps": 40, "sample_rate_hz": 22050, "channels": 1}]}),
    );
    assert_eq!(reply["error"]["code"], "AQE-AUDIO-001", "{reply}");
    assert_eq!(
        reply["error"]["message"],
        "Audio is already compact for aggressive size reduction."
    );
    assert_eq!(reply["error"]["detail"], json!({"unchanged": true}));
    assert!(!dir.join("small.mp3").exists());
}

#[test]
fn region_edits_write_the_same_bytes_as_the_originals_command_line() {
    // F-OPS-21: the original named its input twice (-filter_complex); the engine splits it. Same samples, same file.
    let dir = temp_dir("render-region");
    let sources = [
        tone(&dir, "clip.mp3", 3.0, &["-b:a", "64k"]),
        tone(&dir, "clip.wav", 3.0, &["-ac", "2"]),
        tone(&dir, "clip24.wav", 3.0, &["-c:a", "pcm_s24le"]),
        tone(&dir, "clip.flac", 3.0, &[]),
        tone(&dir, "clip.m4a", 3.0, &["-c:a", "aac"]),
        tone(&dir, "clip.ogg", 3.0, &["-c:a", "libvorbis", "-b:a", "96k"]),
    ];
    let trim = |range: &str| format!("[0:a]atrim={range},asetpts=PTS-STARTPTS[out]");
    let cases = [
        (500, 1250, false, None),
        (0, 1250, false, Some(trim("start=1.250"))),
        (500, 60_000, false, Some(trim("end=0.500"))),
        (500, 1250, true, Some(trim("start=0.500:end=1.250"))),
    ];
    let (mut engine, _, _) = Engine::start();
    let mut id = 0;
    for source in &sources {
        let name = source.file_name().unwrap().to_str().unwrap();
        let ext = source.extension().unwrap().to_str().unwrap();
        for (start, end, keep, original) in &cases {
            id += 1;
            let reply = engine.call(
                id,
                "render",
                json!({"source": source, "output_dir": dir, "output_stem": format!("out{id}"), "format": "source",
                       "steps": [{"op": "region", "start_ms": start, "end_ms": end, "keep": keep}]}),
            );
            let ok = &reply["ok"];
            assert!(ok.is_object(), "{name}: {reply}");
            let output = PathBuf::from(ok["output"].as_str().unwrap());
            let argv: Vec<String> = serde_json::from_value(ok["ffmpeg_equivalent"].clone()).unwrap();
            let seconds = ffprobe_duration_ms(source) as f64 / 1000.0;
            let original = original.clone().unwrap_or_else(|| {
                format!(
                    "[0:a]atrim=start=0.000:end=0.500,asetpts=PTS-STARTPTS[a0];\
                     [0:a]atrim=start=1.250:end={seconds:.3},asetpts=PTS-STARTPTS[a1];[a0][a1]concat=n=2:v=0:a=1[out]"
                )
            });
            for (which, filter) in [
                ("own", ["-filter:a", &argv[6]].as_slice()),
                ("original", ["-filter_complex", &original, "-map", "[out]"].as_slice()),
            ] {
                let reference = dir.join(format!("{which}{id}.{ext}"));
                let mut cli = vec!["-i", source.to_str().unwrap(), "-vn"];
                cli.extend_from_slice(filter);
                cli.extend(argv[7..argv.len() - 1].iter().map(String::as_str));
                cli.push(reference.to_str().unwrap());
                ffmpeg(&cli);
                assert!(
                    comparable_bytes(&output) == comparable_bytes(&reference),
                    "{name} {start}-{end} keep={keep}: bytes differ from the {which} command ({})",
                    argv.join(" ")
                );
            }
        }
    }
}

#[test]
fn region_edits_that_would_change_nothing_or_everything_are_refused() {
    let dir = temp_dir("render-region-refused");
    let source = tone(&dir, "clip.wav", 1.0, &[]);
    let (mut engine, _, _) = Engine::start();
    for (id, start, end, keep, message) in [
        (1, 0, 1000, false, "Cannot delete the whole audio clip."),
        (2, 0, 5000, true, "Selection already covers the whole audio clip."),
        (3, 400, 400, false, "Select a region before deleting it."),
    ] {
        let reply = engine.call(
            id,
            "render",
            json!({"source": source, "output_dir": dir, "output_stem": "none", "format": "source",
                   "steps": [{"op": "region", "start_ms": start, "end_ms": end, "keep": keep}]}),
        );
        assert_eq!(reply["error"]["code"], "AQE-AUDIO-001", "{reply}");
        assert_eq!(reply["error"]["message"], message);
    }
    assert!(!dir.join("none.wav").exists());
}

/// The samples of a WAV written by ffmpeg or `deep-filter`, both 16-bit mono.
fn wav_samples(path: &Path) -> Vec<f64> {
    let bytes = std::fs::read(path).unwrap();
    let data = bytes.windows(4).position(|w| w == b"data").unwrap() + 8;
    let pairs = bytes[data..].as_chunks::<2>().0;
    pairs.iter().map(|b| f64::from(i16::from_le_bytes(*b))).collect()
}

fn denoise(source: &Path, dir: &Path, stem: &str, post_filter: bool) -> Value {
    json!({"source": source, "output_dir": dir, "output_stem": stem, "format": "source",
           "steps": [{"op": "denoise", "algorithm": "standard", "post_filter": post_filter, "limit_db": 12}]})
}

fn residual_dbfs(got: &[f64], want: &[f64]) -> f64 {
    let square: f64 = got.iter().zip(want).map(|(a, b)| (a - b).powi(2)).sum();
    20.0 * ((square / want.len() as f64).sqrt() / 32768.0).max(1e-12).log10()
}

fn file_names(dir: &Path) -> Vec<String> {
    let mut names: Vec<String> = std::fs::read_dir(dir)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().into_string().unwrap())
        .collect();
    names.sort();
    names
}

#[test]
fn denoise_gives_what_the_originals_deep_filter_gave() {
    // F-OPS-12, SPEC 8.3. The goldens are the program's own output: neural/tests/make_deep_filter_goldens.sh.
    let dir = temp_dir("denoise");
    let goldens = repo_path("engine/crates/neural/tests/goldens");
    let source = goldens.join("deep_filter_in.wav");
    let (mut engine, _, _) = Engine::start();
    for (id, post_filter, golden) in [(1, false, "deep_filter_plain.wav"), (2, true, "deep_filter_pf.wav")] {
        let stem = format!("clean{id}");
        let (progress, reply) = engine.call_with_progress(id, "render", denoise(&source, &dir, &stem, post_filter));
        let ok = &reply["ok"];
        let output = dir.join(format!("{stem}.wav"));
        assert_eq!(ok["output"], output.to_str().unwrap(), "{reply}");
        assert_eq!(ok["duration_ms"], ffprobe_duration_ms(&output));
        assert!(ok["model_ms"].as_f64().unwrap() > 0.0 && ok["model_ms"].as_f64() < ok["compute_ms"].as_f64());

        let (got, want) = (wav_samples(&output), wav_samples(&goldens.join(golden)));
        assert_eq!(got.len(), want.len(), "{golden}");
        let residual = residual_dbfs(&got, &want);
        assert!(residual <= -80.0, "{golden}: {residual:.1} dBFS");

        // The original's three programs, as its status line showed them.
        let programs: Vec<&str> = progress
            .iter()
            .map(|p| p["ffmpeg_equivalent"][0].as_str().unwrap())
            .collect();
        assert_eq!(programs, ["ffmpeg", "deep-filter", "ffmpeg"]);
        assert_eq!(ok["ffmpeg_equivalent"], progress[1]["ffmpeg_equivalent"]);
        let flagged = ok["ffmpeg_equivalent"].as_array().unwrap().contains(&json!("--pf"));
        assert_eq!(flagged, post_filter);
    }
    assert_eq!(
        file_names(&dir),
        ["clean1.wav", "clean2.wav"],
        "files between the stages stay"
    );
}

#[test]
fn denoise_gives_what_the_originals_rnnoise_gave() {
    // F-OPS-13, SPEC 8.3. The golden is the program's own output: neural/tests/make_rnnoise_goldens.sh.
    let dir = temp_dir("rnnoise");
    let goldens = repo_path("engine/crates/neural/tests/goldens");
    let (mut engine, _, _) = Engine::start();
    let rnnoise = |source: &Path, stem: &str| {
        let mut params = denoise(source, &dir, stem, true);
        params["steps"][0]["algorithm"] = json!("rnnoise");
        params
    };
    let source = goldens.join("deep_filter_in.wav");
    let (progress, reply) = engine.call_with_progress(1, "render", rnnoise(&source, "clean"));
    let output = dir.join("clean.wav");
    assert_eq!(reply["ok"]["output"], output.to_str().unwrap(), "{reply}");
    assert!(reply["ok"]["model_ms"].as_f64().unwrap() > 0.0);
    let (got, want) = (
        wav_samples(&output),
        wav_samples(&platform_golden("engine/crates/neural/tests/goldens", "rnnoise.wav")),
    );
    assert_eq!(got.len(), want.len());
    let residual = residual_dbfs(&got, &want);
    assert!(residual <= -80.0, "{residual:.1} dBFS");
    let argv = |index: usize| progress[index]["ffmpeg_equivalent"].clone();
    let (raw_in, raw_out) = (dir.join("clean_input_48k_mono.s16le"), dir.join("clean_denoised.s16le"));
    assert_eq!(
        argv(0),
        json!([
            "ffmpeg",
            "-y",
            "-i",
            source,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-f",
            "s16le",
            "-codec:a",
            "pcm_s16le",
            raw_in
        ])
    );
    assert_eq!(
        argv(1),
        json!(["rnnoise-cli", "denoise", "--input", raw_in, "--output", raw_out])
    );
    assert_eq!(reply["ok"]["ffmpeg_equivalent"], argv(1));
    assert_eq!(file_names(&dir), ["clean.wav"], "files between the stages stay");

    // Unlike with DeepFilterNet, the original kept the source's rate, channels and bitrate.
    let stereo = tone(&dir, "stereo.mp3", 1.0, &["-ar", "22050", "-ac", "2", "-b:a", "96k"]);
    let (progress, reply) = engine.call_with_progress(2, "render", rnnoise(&stereo, "kept"));
    assert_eq!(
        progress[2]["ffmpeg_equivalent"],
        json!([
            "ffmpeg",
            "-y",
            "-f",
            "s16le",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-i",
            dir.join("kept_denoised.s16le"),
            "-vn",
            "-codec:a",
            "libmp3lame",
            "-b:a",
            "96k",
            "-ar",
            "22050",
            "-ac",
            "2",
            dir.join("kept.mp3")
        ]),
        "{reply}"
    );
}

#[test]
fn denoise_with_dpdfnet_starts_afresh_for_every_clip() {
    // F-OPS-14, SPEC 8.3. The golden is the program's own output: neural/tests/make_dpdfnet_goldens.py. The program ran
    // once per clip, so a clip before leaves nothing behind in the model.
    let dir = temp_dir("dpdfnet");
    let goldens = repo_path("engine/crates/neural/tests/goldens");
    let source = goldens.join("dpdfnet_in.wav");
    let want = wav_samples(&goldens.join("dpdfnet_12.wav"));
    let (mut engine, _, _) = Engine::start();
    let warmed = engine.call(1, "warm", json!({"model": "dpdfnet", "post_filter": true}));
    assert_eq!(warmed["ok"], json!({}));
    assert_eq!(engine.call(2, "stats", json!({}))["ok"]["models"], json!(["dpdfnet"]));
    for id in [3, 4] {
        let stem = format!("clean{id}");
        let mut params = denoise(&source, &dir, &stem, true);
        params["steps"][0]["algorithm"] = json!("dpdfnet");
        let (progress, reply) = engine.call_with_progress(id, "render", params);
        let output = dir.join(format!("{stem}.wav"));
        assert_eq!(reply["ok"]["output"], output.to_str().unwrap(), "{reply}");
        let got = wav_samples(&output);
        assert_eq!(got.len(), want.len());
        let residual = residual_dbfs(&got, &want);
        assert!(residual <= -80.0, "clip {id}: {residual:.1} dBFS");
        let clean = dir.join(format!("{stem}_denoised.wav"));
        let command = json!(["dpdfnet", "enhance", "--attn-limit-db", "12", source, clean]);
        assert_eq!(progress.len(), 2);
        assert_eq!(progress[0]["ffmpeg_equivalent"], command);
        assert_eq!(reply["ok"]["ffmpeg_equivalent"], command);
    }
    assert_eq!(
        file_names(&dir),
        ["clean3.wav", "clean4.wav"],
        "files between the stages stay"
    );
}

#[test]
fn voice_only_gives_the_vocals_in_stereo_and_as_long_as_the_clip() {
    // F-OPS-15. The sound itself is compared with the original program's in neural/tests/spleeter.rs.
    let dir = temp_dir("voice_only");
    let source = repo_path("engine/crates/praat/tests/fixtures/vertrag_44k_stereo.mp3");
    let (mut engine, _, _) = Engine::start();
    let warmed = engine.call(1, "warm", json!({"model": "voice_only", "post_filter": true}));
    assert_eq!(warmed["ok"], json!({}));
    assert_eq!(
        engine.call(2, "stats", json!({}))["ok"]["models"],
        json!(["voice_only"])
    );
    let mut params = denoise(&source, &dir, "vocals", true);
    params["steps"][0]["algorithm"] = json!("voice_only");
    params["format"] = json!("wav");
    let (progress, reply) = engine.call_with_progress(3, "render", params);
    let output = dir.join("vocals.wav");
    assert_eq!(reply["ok"]["output"], output.to_str().unwrap(), "{reply}");
    let probe = |engine: &mut Engine, id, path: &Path| engine.call(id, "probe", json!({"path": path}))["ok"].clone();
    let (before, after) = (probe(&mut engine, 4, &source), probe(&mut engine, 5, &output));
    assert_eq!((&after["sample_rate"], &after["channels"]), (&json!(44_100), &json!(2)));
    let seconds = |of: &Value| of["duration_ms"].as_f64().unwrap() / 1000.0;
    assert!((seconds(&before) - seconds(&after)).abs() < 0.06, "{before} {after}");
    let loud = wav_samples(&output).iter().fold(0.0f64, |peak, s| peak.max(s.abs()));
    assert!((1000.0..30_000.0).contains(&loud), "{loud}");
    let (mixed, clean) = (dir.join("vocals_input_44k_stereo.wav"), dir.join("vocals_vocals.wav"));
    let command = |index: usize| progress[index]["ffmpeg_equivalent"].clone();
    assert_eq!(
        command(0),
        json!([
            "ffmpeg",
            "-y",
            "-i",
            source,
            "-vn",
            "-ac",
            "2",
            "-ar",
            "44100",
            "-codec:a",
            "pcm_s16le",
            mixed
        ])
    );
    assert_eq!(command(1)[0], "sherpa-spleeter");
    assert_eq!(command(2)[3], clean.to_str().unwrap());
    assert_eq!(reply["ok"]["ffmpeg_equivalent"], command(1));
    assert_eq!(file_names(&dir), ["vocals.wav"], "files between the stages stay");
}

#[test]
fn denoise_with_dpdfnet_keeps_the_level_of_a_stereo_clip() {
    // The original mixed down in floats, without ffmpeg's 3 dB off; the way back to stereo takes them off once.
    let dir = temp_dir("dpdfnet_stereo");
    let mono = repo_path("engine/crates/neural/tests/goldens/dpdfnet_in.wav");
    let bytes = std::fs::read(&mono).unwrap();
    let samples = wav_samples(&mono);
    let data = bytes.len() - samples.len() * 2;
    let mut twice = bytes[..data].to_vec();
    let rate = u32::from_le_bytes(twice[24..28].try_into().unwrap());
    let size = (samples.len() * 4) as u32;
    twice[4..8].copy_from_slice(&(data as u32 - 8 + size).to_le_bytes());
    twice[22..24].copy_from_slice(&2u16.to_le_bytes());
    twice[28..32].copy_from_slice(&(rate * 4).to_le_bytes());
    twice[32..34].copy_from_slice(&4u16.to_le_bytes());
    twice[data - 4..data].copy_from_slice(&size.to_le_bytes());
    for sample in bytes[data..].as_chunks::<2>().0 {
        twice.extend_from_slice(sample);
        twice.extend_from_slice(sample);
    }
    let stereo = dir.join("stereo.wav");
    std::fs::write(&stereo, twice).unwrap();
    let (mut engine, _, _) = Engine::start();
    let mut levels = Vec::new();
    for (id, source) in [(1, &mono), (2, &stereo)] {
        let mut params = denoise(source, &dir, &format!("clean{id}"), true);
        params["steps"][0]["algorithm"] = json!("dpdfnet");
        let reply = engine.call(id, "render", params);
        let output = PathBuf::from(reply["ok"]["output"].as_str().unwrap_or_else(|| panic!("{reply}")));
        let got = wav_samples(&output);
        levels.push((got.iter().map(|s| s.powi(2)).sum::<f64>() / got.len() as f64).sqrt());
    }
    let change = 20.0 * (levels[1] / levels[0]).log10();
    assert!(change.abs() < 0.3, "{change:.2} dB");
}

fn shorten_pauses(source: &Path, dir: &Path, stem: &str, preprocess: bool) -> Value {
    json!({"source": source, "output_dir": dir, "output_stem": stem, "format": "source",
           "steps": [{"op": "shorten_pauses", "detector": "silencedetect", "aggressiveness": "normal",
                      "threshold": -45, "min_silence_seconds": 0.3, "min_speech_seconds": 0.1,
                      "preprocess_denoise": preprocess, "limit_db": 12,
                      "artifacts": {"dir": dir.join("artifacts").join(stem), "created_at": "now",
                                    "config": {"output_format": "source"}}}]})
}

fn wav_44100(data: &[u8]) -> Vec<u8> {
    let mut bytes = b"RIFF".to_vec();
    bytes.extend((36 + data.len() as u32).to_le_bytes());
    bytes.extend(b"WAVEfmt \x10\0\0\0\x01\0\x01\0");
    bytes.extend(44100u32.to_le_bytes());
    bytes.extend(88200u32.to_le_bytes());
    bytes.extend(b"\x02\0\x10\0data");
    bytes.extend((data.len() as u32).to_le_bytes());
    bytes.extend(data);
    bytes
}

/// Two 440 Hz tones with 0.7 s of silence between them and 0.4 s after them, as 16-bit mono at 44.1 kHz.
fn tone_silence_tone() -> Vec<u8> {
    let sample = |index: u32| {
        let t = f64::from(index) / 44100.0;
        let loud = t < 0.6 || (1.3..2.0).contains(&t);
        let value = (2.0 * std::f64::consts::PI * 440.0 * t).sin() * if loud { 13000.0 } else { 0.0 };
        (value as i16).to_le_bytes()
    };
    (0..105_840).flat_map(sample).collect()
}

/// The first channel of any file, full scale being 1.
fn decoded(path: &Path) -> Vec<f64> {
    let never = std::sync::atomic::AtomicI32::new(0);
    let Ok(mut pcm) = snappy_media::decode(path, &never) else {
        panic!("{path:?} cannot be decoded")
    };
    pcm.channels.swap_remove(0)
}

fn pitch_hum(source: &Path, dir: &Path, stem: &str, mode: &str, settings: Value) -> Value {
    let step = json!({"op": "pitch_hum", "mode": mode, "settings": settings});
    json!({"source": source, "output_dir": dir, "output_stem": stem, "steps": [step], "format": "source"})
}

#[test]
fn pitch_hum_gives_what_the_original_gave() {
    // F-OPS-19, F-OPS-20. The goldens are made by the original's own code: tests/make_hum_goldens.py. Praat's numbers
    // differ in their last digits between platforms, which may round a sample the other way.
    let dir = temp_dir("hum");
    let bass = json!({
        "voice_range": "bass", "recording_condition": "noisy", "smoothness": "raw", "voice_lock": "loose"
    });
    let (mut engine, _, _) = Engine::start();
    let mut id = 0;
    for (case, file, settings) in [
        (
            "default",
            "vertrag_16k_mono.wav",
            json!({ "smoothness": "very_smooth" }),
        ),
        ("bass", "vertrag_44k_stereo.mp3", bass),
    ] {
        let source = repo_path("engine/crates/praat/tests/fixtures").join(file);
        for (mode, made) in [("direct", "pitch_hum.wav"), ("pitch_tier", "pitch_tier.wav")] {
            id += 1;
            let stem = format!("{case}_{mode}");
            let mut params = pitch_hum(&source, &dir, &stem, mode, graph_settings(settings.clone()));
            params["format"] = json!("wav");
            let (progress, reply) = engine.call_with_progress(id, "render", params);
            let output = dir.join(format!("{stem}.wav"));
            let command = json!([
                "ffmpeg",
                "-y",
                "-i",
                dir.join(made),
                "-vn",
                "-codec:a",
                "pcm_s16le",
                "-ar",
                "22050",
                "-ac",
                "1",
                output
            ]);
            assert_eq!(progress, [json!({ "ffmpeg_equivalent": command })], "{reply}");
            let ok = &reply["ok"];
            assert_eq!(ok["ffmpeg_equivalent"], command);
            assert_eq!(ok["output"], output.to_str().unwrap());
            assert_eq!(ok["duration_ms"], ffprobe_duration_ms(&output));
            assert_eq!(ok["model_ms"], Value::Null);
            let golden = platform_golden("engine/crates/engine/tests/goldens", &format!("hum_{stem}.flac"));
            let (got, want) = (decoded(&output), decoded(&golden));
            assert_eq!(got.len(), want.len(), "{stem}");
            let off = got
                .iter()
                .zip(&want)
                .map(|(g, w)| (g - w).abs() * 32768.0)
                .fold(0.0, f64::max);
            assert!(off <= 1.0, "{stem}: {off} steps of 16 bits");
            assert!(want.iter().any(|s| s.abs() > 0.1), "{stem} is silent");
        }
    }
    assert_eq!(file_names(&dir).len(), 4, "only the hums are left");
}

fn loudness(source: &Path, dir: &Path, stem: &str) -> Value {
    json!({
        "source": source, "output_dir": dir, "output_stem": stem,
        "steps": [{"op": "loudness"}], "format": "source",
    })
}

/// What ffmpeg's own meter says of a clip on two speakers: LUFS, and the true peak in dBFS.
fn measured(path: &Path) -> (f64, f64) {
    let out = Command::new(tools().join("ffmpeg"))
        .args(["-hide_banner", "-i"])
        .arg(path)
        .args(["-af", "loudnorm=dual_mono=true:print_format=json", "-f", "null", "-"])
        .output()
        .unwrap();
    let text = String::from_utf8_lossy(&out.stderr).into_owned();
    let said: Value = serde_json::from_str(&text[text.rfind('{').expect(&text)..=text.rfind('}').unwrap()]).unwrap();
    let number = |key: &str| said[key].as_str().unwrap().parse().unwrap();
    (number("input_i"), number("input_tp"))
}

#[test]
fn same_loudness_brings_every_clip_to_the_same_level() {
    let dir = temp_dir("loudness");
    let (mut engine, ..) = Engine::start();
    let real = repo_path("tests/e2e/fixtures/audio/forvo_Vertrag.ogg");
    let quiet = tone(&dir, "quiet.wav", 4.0, &["-af", "volume=-20dB"]);
    let loud = dir.join("loud.mp3");
    ffmpeg(&[
        "-stream_loop",
        "5",
        "-i",
        real.to_str().unwrap(),
        "-af",
        "volume=20dB",
        loud.to_str().unwrap(),
    ]);
    let long = dir.join("long.ogg");
    ffmpeg(&[
        "-stream_loop",
        "3",
        "-i",
        real.to_str().unwrap(),
        "-ac",
        "2",
        long.to_str().unwrap(),
    ]);
    for (id, source) in [quiet, loud, long].iter().enumerate() {
        let (before, _) = measured(source);
        let reply = engine.call(id as u64 + 1, "render", loudness(source, &dir, &format!("same{id}")));
        let ok = &reply["ok"];
        let output = PathBuf::from(ok["output"].as_str().unwrap_or_else(|| panic!("{reply}")));
        assert_eq!(output.extension(), source.extension());
        let (after, peak) = measured(&output);
        assert!((after + 16.0).abs() < 0.8, "{source:?}: from {before} to {after} LUFS");
        assert!(peak < 0.5, "{source:?}: a peak of {peak} dB");
        let (was, is) = (ffprobe_duration_ms(source), ffprobe_duration_ms(&output));
        assert!(was.abs_diff(is) < 60, "{was} ms became {is}");
        // Once more changes nothing, and says so.
        let again = engine.call(id as u64 + 10, "render", loudness(&output, &dir, "again"));
        assert_eq!(again["error"]["detail"]["unchanged"], json!(true), "{again}");
        // But a preset's next step gets its file.
        let mut step = loudness(&output, &dir, &format!("step{id}"));
        step["steps"][0]["always"] = json!(true);
        let made = engine.call(id as u64 + 20, "render", step);
        assert!(Path::new(made["ok"]["output"].as_str().unwrap()).is_file(), "{made}");
    }
    let silent = dir.join("silent.wav");
    ffmpeg(&["-f", "lavfi", "-i", "anullsrc", "-t", "1", silent.to_str().unwrap()]);
    let reply = engine.call(30, "render", loudness(&silent, &dir, "none"));
    assert_eq!(
        reply["error"]["message"],
        json!("There is no sound in this audio."),
        "{reply}"
    );
    assert!(!file_names(&dir)
        .iter()
        .any(|name| name.starts_with("none") || name.starts_with("again")));
}

#[test]
fn pitch_hum_keeps_every_source_format() {
    // SPEC C10: the original could not hum Ogg and Opus files, nor M4A, which Praat cannot read.
    let dir = temp_dir("hum-formats");
    let speech = repo_path("engine/crates/praat/tests/fixtures/vertrag_16k_mono.wav");
    let (mut engine, _, _) = Engine::start();
    let vorbis: &[&str] = &["-c:a", "libvorbis"];
    let opus: &[&str] = &["-c:a", "libopus"];
    for (id, (name, args, codec, rate)) in [
        ("a.mp3", &[][..], "mp3", 22_050),
        ("a.m4a", &[][..], "aac", 22_050),
        ("a.flac", &[][..], "flac", 22_050),
        ("vorbis.ogg", vorbis, "vorbis", 22_050),
        ("opus.ogg", opus, "opus", 24_000),
        ("a.opus", opus, "opus", 24_000),
        ("a.webm", opus, "opus", 24_000),
    ]
    .into_iter()
    .enumerate()
    {
        let source = dir.join(name);
        ffmpeg(&[&["-i", speech.to_str().unwrap()][..], args, &[source.to_str().unwrap()]].concat());
        let params = pitch_hum(&source, &dir, &format!("hum{id}"), "direct", graph_settings(json!({})));
        let reply = engine.call(id as u64 + 1, "render", params);
        let output = PathBuf::from(
            reply["ok"]["output"]
                .as_str()
                .unwrap_or_else(|| panic!("{name}: {reply}")),
        );
        assert_eq!(output.extension(), source.extension());
        let probed = engine.call(id as u64 + 100, "probe", json!({ "path": output }));
        assert_eq!(probed["ok"]["codec"], codec, "{name}: {probed}");
        let plays_at = if codec == "opus" { 48_000 } else { rate };
        assert_eq!(probed["ok"]["sample_rate"], plays_at, "{name}");
        assert_eq!(probed["ok"]["channels"], 1, "{name}");
        let asked = reply["ok"]["ffmpeg_equivalent"].as_array().unwrap();
        assert!(asked.contains(&json!(rate.to_string())), "{name}: {asked:?}");
        assert!(decoded(&output).iter().any(|s| s.abs() > 0.05), "{name} is silent");
    }
}

#[test]
fn pitch_hum_of_a_sound_without_voice_is_silent_and_of_none_fails() {
    let dir = temp_dir("hum-none");
    let silent = dir.join("silent.wav");
    std::fs::write(&silent, wav_44100(&vec![0; 88_200])).unwrap();
    let broken = dir.join("broken.wav");
    std::fs::write(&broken, b"not an audio file").unwrap();
    let (mut engine, _, _) = Engine::start();
    for (id, mode) in [(1, "direct"), (2, "pitch_tier")] {
        let stem = format!("hum_{mode}");
        let reply = engine.call(
            id,
            "render",
            pitch_hum(&silent, &dir, &stem, mode, graph_settings(json!({}))),
        );
        let samples = decoded(Path::new(reply["ok"]["output"].as_str().unwrap()));
        assert_eq!(samples.len(), 22_050);
        assert!(samples.iter().all(|s| *s == 0.0), "{mode}");
        let reply = engine.call(
            id + 10,
            "render",
            pitch_hum(&broken, &dir, "no", mode, graph_settings(json!({}))),
        );
        assert_eq!(reply["error"]["code"], "AQE-AUDIO-001", "{reply}");
    }
    assert!(!dir.join("no.wav").exists());
}

#[test]
fn shorten_pauses_does_what_its_commands_say() {
    // F-OPS-10, F-OPS-11, SPEC 8.2: every ffmpeg command of the manifest, given to ffmpeg itself, has the same result.
    let dir = temp_dir("pauses");
    let samples = dir.join("tones.wav");
    std::fs::write(&samples, wav_44100(&tone_silence_tone())).unwrap();
    let from = samples.to_str().unwrap();
    let (mut engine, _, _) = Engine::start();
    let codecs: [(&str, &[&str]); 4] = [
        ("mp3", &["-b:a", "128k"]),
        ("ogg", &["-codec:a", "libvorbis", "-ac", "2"]),
        ("flac", &[]),
        ("wav", &["-ar", "22050"]),
    ];
    for (id, (extension, codec)) in (1..).zip(codecs.into_iter().flat_map(|codec| [codec; 2])) {
        let preprocess = id % 2 == 0;
        let source = dir.join(format!("a clip.{extension}"));
        ffmpeg(&[&["-i", from], codec, &["-y", source.to_str().unwrap()]].concat());
        let stem = format!("short{id}");
        let (progress, reply) =
            engine.call_with_progress(id, "render", shorten_pauses(&source, &dir, &stem, preprocess));
        let output = dir.join(format!("{stem}.{extension}"));
        assert_eq!(reply["ok"]["output"], output.to_str().unwrap(), "{reply}");
        assert_eq!(reply["ok"]["model_ms"].is_null(), !preprocess);
        let duration = reply["ok"]["duration_ms"].as_u64().unwrap();
        assert!((1250..1420).contains(&duration), "{duration} ms");

        let run = dir.join("artifacts").join(&stem);
        let manifest: Value = serde_json::from_slice(&std::fs::read(run.join("manifest.json")).unwrap()).unwrap();
        let stages = manifest["stages"].as_array().unwrap();
        let names: Vec<&str> = stages.iter().map(|stage| stage["name"].as_str().unwrap()).collect();
        let mut want = vec!["render_working_original", "detect_silence", "render_final_output"];
        let final_output = format!("07_final_output.{extension}");
        let mut files = vec![
            "01_working_original.wav",
            "04_detected_pause_intervals.json",
            "04_detection_stderr.txt",
            "04_removed_intervals.json",
            "05_timeline.json",
            "06_filter_complex.ffscript",
            final_output.as_str(),
            "manifest.json",
        ];
        if preprocess {
            want.insert(1, "preprocess_pause_analysis_denoise");
            files.insert(1, "02_denoised_analysis.wav");
        }
        assert_eq!(names, want);
        assert_eq!(file_names(&run), files);
        assert_eq!(manifest["errors"], json!([]));
        assert_eq!(
            manifest["silence_intervals"].as_array().unwrap().len(),
            2,
            "{}",
            manifest["silence_intervals"]
        );
        assert_eq!(manifest["config"]["output_format"], "source");
        let shown: Vec<&Value> = progress.iter().map(|event| &event["ffmpeg_equivalent"]).collect();
        assert_eq!(shown, stages.iter().map(|stage| &stage["argv"]).collect::<Vec<_>>());

        for stage in stages.iter().filter(|stage| stage["argv"][0] == "ffmpeg") {
            let mut args: Vec<&str> = stage["argv"].as_array().unwrap()[1..]
                .iter()
                .map(|arg| arg.as_str().unwrap())
                .collect();
            let written = args.pop().unwrap();
            let again = dir.join(format!(
                "again{}",
                Path::new(written)
                    .extension()
                    .map_or(String::new(), |e| format!(".{}", e.display()))
            ));
            args.push(if written == "-" { "-" } else { again.to_str().unwrap() });
            let ran = Command::new(tools().join("ffmpeg")).args(&args).output().unwrap();
            let stderr = String::from_utf8_lossy(&ran.stderr);
            assert!(ran.status.success(), "{stderr}");
            if written == "-" {
                let silences = |text: &str| -> Vec<String> {
                    let lines = text
                        .lines()
                        .filter_map(|line| line.find("silence_").map(|at| line[at..].to_owned()));
                    lines.collect()
                };
                assert_eq!(silences(stage["stderr"].as_str().unwrap()), silences(&stderr));
                assert!(!silences(&stderr).is_empty());
            } else {
                assert_eq!(
                    comparable_bytes(Path::new(written)),
                    comparable_bytes(&again),
                    "{}",
                    stage["name"]
                );
            }
        }
    }
}

fn shorten_pauses_with_silero(source: &Path, dir: &Path, stem: &str, preprocess: bool) -> Value {
    let mut params = shorten_pauses(source, dir, stem, preprocess);
    let step = &mut params["steps"][0];
    step["detector"] = json!("silero_vad");
    step["threshold"] = json!(0.5);
    step["min_silence_seconds"] = json!(0.45);
    params
}

#[test]
fn shorten_pauses_keeps_the_speech_silero_hears() {
    // F-OPS-10, F-OPS-11. What Silero itself hears is compared with its program in crates/neural/tests/silero.rs.
    let dir = temp_dir("pauses-silero");
    let speech = repo_path("engine/crates/neural/tests/goldens/silero_in.wav");
    let source = dir.join("a clip.mp3");
    ffmpeg(&[
        "-i",
        speech.to_str().unwrap(),
        "-ar",
        "44100",
        "-ac",
        "2",
        "-y",
        source.to_str().unwrap(),
    ]);
    let (mut engine, _, _) = Engine::start();
    for (id, preprocess) in [(1, false), (2, true), (3, false)] {
        let stem = format!("short{id}");
        let (progress, reply) = engine.call_with_progress(
            id,
            "render",
            shorten_pauses_with_silero(&source, &dir, &stem, preprocess),
        );
        assert_eq!(
            reply["ok"]["output"],
            dir.join(format!("{stem}.mp3")).to_str().unwrap(),
            "{reply}"
        );
        assert!(reply["ok"]["model_ms"].as_f64().unwrap() > 0.0);
        // Four words of about 0.8 s, and 7 s of noise between them.
        let duration = reply["ok"]["duration_ms"].as_u64().unwrap();
        assert!((3000..3600).contains(&duration), "{duration} ms");

        let run = dir.join("artifacts").join(&stem);
        let manifest: Value = serde_json::from_slice(&std::fs::read(run.join("manifest.json")).unwrap()).unwrap();
        assert_eq!(manifest["operation"], "silero_vad_pause_removal");
        assert_eq!(manifest["pause_detection_parameters"]["algorithm"], "silero_vad");
        let stages = manifest["stages"].as_array().unwrap();
        let mut names = vec![
            "render_working_original",
            "prepare_silero_vad_input",
            "silero_vad_analysis",
            "render_final_output",
        ];
        let mut files = vec![
            "01_working_original.wav",
            "02_analysis_input.wav",
            "03_silero_vad_output.wav",
            "04_detected_pause_intervals.json",
            "04_removed_intervals.json",
            "04_silero_speech_intervals.json",
            "04_silero_vad_stderr.txt",
            "05_timeline.json",
            "06_filter_complex.ffscript",
            "07_final_output.mp3",
            "manifest.json",
        ];
        if preprocess {
            names.insert(1, "preprocess_pause_analysis_denoise");
            files.insert(2, "02_denoised_analysis.wav");
        }
        assert_eq!(
            stages
                .iter()
                .map(|stage| stage["name"].as_str().unwrap())
                .collect::<Vec<_>>(),
            names
        );
        assert_eq!(file_names(&run), files);
        let shown: Vec<&Value> = progress.iter().map(|event| &event["ffmpeg_equivalent"]).collect();
        assert_eq!(shown, stages.iter().map(|stage| &stage["argv"]).collect::<Vec<_>>());

        // The words as the program printed them, in the file and in the intervals.
        let printed = std::fs::read_to_string(run.join("04_silero_vad_stderr.txt")).unwrap();
        let printed: Vec<&str> = printed.lines().collect();
        assert!(
            printed[0].starts_with("VadModelConfig(silero_vad=SileroVadModelConfig("),
            "{}",
            printed[0]
        );
        assert!(printed.last().unwrap().starts_with("Saved to "));
        let speech: Value =
            serde_json::from_slice(&std::fs::read(run.join("04_silero_speech_intervals.json")).unwrap()).unwrap();
        let ms = |part: &Value, key: &str| part[key].as_f64().unwrap() / 1000.0;
        let lines = |parts: &Value| -> Vec<String> {
            let line = |part: &Value| format!("{:.3} -- {:.3}", ms(part, "start_ms"), ms(part, "end_ms"));
            parts.as_array().unwrap().iter().map(line).collect()
        };
        assert_eq!(printed[1..printed.len() - 1], lines(&speech));
        assert_eq!(speech.as_array().unwrap().len(), 4);
        assert_eq!(manifest["silence_intervals"].as_array().unwrap().len(), 5);

        for stage in stages.iter().filter(|stage| stage["argv"][0] == "ffmpeg") {
            let mut args: Vec<&str> = stage["argv"].as_array().unwrap()[1..]
                .iter()
                .map(|arg| arg.as_str().unwrap())
                .collect();
            let written = Path::new(args.pop().unwrap());
            let again = dir.join(format!("again.{}", written.extension().unwrap().display()));
            args.push(again.to_str().unwrap());
            ffmpeg(&args);
            assert_eq!(comparable_bytes(written), comparable_bytes(&again), "{}", stage["name"]);
        }
    }
    assert_eq!(
        engine.call(9, "stats", json!({}))["ok"]["models"],
        json!(["dpdfnet", "silero_vad"])
    );
}

#[test]
fn silero_is_warmed_and_refuses_a_threshold_its_program_refused() {
    let dir = temp_dir("pauses-silero-warm");
    let speech = repo_path("engine/crates/neural/tests/goldens/silero_in.wav");
    let (mut engine, _, _) = Engine::start();
    let warmed = engine.call(1, "warm", json!({"model": "silero_vad", "post_filter": false}));
    assert_eq!(warmed["ok"], json!({}));
    assert_eq!(
        engine.call(2, "stats", json!({}))["ok"]["models"],
        json!(["silero_vad"])
    );
    let mut params = shorten_pauses_with_silero(&speech, &dir, "refused", false);
    params["steps"][0]["threshold"] = json!(1.0);
    let reply = engine.call(3, "render", params);
    assert_eq!(reply["error"]["code"], "AQE-AUDIO-001", "{reply}");
    let message = reply["error"]["message"].as_str().unwrap();
    assert!(message.contains("threshold"), "{message}");
}

#[test]
fn shorten_pauses_goes_with_the_fields_volume_and_speed() {
    // F-OPS-05: the base file is cut, then what is left gets the volume and the speed.
    let dir = temp_dir("pauses-state");
    let source = dir.join("a.wav");
    std::fs::write(&source, wav_44100(&tone_silence_tone())).unwrap();
    let (mut engine, _, _) = Engine::start();
    for (id, preprocess) in [(1, false), (3, true)] {
        let cut = engine.call(
            id,
            "render",
            shorten_pauses(&source, &dir, &format!("cut{id}"), preprocess),
        );
        let mut both = shorten_pauses(&source, &dir, &format!("both{id}"), preprocess);
        let steps = both["steps"].as_array_mut().unwrap();
        steps.insert(0, json!({"op": "volume", "db": -6.0}));
        steps.insert(1, json!({"op": "speed", "speed": 2.0}));
        let both = engine.call(id + 1, "render", both);
        let ms = |reply: &Value| reply["ok"]["duration_ms"].as_f64().unwrap_or_else(|| panic!("{reply}"));
        assert!((ms(&both) - ms(&cut) / 2.0).abs() < 25.0, "{both} {cut}");
        let peak = |reply: &Value| {
            let samples = decoded(Path::new(reply["ok"]["output"].as_str().unwrap()));
            samples.iter().fold(0.0f64, |peak, sample| peak.max(sample.abs()))
        };
        assert!((peak(&both) / peak(&cut) - 0.5).abs() < 0.02);
    }
    let mut twice = shorten_pauses(&source, &dir, "twice", false);
    let step = twice["steps"][0].clone();
    twice["steps"].as_array_mut().unwrap().push(step);
    assert_eq!(engine.call(9, "render", twice)["error"]["code"], "AQE-ENGINE-PROTOCOL");
}

#[test]
fn shorten_pauses_keeps_no_folder_of_a_source_that_is_no_audio() {
    let dir = temp_dir("pauses_invalid");
    let source = dir.join("bad.wav");
    std::fs::write(&source, "not an audio file").unwrap();
    let (mut engine, _, _) = Engine::start();
    let reply = engine.call(1, "render", shorten_pauses(&source, &dir, "short", true));
    assert_eq!(reply["error"]["code"], "AQE-AUDIO-001", "{reply}");
    assert_eq!(file_names(&dir), ["bad.wav"]);
}

#[test]
fn denoise_keeps_the_sources_format() {
    // As the original encoded the program's WAV. It could not denoise Ogg files at all: Vorbis and Opus refuse the
    // 768 kbit/s it asked for, so those have the 128 kbit/s it used for an unknown rate.
    let dir = temp_dir("denoise-formats");
    let speech = repo_path("engine/crates/neural/tests/goldens/deep_filter_in.wav");
    let lossy = |codec, rate| vec!["-codec:a", codec, "-b:a", rate, "-ar", "48000", "-ac", "1"];
    let cases: [(&str, &[&str], Vec<&str>); 6] = [
        ("a.mp3", &[], lossy("libmp3lame", "768k")),
        ("a.m4a", &[], lossy("aac", "768k")),
        (
            "a.flac",
            &[],
            vec![
                "-codec:a",
                "flac",
                "-compression_level",
                "5",
                "-ar",
                "48000",
                "-ac",
                "1",
            ],
        ),
        ("a.ogg", &["-c:a", "libvorbis"], lossy("libvorbis", "128k")),
        ("a.opus", &["-c:a", "libopus"], lossy("libopus", "128k")),
        ("b.ogg", &["-c:a", "libopus"], lossy("libopus", "128k")),
    ];
    let (mut engine, _, _) = Engine::start();
    for (index, (name, extra, want)) in cases.into_iter().enumerate() {
        let source = dir.join(name);
        let mut args = vec!["-i", speech.to_str().unwrap(), "-ac", "2", "-ar", "48000"];
        args.extend_from_slice(extra);
        args.push(source.to_str().unwrap());
        ffmpeg(&args);
        let id = 1 + index as u64;
        let (progress, reply) =
            engine.call_with_progress(id, "render", denoise(&source, &dir, &format!("clean{id}"), true));
        let output = PathBuf::from(
            reply["ok"]["output"]
                .as_str()
                .unwrap_or_else(|| panic!("{name}: {reply}")),
        );
        assert_eq!(output.extension(), source.extension(), "{name}");
        let argv = progress[2]["ffmpeg_equivalent"].as_array().unwrap();
        assert_eq!(argv[5..argv.len() - 1], *json!(want).as_array().unwrap(), "{name}");
        assert!(ffprobe_duration_ms(&output) > 300, "{name}");
    }
}

#[test]
fn a_denoise_that_cannot_run_leaves_nothing_behind() {
    let dir = temp_dir("denoise-errors");
    let sources = temp_dir("denoise-errors-sources");
    let garbage = sources.join("garbage.wav");
    std::fs::write(&garbage, b"not an audio file").unwrap();
    let short = tone(&sources, "short.wav", 0.02, &[]);
    let long = tone(&sources, "long.wav", 60.0, &["-ar", "48000"]);
    let (mut engine, _, _) = Engine::start();

    let reply = engine.call(1, "render", denoise(&garbage, &dir, "a", true));
    assert_eq!(reply["error"]["code"], "AQE-AUDIO-001");
    assert!(
        reply["error"]["message"].as_str().unwrap().contains("Invalid data"),
        "{reply}"
    );

    let reply = engine.call(2, "render", denoise(&short, &dir, "b", true));
    assert_eq!(reply["error"]["message"], "The audio is too short for noise removal.");

    engine.send(json!({"id": 3, "method": "render", "lane": "interactive", "params": denoise(&long, &dir, "c", true)}));
    while engine.next()["progress"]["ffmpeg_equivalent"][0] != "deep-filter" {}
    engine.send(json!({"control": "cancel", "id": 3}));
    let cancelled = Instant::now();
    assert_eq!(engine.next_reply()["error"]["code"], "AQE-ENGINE-CANCELLED");
    assert!(
        cancelled.elapsed() < Duration::from_secs(1),
        "{:?}",
        cancelled.elapsed()
    );

    assert_eq!(file_names(&dir), Vec::<String>::new());
}

#[test]
fn a_warmed_model_stays_loaded_until_it_is_released() {
    let (mut engine, _, _) = Engine::start();
    let stats = |engine: &mut Engine, id| engine.call(id, "stats", json!({}))["ok"]["models"].clone();
    assert_eq!(stats(&mut engine, 1), json!([]));
    assert_eq!(
        engine.call(2, "warm", json!({"model": "standard", "post_filter": true}))["ok"],
        json!({})
    );
    assert_eq!(stats(&mut engine, 3), json!(["standard"]));
    engine.send(json!({"control": "release"}));
    assert_eq!(stats(&mut engine, 4), json!([]));
}

#[test]
fn two_health_checks_at_once_do_not_disturb_each_other() {
    // The window was closed during the first and opened again.
    let (mut engine, _, _) = Engine::start();
    engine.send(json!({"id": 1, "method": "health", "params": {}, "lane": "interactive"}));
    assert!(engine.next().get("progress").is_some());
    engine.send(json!({"id": 2, "method": "health", "params": {}, "lane": "interactive"}));
    for _ in 0..2 {
        let reply = engine.next_reply();
        for check in reply["ok"]["checks"].as_array().expect("checks") {
            assert_eq!(check["error"], Value::Null, "{check}");
        }
    }
}

#[test]
fn health_tests_every_codec_filter_and_model_and_leaves_nothing_behind() {
    // F-RUN-04.
    let (mut engine, _, _) = Engine::start();
    let (progress, reply) = engine.call_with_progress(1, "health", json!({}));
    let checks = reply["ok"]["checks"].as_array().expect("checks");
    let names: Vec<&str> = checks.iter().map(|check| check["name"].as_str().unwrap()).collect();
    assert_eq!(
        names,
        [
            "MP3",
            "M4A",
            "AAC",
            "WAV",
            "FLAC",
            "Ogg",
            "Opus",
            "WebM",
            "Loudness",
            "Pitch",
            "Pauses",
            "Silero VAD",
            "DeepFilterNet",
            "RNNoise",
            "DPDFNet",
            "Spleeter"
        ]
    );
    assert!(checks.iter().all(|check| check.get("error").is_none()), "{checks:?}");
    let told: Vec<&str> = progress.iter().filter_map(|update| update["check"].as_str()).collect();
    assert_eq!(told, names);
    assert_eq!(progress[0]["fraction"], 0.0);
    assert_eq!(engine.call(2, "stats", json!({}))["ok"]["models"], json!([]));
    let folder = std::env::temp_dir().join(format!("snappy-health-{}-1", engine.child.id()));
    assert!(!folder.exists());
}

#[test]
fn health_says_what_does_not_work_and_goes_on() {
    // Without a folder to write to, every part that writes a file fails.
    let mut engine = Engine::start_with(&[
        ("TMPDIR", "/dev/null/folder"), // not even root can make it
        ("TMP", "Z:\\no\\such"),
        ("TEMP", "Z:\\no\\such"),
    ]);
    let reply = engine.call(1, "health", json!({}));
    let checks = reply["ok"]["checks"].as_array().expect("checks");
    assert_eq!(checks.len(), 16);
    assert!(
        checks[0]["error"].as_str().is_some_and(|error| !error.is_empty()),
        "{checks:?}"
    );
    assert_eq!(engine.call(2, "stats", json!({}))["ok"]["jobs_running"], 0);
}

#[test]
fn render_reports_its_command_line_before_the_result() {
    // F-STA-01, C5: the status shows the equivalent command line while processing.
    let dir = temp_dir("render-progress");
    let source = tone(&dir, "clip.mp3", 1.0, &[]);
    let (mut engine, _, _) = Engine::start();
    let (progress, reply) = engine.call_with_progress(
        1,
        "render",
        json!({"source": source, "output_dir": dir, "output_stem": "out",
               "steps": [{"op": "volume", "db": 15.0}], "format": "source"}),
    );
    assert_eq!(progress.len(), 1, "{progress:?}");
    assert_eq!(progress[0]["ffmpeg_equivalent"], reply["ok"]["ffmpeg_equivalent"]);
}

#[test]
fn render_rejects_invalid_volume_and_duplicate_steps() {
    let dir = temp_dir("render-invalid");
    let source = tone(&dir, "clip.mp3", 1.0, &[]);
    let (mut engine, _, _) = Engine::start();
    for (id, steps) in [
        (1, json!([{"op": "volume", "db": "loud"}])),
        (2, json!([{"op": "volume", "db": 3.0}, {"op": "volume", "db": 3.0}])),
        (3, json!([{"op": "speed", "speed": 1.5}, {"op": "speed", "speed": 1.5}])),
        (4, json!([{"op": "speed", "speed": 0.0}])),
        (
            5,
            json!([{"op": "compress", "mode": "normal", "bitrate_kbps": 64, "sample_rate_hz": 32000, "channels": 1},
                   {"op": "speed", "speed": 1.5}]),
        ),
    ] {
        let reply = engine.call(
            id,
            "render",
            json!({"source": source, "output_dir": dir, "output_stem": "out", "steps": steps, "format": "mp3"}),
        );
        assert_eq!(reply["error"]["code"], "AQE-ENGINE-PROTOCOL", "{reply}");
    }
}

#[test]
fn render_speed_of_ogg_opus_and_webm_writes_the_same_bytes_as_the_originals_command_line() {
    // F-OPS-03/04 and C7: .ogg gets Opus for an Opus source, else Vorbis; .oga and .webm get
    // Vorbis for a Vorbis source, else Opus; .opus always gets Opus.
    let dir = temp_dir("render-ogg");
    let sources = [
        tone(&dir, "vorbis.ogg", 3.0, &["-c:a", "libvorbis", "-b:a", "96k"]),
        tone(
            &dir,
            "stereo-vorbis.ogg",
            3.0,
            &["-ac", "2", "-ar", "48000", "-c:a", "libvorbis"],
        ),
        tone(&dir, "opus-in.ogg", 3.0, &["-c:a", "libopus", "-b:a", "64k"]),
        tone(&dir, "flac-in.ogg", 3.0, &["-c:a", "flac"]),
        tone(&dir, "vorbis.oga", 3.0, &["-c:a", "libvorbis", "-f", "ogg"]),
        tone(&dir, "opus-in.oga", 3.0, &["-c:a", "libopus", "-f", "ogg"]),
        tone(&dir, "clip.opus", 3.0, &["-c:a", "libopus"]),
        tone(
            &dir,
            "stereo.opus",
            3.0,
            &["-ac", "2", "-c:a", "libopus", "-b:a", "96k"],
        ),
        tone(&dir, "clip.webm", 3.0, &["-c:a", "libopus"]),
        tone(&dir, "vorbis.webm", 3.0, &["-ac", "2", "-c:a", "libvorbis"]),
    ];
    let (mut engine, _, _) = Engine::start();
    for (index, source) in sources.iter().enumerate() {
        let ext = source.extension().unwrap().to_str().unwrap();
        assert_render_matches_cli(&mut engine, 20 + index as u64, &dir, source, ext);
    }
}

#[test]
fn a_newer_interactive_job_for_the_same_field_cancels_the_older_one() {
    let dir = temp_dir("cancel");
    let long = tone(&dir, "long.wav", 600.0, &[]);
    let short = tone(&dir, "short.mp3", 1.0, &[]);
    let (mut engine, _, _) = Engine::start();
    let render = |id: u64, source: &Path, stem: &str| {
        json!({"id": id, "method": "render", "lane": "interactive", "key": "note1:0",
               "params": {"source": source, "output_dir": dir, "output_stem": stem,
                          "steps": [{"op": "speed", "speed": 1.5}], "format": "mp3"}})
    };
    engine.send(render(1, &long, "old"));
    std::thread::sleep(Duration::from_millis(30));
    engine.send(render(2, &short, "new"));
    let mut replies = [engine.next_reply(), engine.next_reply()];
    replies.sort_by_key(|reply| reply["id"].as_u64());
    assert_eq!(replies[0]["error"]["code"], "AQE-ENGINE-CANCELLED", "{}", replies[0]);
    assert!(replies[1]["ok"]["output"].as_str().unwrap().ends_with("new.mp3"));
    assert!(!dir.join("old.mp3").exists(), "a cancelled job leaves no output");
}

#[test]
fn cancel_control_stops_a_running_job() {
    let dir = temp_dir("cancel-control");
    let long = tone(&dir, "long.wav", 600.0, &[]);
    let (mut engine, _, _) = Engine::start();
    engine.send(json!({"id": 5, "method": "render", "lane": "background",
                       "params": {"source": long, "output_dir": dir, "output_stem": "x",
                                  "steps": [{"op": "speed", "speed": 2.0}], "format": "source"}}));
    std::thread::sleep(Duration::from_millis(30));
    engine.send(json!({"control": "cancel", "id": 5}));
    let reply = engine.next_reply();
    assert_eq!(reply["error"]["code"], "AQE-ENGINE-CANCELLED", "{reply}");
}

#[test]
fn bad_input_gets_coded_errors_and_the_engine_keeps_serving() {
    let dir = temp_dir("errors");
    let garbage = dir.join("garbage.mp3");
    std::fs::write(&garbage, b"not audio at all").unwrap();
    let (mut engine, _, _) = Engine::start();

    engine.send_raw("{not json");
    let reply = engine.next();
    assert_eq!(
        (reply["id"].as_u64(), reply["error"]["code"].as_str()),
        (Some(0), Some("AQE-ENGINE-PROTOCOL"))
    );

    let reply = engine.call(2, "probe", json!({"path": dir.join("missing.mp3")}));
    assert_eq!(reply["error"]["code"], "AQE-MEDIA-001");
    let reply = engine.call(3, "probe", json!({"path": garbage}));
    assert_eq!(reply["error"]["code"], "AQE-AUDIO-001");
    let reply = engine.call(
        4,
        "render",
        json!({"source": garbage, "output_dir": dir, "output_stem": "g", "steps": [], "format": "source"}),
    );
    assert_eq!(reply["error"]["code"], "AQE-AUDIO-001");
    let reply = engine.call(5, "render", json!({"source": garbage}));
    assert_eq!(reply["error"]["code"], "AQE-ENGINE-PROTOCOL");

    let stats = engine.call(6, "stats", json!({}));
    assert!(stats["ok"]["rss_bytes"].as_u64().unwrap() > 0);
}

/// SPEC §8.4 #5. A disk that takes no more than 64 KB per file stands for a full one: writing fails halfway.
#[cfg(unix)]
#[test]
fn a_full_disk_fails_the_job_and_leaves_no_half_file() {
    let dir = temp_dir("full");
    let source = tone(&dir, "tone.wav", 3.0, &[]);
    let speech = repo_path("engine/crates/neural/tests/goldens/deep_filter_in.wav");
    let before = file_names(&dir);
    let mut command = Command::new("sh");
    command.args([
        "-c",
        "trap '' XFSZ; ulimit -f 128; exec \"$0\"",
        env!("CARGO_BIN_EXE_snappy-engine"),
    ]);
    let (mut engine, _, _) = Engine::run(command);
    let speed = json!({
        "source": source, "output_dir": dir, "output_stem": "slow", "format": "source",
        "steps": [{"op": "speed", "factor": 0.8}]
    });
    for (id, params) in [
        (1, speed),
        (2, denoise(&speech, &dir, "clean", true)),
        (3, shorten_pauses(&speech, &dir, "short", true)),
    ] {
        let reply = engine.call(id, "render", params);
        assert!(reply["error"]["code"].is_string(), "{id}: {reply}");
        let mut left = file_names(&dir);
        left.retain(|name| name != "artifacts"); // F-OPS-11: a failed run keeps its manifest
        assert_eq!(left, before, "{id} left something behind: {reply}");
    }
}

#[test]
fn engine_exits_when_stdin_closes_and_on_shutdown() {
    let (mut engine, _, _) = Engine::start();
    engine.stdin = None;
    let started = Instant::now();
    while engine.child.try_wait().unwrap().is_none() {
        assert!(started.elapsed() < Duration::from_secs(2), "engine outlived its stdin");
        std::thread::sleep(Duration::from_millis(5));
    }

    let (mut engine, _, _) = Engine::start();
    engine.send(json!({"control": "shutdown"}));
    let started = Instant::now();
    while engine.child.try_wait().unwrap().is_none() {
        assert!(started.elapsed() < Duration::from_secs(2), "engine ignored shutdown");
        std::thread::sleep(Duration::from_millis(5));
    }
}

#[test]
fn engine_is_ready_within_30_ms_and_idles_under_30_mb() {
    // P11 and the idle half of P9; release builds are measured strictly by scripts/dev.py perf.
    let mut times = Vec::new();
    for _ in 0..5 {
        let (mut engine, _, elapsed) = Engine::start();
        times.push(elapsed);
        let rss = engine.call(1, "stats", json!({}))["ok"]["rss_bytes"].as_u64().unwrap();
        // Windows counts the whole mapped debug build, 43 MB; windows.yml holds the release build to the limit there.
        if !(cfg!(windows) && cfg!(debug_assertions)) {
            assert!(rss < 30 * 1024 * 1024, "idle RSS {rss}");
        }
    }
    times.sort();
    assert!(
        times[2] < Duration::from_millis(90),
        "median start {:?} (3x slack over 30 ms)",
        times[2]
    );
}

const DEFAULT_GRAPH: &str = r#"{"voice_range": "general", "recording_condition": "auto", "smoothness": "balanced",
    "voice_lock": "balanced", "connect_short_dropouts_ms": 240}"#;

fn graph_settings(overrides: Value) -> Value {
    let mut settings: Value = serde_json::from_str(DEFAULT_GRAPH).unwrap();
    for (key, value) in overrides.as_object().unwrap() {
        settings[key] = value.clone();
    }
    settings
}

/// A golden that differs between platforms: SNAPPY_PLATFORM_GOLDENS names a folder with those made anew on another one
/// (make_hum_goldens.py, make_rnnoise_goldens.sh).
fn platform_golden(folder: &str, name: &str) -> PathBuf {
    std::env::var_os("SNAPPY_PLATFORM_GOLDENS")
        .map(|made| PathBuf::from(made).join(name))
        .filter(|path| path.exists())
        .unwrap_or_else(|| repo_path(folder).join(name))
}

fn repo_path(relative: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..").join(relative)
}

/// What analyze must give for a Sound: Praat's series through the original's postprocessing
/// (both proven against the original by the praat and ops goldens).
fn expected_analysis(sound: &snappy_praat::Sound, settings: &Value) -> Value {
    let settings: snappy_protocol::GraphSettings = serde_json::from_value(settings.clone()).unwrap();
    let o = snappy_ops::graph::analysis_options(&settings);
    let pitch = sound
        .pitch_ac(&snappy_praat::PitchParams {
            time_step: o.time_step_s,
            pitch_floor: o.pitch_floor_hz,
            pitch_ceiling: o.pitch_ceiling_hz,
            max_candidates: o.max_number_of_candidates,
            silence_threshold: o.silence_threshold,
            voicing_threshold: o.voicing_threshold,
            octave_cost: o.octave_cost,
            octave_jump_cost: o.octave_jump_cost,
            voiced_unvoiced_cost: o.voiced_unvoiced_cost,
            ..Default::default()
        })
        .unwrap();
    let intensity = sound
        .intensity(&snappy_praat::IntensityParams {
            minimum_pitch: o.pitch_floor_hz,
            time_step: o.time_step_s,
            subtract_mean: true,
        })
        .unwrap();
    let p = snappy_ops::graph::prosody(
        &pitch.times,
        &pitch.values,
        &intensity.times,
        &intensity.values,
        &settings,
    );
    json!({"pitch_min_hz": p.pitch_min_hz, "pitch_max_hz": p.pitch_max_hz, "times_ms": p.times_ms,
           "pitch_hz": p.pitch_hz, "intensity": p.intensity})
}

fn series(ok: &Value) -> Value {
    json!({"pitch_min_hz": ok["pitch_min_hz"], "pitch_max_hz": ok["pitch_max_hz"], "times_ms": ok["times_ms"],
           "pitch_hz": ok["pitch_hz"], "intensity": ok["intensity"]})
}

#[test]
fn analyze_reads_wav_flac_and_mp3_with_praat_as_the_original_did() {
    let (mut engine, _, _) = Engine::start();
    for (id, name, overrides) in [
        (1, "vertrag_16k_mono.wav", json!({})),
        (
            2,
            "vertrag_22k_mono.flac",
            json!({"smoothness": "smooth", "voice_lock": "loose"}),
        ),
        (
            3,
            "vertrag_44k_stereo.mp3",
            json!({"smoothness": "very_smooth", "voice_range": "bass"}),
        ),
    ] {
        let path = repo_path(&format!("engine/crates/praat/tests/fixtures/{name}"));
        let settings = graph_settings(overrides);
        let reply = engine.call(id, "analyze", json!({"path": path, "settings": settings}));
        let ok = &reply["ok"];
        assert_eq!(ok["decoder"], "praat", "{reply}");
        assert_eq!(ok["cached"], false);
        assert_eq!(ok["duration_ms"], ffprobe_duration_ms(&path), "{name}");
        let sound = snappy_praat::Sound::read(&path).unwrap();
        assert_eq!(series(ok), expected_analysis(&sound, &settings), "{name}");
        let voiced = ok["pitch_hz"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|p| p.is_number())
            .count();
        assert!(voiced > 20, "{name}: {voiced} voiced frames");
    }
    // where the committed Praat goldens hold (x86_64), the whole chain equals the original's run
    if cfg!(target_arch = "x86_64") {
        let goldens: Value = serde_json::from_str(
            &std::fs::read_to_string(repo_path("engine/crates/ops/tests/goldens/graph.json")).unwrap(),
        )
        .unwrap();
        let case = &goldens["cases"][0];
        assert_eq!(case["name"], "vertrag_16k_mono.wav");
        let path = repo_path("engine/crates/praat/tests/fixtures/vertrag_16k_mono.wav");
        let reply = engine.call(4, "analyze", json!({"path": path, "settings": case["settings"]}));
        assert_eq!(series(&reply["ok"]), case["expected"]);
    }
}

#[test]
fn analyze_decodes_what_praat_cannot_read_with_ffmpeg() {
    let dir = temp_dir("analyze-ffmpeg");
    let ogg = repo_path("tests/e2e/fixtures/audio/forvo_Vertrag.ogg");
    let m4a = dir.join("vertrag.m4a");
    ffmpeg(&[
        "-i",
        ogg.to_str().unwrap(),
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        m4a.to_str().unwrap(),
    ]);
    let (mut engine, _, _) = Engine::start();
    for (id, path) in [(1, &ogg), (2, &m4a)] {
        let settings = graph_settings(json!({"smoothness": "smooth"}));
        let reply = engine.call(id, "analyze", json!({"path": path, "settings": settings}));
        let ok = &reply["ok"];
        assert_eq!(ok["decoder"], "ffmpeg", "{reply}");
        assert_eq!(ok["duration_ms"], ffprobe_duration_ms(path));
        let pcm = snappy_media::decode(path, &std::sync::atomic::AtomicI32::new(0)).unwrap();
        let planes: Vec<&[f64]> = pcm.channels.iter().map(Vec::as_slice).collect();
        let sound = snappy_praat::Sound::from_samples(&planes, f64::from(pcm.sample_rate)).unwrap();
        assert_eq!(series(ok), expected_analysis(&sound, &settings), "{}", path.display());
        let voiced: Vec<f64> = ok["pitch_hz"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(Value::as_f64)
            .collect();
        assert!(voiced.len() > 50, "{}", path.display());
        assert!(voiced.iter().all(|f| (75.0..=500.0).contains(f)), "{}", path.display());
    }
}

#[test]
fn analyze_results_are_cached_per_file_and_settings() {
    let dir = temp_dir("analyze-cache");
    let path = dir.join("clip.wav");
    std::fs::copy(
        repo_path("engine/crates/praat/tests/fixtures/vertrag_16k_mono.wav"),
        &path,
    )
    .unwrap();
    let (mut engine, _, _) = Engine::start();
    let settings = graph_settings(json!({}));
    let first = engine.call(1, "analyze", json!({"path": path, "settings": settings}));
    let again = engine.call(2, "analyze", json!({"path": path, "settings": settings}));
    assert_eq!(
        (first["ok"]["cached"].as_bool(), again["ok"]["cached"].as_bool()),
        (Some(false), Some(true))
    );
    assert_eq!(series(&first["ok"]), series(&again["ok"]));
    let other = graph_settings(json!({"connect_short_dropouts_ms": 0}));
    let changed = engine.call(3, "analyze", json!({"path": path, "settings": other}));
    assert_eq!(changed["ok"]["cached"], false);
    // a new file at the same path (another size and mtime) is analysed anew
    std::thread::sleep(Duration::from_millis(20));
    ffmpeg(&[
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=220:duration=0.8",
        path.to_str().unwrap(),
    ]);
    let replaced = engine.call(4, "analyze", json!({"path": path, "settings": settings}));
    assert_eq!(replaced["ok"]["cached"], false, "{replaced}");
    assert_eq!(replaced["ok"]["duration_ms"], 800);
    let tone: Vec<f64> = replaced["ok"]["pitch_hz"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(Value::as_f64)
        .collect();
    assert!(tone.iter().all(|f| (f - 220.0).abs() < 1.0), "{tone:?}");
}

#[test]
fn a_click_during_the_same_background_analysis_waits_for_it_instead_of_analysing_twice() {
    let dir = temp_dir("analyze-join");
    let clip = tone(&dir, "clip.mp3", 20.0, &[]);
    let (mut engine, _, _) = Engine::start();
    let settings = graph_settings(json!({}));
    for (id, lane) in [(1, "background"), (2, "interactive")] {
        engine.send(json!({"id": id, "method": "analyze", "lane": lane,
                           "params": {"path": clip, "settings": settings}}));
    }
    let replies = [engine.next_reply(), engine.next_reply()];
    let cached = replies.iter().filter(|r| r["ok"]["cached"] == true).count();
    assert_eq!(cached, 1, "one analysis, one cache hit");
    assert_eq!(series(&replies[0]["ok"]), series(&replies[1]["ok"]));
}

#[test]
fn svg_draws_the_analysis_into_a_file_titled_after_the_clip() {
    let dir = temp_dir("svg");
    let wav = repo_path("engine/crates/praat/tests/fixtures/vertrag_16k_mono.wav");
    let settings = graph_settings(json!({"voice_range": "low"}));
    let (mut engine, _, _) = Engine::start();
    let track = engine.call(1, "analyze", json!({"path": wav, "settings": settings}))["ok"].clone();
    let params = json!({"path": wav, "settings": settings, "output_dir": dir, "output_stem": "clip__aqe_viz_1"});
    let made = engine.call(2, "svg", params);
    let output = PathBuf::from(made["ok"]["output"].as_str().unwrap());
    assert_eq!(output, dir.join("clip__aqe_viz_1.svg"));
    let image = std::fs::read_to_string(&output).unwrap();
    let column = |name: &str| track[name].as_array().unwrap().iter();
    let drawn = snappy_ops::graph::Prosody {
        pitch_min_hz: track["pitch_min_hz"].as_f64(),
        pitch_max_hz: track["pitch_max_hz"].as_f64(),
        times_ms: column("times_ms").map(|v| v.as_i64().unwrap()).collect(),
        pitch_hz: column("pitch_hz").map(Value::as_f64).collect(),
        intensity: column("intensity").map(|v| v.as_f64().unwrap()).collect(),
    };
    let duration_ms = track["duration_ms"].as_u64().unwrap();
    assert_eq!(
        image,
        snappy_ops::svg::graph_svg(&drawn, duration_ms, "vertrag_16k_mono.wav")
    );
    let gone = json!({"path": dir.join("no.ogg"), "settings": settings, "output_dir": dir, "output_stem": "x"});
    assert_eq!(engine.call(3, "svg", gone)["error"]["code"], "AQE-MEDIA-001");
    let nowhere = json!({"path": wav, "settings": settings, "output_dir": dir.join("no"), "output_stem": "x"});
    assert_eq!(engine.call(4, "svg", nowhere)["error"]["code"], "AQE-GRAPH-001");
}

/// F-EXP: each step writes what the original's command line did.
#[test]
fn export_steps_write_what_the_originals_commands_write() {
    let dir = temp_dir("export");
    let voice = repo_path("engine/crates/praat/tests/fixtures/vertrag_16k_mono.wav");
    let voice = voice.to_str().unwrap();
    let stereo = tone(&dir, "tone.mp3", 0.4, &["-ac", "2", "-ar", "48000"]);
    let stereo = stereo.to_str().unwrap();
    let path = |name: &str| dir.join(name).to_str().unwrap().to_owned();
    let same = |ours: &str, theirs: &str| {
        assert!(
            std::fs::read(path(ours)).unwrap() == std::fs::read(path(theirs)).unwrap(),
            "{ours} differs from {theirs}"
        );
    };
    let (mut engine, _, _) = Engine::start();
    let mut id = 0;
    let mut export = |params: Value| {
        id += 1;
        engine.call(id, "export", params)
    };

    let loudnorm = "loudnorm=I=-16:TP=-1.5:LRA=11";
    let mp3 = ["-codec:a", "libmp3lame", "-q:a", "4"];
    let stage = ["-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le"];
    for (index, source) in [voice, stereo].into_iter().enumerate() {
        let name = |kind: &str| path(&format!("{kind}{index}"));
        let entry = export(json!({"make": "entry", "source": source, "output": name("entry") + ".mp3"}));
        assert_eq!(entry["ok"], json!({}), "{entry}");
        let reference = name("ref-entry") + ".mp3";
        ffmpeg(&[&["-i", source, "-vn", "-filter:a", loudnorm][..], &mp3, &[&reference]].concat());
        same(&format!("entry{index}.mp3"), &format!("ref-entry{index}.mp3"));

        for (kind, filter) in [("plain", None), ("loud", Some(loudnorm))] {
            let output = name(kind) + ".wav";
            let made =
                export(json!({"make": "clip", "source": source, "output": output, "normalize": filter.is_some()}));
            assert_eq!(made["ok"], json!({}), "{made}");
            let reference = name(&format!("ref-{kind}")) + ".wav";
            let filter: Vec<&str> = filter.iter().flat_map(|f| ["-filter:a", *f]).collect();
            ffmpeg(&[&["-i", source, "-vn"][..], &filter, &stage, &[&reference]].concat());
            same(&format!("{kind}{index}.wav"), &format!("ref-{kind}{index}.wav"));
        }
    }

    // 0.255 s is 11245.5 samples: the silence is rounded as ffmpeg's -t does.
    let quiet = ["-af", "volume=0", "-t", "0.255", "-ac", "2", "-c:a", "pcm_s16le"];
    tone(&dir, "silence.wav", 1.0, &quiet);
    let parts = ["plain0.wav", "silence.wav", "plain1.wav"].map(path);
    let inputs: Vec<&str> = parts.iter().flat_map(|part| ["-i", part]).collect();
    let concat = ["-filter_complex", "concat=n=3:v=0:a=1"];
    ffmpeg(&[&inputs[..], &concat, &mp3, &[&path("ref-joined.mp3")]].concat());
    let clips = [path("plain0.wav"), path("plain1.wav")];
    let joined =
        export(json!({"make": "join", "clips": clips, "output": path("joined.mp3"), "silence_seconds": 0.255}));
    assert_eq!(joined["ok"], json!({}), "{joined}");
    same("joined.mp3", "ref-joined.mp3");

    let missing = export(json!({"make": "entry", "source": path("gone.ogg"), "output": path("x.mp3")}));
    assert_eq!(missing["error"]["code"], "AQE-MEDIA-001", "{missing}");
    let gone =
        export(json!({"make": "join", "clips": [path("gone.wav")], "output": path("y.mp3"), "silence_seconds": 0}));
    assert_eq!(gone["error"]["code"], "AQE-AUDIO-001", "{gone}");
    assert!(!dir.join("y.mp3").exists());
}

#[test]
fn analyze_errors_are_coded_as_the_originals() {
    let dir = temp_dir("analyze-errors");
    let text = dir.join("notes.mp3");
    std::fs::write(&text, "not audio").unwrap();
    let wav = repo_path("engine/crates/praat/tests/fixtures/vertrag_16k_mono.wav");
    let (mut engine, _, _) = Engine::start();
    let settings = graph_settings(json!({}));
    let missing = engine.call(
        1,
        "analyze",
        json!({"path": dir.join("gone.ogg"), "settings": settings}),
    );
    assert_eq!(missing["error"]["code"], "AQE-MEDIA-001", "{missing}");
    let broken = engine.call(2, "analyze", json!({"path": text, "settings": settings}));
    assert_eq!(broken["error"]["code"], "AQE-GRAPH-001", "{broken}");
    let too_long = graph_settings(json!({"connect_short_dropouts_ms": 501}));
    let invalid = engine.call(3, "analyze", json!({"path": wav, "settings": too_long}));
    assert_eq!(invalid["error"]["code"], "AQE-ENGINE-PROTOCOL", "{invalid}");
    let unknown = graph_settings(json!({"voice_range": "tenor"}));
    let invalid = engine.call(4, "analyze", json!({"path": wav, "settings": unknown}));
    assert_eq!(invalid["error"]["code"], "AQE-ENGINE-PROTOCOL", "{invalid}");
    assert_eq!(
        engine.call(5, "analyze", json!({"path": wav, "settings": settings}))["ok"]["decoder"],
        "praat"
    );
}

/// A clip of two halves joined byte by byte, as `cat a.mp3 b.mp3` does.
fn joined(dir: &Path, name: &str, halves: [&[&str]; 2]) -> PathBuf {
    let extension = name.rsplit('.').next().unwrap();
    let mut bytes = Vec::new();
    for (index, extra) in halves.iter().enumerate() {
        bytes.extend(std::fs::read(tone(dir, &format!("half{index}.{extension}"), 1.0, extra)).unwrap());
    }
    let path = dir.join(name);
    std::fs::write(&path, bytes).unwrap();
    path
}

#[test]
fn a_clip_that_changes_its_channels_and_rate_midway_can_be_edited_and_drawn() {
    let dir = temp_dir("joined");
    let plain: &[&str] = &["-write_xing", "0", "-id3v2_version", "0"];
    let mono = [plain, &["-ac", "1", "-ar", "44100"]].concat();
    let stereo = [plain, &["-ac", "2", "-ar", "48000"]].concat();
    let mp3 = joined(&dir, "joined.mp3", [&mono, &stereo]);
    let aac = joined(
        &dir,
        "joined.aac",
        [&["-ac", "2", "-ar", "44100"], &["-ac", "1", "-ar", "22050"]],
    );
    let (mut engine, _, _) = Engine::start();
    for (id, source) in [(1, &mp3), (2, &aac)] {
        let edit = json!({"source": source, "output_dir": dir, "output_stem": format!("louder{id}"), "format": "wav",
                          "steps": [{"op": "volume", "db": 3.0}]});
        let reply = engine.call(id, "render", edit);
        let ms = reply["ok"]["duration_ms"].as_u64().unwrap_or_else(|| panic!("{reply}"));
        assert!((1950..2150).contains(&ms), "{reply}");
        // the second half is there, and not silent
        let samples = wav_samples(Path::new(reply["ok"]["output"].as_str().unwrap()));
        let tail = &samples[samples.len() * 3 / 4..samples.len() * 7 / 8];
        assert!(tail.iter().any(|sample| sample.abs() > 1000.0), "{}", source.display());
    }
    let reply = engine.call(
        3,
        "analyze",
        json!({"path": aac, "settings": graph_settings(json!({}))}),
    );
    let times = reply["ok"]["times_ms"].as_array().unwrap_or_else(|| panic!("{reply}"));
    assert!(times.last().unwrap().as_f64().unwrap() > 1800.0);
}

#[test]
fn an_edit_keeps_the_end_of_a_clip_whose_length_is_guessed() {
    // Raw AAC says no length: FFmpeg guesses it from the bit rate of the start, here noise before a quiet second half.
    let dir = temp_dir("guessed");
    let path = dir.join("guessed.aac");
    let mut noise = 1_u32;
    let mut sample = |index: u32| {
        noise = noise.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        if index < 20 * 44100 {
            ((noise >> 16) as i32 % 20000 - 10000) as i16
        } else {
            0
        }
    };
    let data: Vec<u8> = (0..80 * 44100).flat_map(|index| sample(index).to_le_bytes()).collect();
    let wav = dir.join("guessed.wav");
    std::fs::write(&wav, wav_44100(&data)).unwrap();
    ffmpeg(&[
        "-y",
        "-i",
        wav.to_str().unwrap(),
        "-b:a",
        "64k",
        "-f",
        "adts",
        path.to_str().unwrap(),
    ]);
    let (mut engine, _, _) = Engine::start();
    assert!(
        ffprobe_duration_ms(&path) < 70_000,
        "the guess is not short: the test proves nothing"
    );
    let probed = engine.call(1, "probe", json!({"path": path}))["ok"]["duration_ms"]
        .as_u64()
        .unwrap();
    assert!((79_900..80_200).contains(&probed), "{probed}");
    let edit = json!({"source": path, "output_dir": dir, "output_stem": "louder", "format": "wav",
                      "steps": [{"op": "volume", "db": 1.0}]});
    let ms = engine.call(2, "render", edit)["ok"]["duration_ms"].as_u64().unwrap();
    assert!((79_900..80_200).contains(&ms), "{ms}");
}

#[test]
fn high_resolution_and_surround_clips_convert_to_mp3() {
    let dir = temp_dir("high-resolution");
    let (mut engine, _, _) = Engine::start();
    for (id, (name, extra)) in [("high.flac", ["-ar", "96000"]), ("surround.m4a", ["-ac", "6"])]
        .iter()
        .enumerate()
    {
        let source = tone(&dir, name, 1.0, extra);
        let convert = json!({"source": source, "output_dir": dir, "output_stem": format!("out{id}"), "format": "mp3", "steps": []});
        let reply = engine.call(id as u64 + 1, "render", convert);
        assert_eq!(reply["ok"]["format"], "mp3", "{reply}");
    }
}

#[test]
fn a_wav_that_promises_far_more_sound_than_it_has_is_drawn_as_long_as_it_is() {
    let dir = temp_dir("promises");
    let source = tone(&dir, "whole.wav", 3.0, &["-ac", "1", "-ar", "22050"]);
    let bytes = std::fs::read(&source).unwrap();
    let at = bytes.windows(4).position(|w| w == b"data").unwrap() + 4;
    let (mut engine, _, _) = Engine::start();
    // a program that writes to a pipe, one that was stopped, a download that broke off (drawn with silence for the rest,
    // as the original drew it), and "to the end of the file"
    for (id, size, decoder, end) in [
        (1, 0x7fff_f000_u32, "ffmpeg", 3000.0),
        (2, 0x8000_0000, "ffmpeg", 3000.0),
        (3, 200_000, "praat", 200_000.0 / 44.1),
        (4, u32::MAX, "praat", 3000.0),
    ] {
        let path = dir.join(format!("promise{id}.wav"));
        let mut bytes = bytes.clone();
        bytes[at..at + 4].copy_from_slice(&size.to_le_bytes());
        std::fs::write(&path, bytes).unwrap();
        let reply = engine.call(
            id,
            "analyze",
            json!({"path": path, "settings": graph_settings(json!({}))}),
        );
        let last = reply["ok"]["times_ms"]
            .as_array()
            .unwrap_or_else(|| panic!("{reply}"))
            .last()
            .unwrap()
            .as_f64()
            .unwrap();
        assert!((end - 200.0..end + 1.0).contains(&last), "{size:#x}: {last}");
        assert_eq!(reply["ok"]["decoder"], decoder, "{size:#x}");
    }
}
