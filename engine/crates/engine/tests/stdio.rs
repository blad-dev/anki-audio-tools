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

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("snappy-stdio-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

struct Engine {
    child: Child,
    stdin: Option<ChildStdin>,
    lines: mpsc::Receiver<Value>,
}

impl Engine {
    fn start() -> (Self, Value, Duration) {
        let started = Instant::now();
        let mut child = Command::new(env!("CARGO_BIN_EXE_snappy-engine"))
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

    fn call(&mut self, id: u64, method: &str, params: Value) -> Value {
        self.send(json!({"id": id, "method": method, "params": params, "lane": "interactive"}));
        let reply = self.next();
        assert_eq!(reply["id"], id, "{reply}");
        reply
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
    assert_eq!(capabilities, ["probe", "render", "stats"]);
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
        let out_dir = dir.join(format!("out{index}"));
        std::fs::create_dir_all(&out_dir).unwrap();
        let reply = engine.call(
            10 + index as u64,
            "render",
            json!({"source": source, "output_dir": out_dir, "output_stem": "result",
                   "steps": [{"op": "speed", "speed": 1.5}], "format": "source"}),
        );
        let ok = &reply["ok"];
        let output = PathBuf::from(ok["output"].as_str().unwrap());
        let ext = source.extension().unwrap().to_str().unwrap();
        assert_eq!(output, out_dir.join(format!("result.{ext}")));
        assert_eq!(ok["format"], ext);

        let argv: Vec<String> = ok["ffmpeg_equivalent"]
            .as_array()
            .unwrap()
            .iter()
            .map(|a| a.as_str().unwrap().to_owned())
            .collect();
        assert_eq!(
            argv[..6],
            ["ffmpeg", "-y", "-i", source.to_str().unwrap(), "-vn", "-filter:a"]
        );
        assert_eq!(argv[6], "atrim=start=0.000:end=3.000,asetpts=PTS-STARTPTS,atempo=1.500");
        assert_eq!(argv.last().unwrap(), output.to_str().unwrap());
        let reference = dir.join(format!("reference{index}.{ext}"));
        let mut cli: Vec<&str> = argv[1..argv.len() - 1].iter().map(String::as_str).collect();
        cli.push(reference.to_str().unwrap());
        ffmpeg(&cli);
        assert!(
            std::fs::read(&output).unwrap() == std::fs::read(&reference).unwrap(),
            "{ext}: bytes differ from the CLI"
        );
        assert_eq!(ok["duration_ms"], ffprobe_duration_ms(&output), "{ext}");
        assert!(ok["compute_ms"].as_f64().unwrap() > 0.0);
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
    let mut replies = [engine.next(), engine.next()];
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
    let reply = engine.next();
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

#[test]
fn ogg_and_opus_sources_get_a_plain_not_supported_yet_message() {
    // libvorbis and libopus come in M1; until then the user sees a plain message, not "Unknown encoder"
    let dir = temp_dir("ogg");
    let ogg = tone(&dir, "clip.ogg", 0.5, &["-c:a", "flac"]);
    let opus = tone(&dir, "clip.opus", 0.5, &["-c:a", "flac", "-f", "ogg"]);
    let (mut engine, _, _) = Engine::start();
    for (id, source, message) in [
        (1, &ogg, "Ogg audio is not supported yet"),
        (2, &opus, "Opus audio is not supported yet"),
    ] {
        let reply = engine.call(
            id,
            "render",
            json!({"source": source, "output_dir": dir, "output_stem": "out",
                   "steps": [{"op": "speed", "speed": 1.5}], "format": "source"}),
        );
        assert_eq!(
            (reply["error"]["code"].as_str(), reply["error"]["message"].as_str()),
            (Some("AQE-AUDIO-001"), Some(message))
        );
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
        assert!(rss < 30 * 1024 * 1024, "idle RSS {rss}");
    }
    times.sort();
    assert!(
        times[2] < Duration::from_millis(90),
        "median start {:?} (3x slack over 30 ms)",
        times[2]
    );
}
