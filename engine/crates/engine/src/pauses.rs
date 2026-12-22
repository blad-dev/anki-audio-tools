//! Shorten Pauses (F-OPS-10, F-OPS-11): the pauses a detector finds are cut out of the clip. Every stage's result stays in
//! a folder of its own with a manifest, under the names the original gave them.

use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicI32;
use std::time::Instant;

use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use snappy_media::Reader;
use snappy_neural::DpdfNet;
use snappy_ops::pauses::{
    cut_pauses, filter_script, limit_ms, pause_filter_graph, silencedetect_filter, silences_found, silences_printed,
    Interval,
};
use snappy_ops::{resolve_output_policy, Edit, SourceMeta};
use snappy_protocol::{OutputFormat, PausesStep, RenderParams};

use crate::denoise::{argv, text, wav, Models};
use crate::early_cut::{clean_detect_and_cut, Early};
use crate::jobs::{encode, probe, Failure, Probed};

pub(crate) struct Shortened {
    pub(crate) output: PathBuf,
    pub(crate) duration_ms: u64,
    pub(crate) format: String,
    /// The detector's command: the one the original showed.
    pub(crate) command: Vec<String>,
    pub(crate) model_ms: Option<f64>,
}

/// The run's folder and what its manifest says so far.
struct Run<'a> {
    dir: PathBuf,
    manifest: Map<String, Value>,
    stages: Vec<Value>,
    artifacts: Vec<Value>,
    announce: &'a dyn Fn(&[String]),
}

impl Run<'_> {
    fn path(&self, name: &str) -> PathBuf {
        self.dir.join(name)
    }

    fn set(&mut self, key: &str, value: Value) {
        self.manifest.insert(key.to_owned(), value);
    }

    /// Runs what the original ran as `command`; `work` returns its result and what the program would have printed.
    fn stage<T>(
        &mut self,
        name: &str,
        command: &[String],
        work: impl FnOnce() -> Result<(T, String), Failure>,
    ) -> Result<T, Failure> {
        (self.announce)(command);
        let started = Instant::now();
        let result = work();
        let printed = match &result {
            Ok((_, printed)) => printed.clone(),
            Err(failure) => failure.message.clone(),
        };
        self.stages.push(json!({
            "name": name,
            "argv": command,
            "command": shell_line(command),
            "duration_seconds": (started.elapsed().as_secs_f64() * 1e6).round() / 1e6,
            "returncode": i32::from(result.is_err()),
            "stdout": "",
            "stderr": printed,
        }));
        result.map(|(value, _)| value)
    }

    fn keep(&mut self, id: &str, file: &Path, kind: &str) {
        self.artifacts.push(record(id, file, kind));
    }

    fn write(&self, name: &str, bytes: &[u8]) -> Result<PathBuf, Failure> {
        let path = self.path(name);
        std::fs::write(&path, bytes).map_err(|error| Failure::audio(format!("Could not write {name}: {error}")))?;
        Ok(path)
    }

    fn write_json(&self, name: &str, value: &Value) -> Result<PathBuf, Failure> {
        self.write(name, pretty(value).as_bytes())
    }

    fn write_manifest(&mut self) -> Result<(), Failure> {
        self.set("stages", Value::Array(self.stages.clone()));
        self.set("artifacts", Value::Array(self.artifacts.clone()));
        self.write_json("manifest.json", &Value::Object(self.manifest.clone()))?;
        Ok(())
    }
}

/// Python's `json.dumps(value, indent=2, sort_keys=True)`; serde_json's maps are sorted.
fn pretty(value: &Value) -> String {
    serde_json::to_string_pretty(value).expect("JSON")
}

/// Python's `shlex.join`.
fn shell_line(command: &[String]) -> String {
    let safe = |c: char| c.is_ascii_alphanumeric() || "@%+=:,./-_".contains(c);
    let quoted = command.iter().map(|word| {
        if !word.is_empty() && word.chars().all(safe) {
            word.clone()
        } else {
            format!("'{}'", word.replace('\'', "'\"'\"'"))
        }
    });
    quoted.collect::<Vec<_>>().join(" ")
}

fn sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|byte| format!("{byte:02x}")).collect()
}

fn record(id: &str, file: &Path, kind: &str) -> Value {
    let mut record = json!({"id": id, "path": text(file), "kind": kind, "exists": file.exists()});
    if let Ok(bytes) = std::fs::read(file) {
        record["size_bytes"] = json!(bytes.len());
        record["sha256"] = json!(sha256(&bytes));
    }
    record
}

fn mime_type(extension: &str) -> &'static str {
    match extension {
        ".m4a" => "audio/mp4",
        ".aac" => "audio/aac",
        ".wav" => "audio/wav",
        ".flac" => "audio/flac",
        ".ogg" | ".oga" | ".opus" => "audio/ogg",
        ".webm" => "audio/webm",
        _ => "audio/mpeg",
    }
}

fn source_record(source: &Path, duration_ms: u64) -> Value {
    let modified = std::fs::metadata(source).and_then(|meta| meta.modified()).ok();
    let since_epoch = modified.and_then(|time| time.duration_since(std::time::UNIX_EPOCH).ok());
    let bytes = std::fs::read(source).unwrap_or_default();
    json!({
        "filename": source.file_name().map(|name| name.to_string_lossy()),
        "path": text(source),
        "duration_ms": duration_ms,
        "size_bytes": bytes.len(),
        "mtime_ns": since_epoch.map(|time| time.as_nanos() as u64),
        "sha256": sha256(&bytes),
    })
}

fn intervals_json(intervals: &[Interval]) -> Value {
    let of = |i: &Interval| json!({"start_ms": i.start_ms, "end_ms": i.end_ms, "duration_ms": i.end_ms - i.start_ms});
    intervals.iter().map(of).collect()
}

fn timeline_json(keep: &[Interval]) -> Value {
    let of = |i: &Interval| {
        json!({"kind": "normal", "start_ms": i.start_ms, "end_ms": i.end_ms, "speed_factor": 1.0,
               "output_duration_ms": i.end_ms - i.start_ms})
    };
    keep.iter().map(of).collect()
}

pub(crate) fn shorten_pauses(
    p: &RenderParams,
    step: &PausesStep,
    source: &Probed,
    models: &Models,
    cancel: &AtomicI32,
    announce: &dyn Fn(&[String]),
) -> Result<Shortened, Failure> {
    let input = Path::new(&p.source);
    let dir = PathBuf::from(&step.artifacts.dir);
    let made = dir
        .parent()
        .map_or(Ok(()), std::fs::create_dir_all)
        .and_then(|()| std::fs::create_dir(&dir));
    made.map_err(|error| Failure::audio(format!("Could not make {}: {error}", dir.display())))?;
    let manifest = json!({
        "schema_version": 1,
        "run_id": dir.file_name().map(|name| name.to_string_lossy()),
        "created_at": step.artifacts.created_at,
        "operation": "silencedetect_pause_removal",
        "artifact_dir": step.artifacts.dir,
        "source": source_record(input, source.result.duration_ms),
        "state": {
            "source_file": input.file_name().map(|name| name.to_string_lossy()),
            "left_trim_ms": 0,
            "right_trim_ms": 0,
            "speed": 1.0,
            "volume_db": 0.0,
            "remove_internal_pauses_enabled": true,
        },
        "config": step.artifacts.config,
        "silence_intervals": [],
        "timeline": [],
        "warnings": [],
        "errors": [],
        "working_duration_ms": null,
        "final_output": null,
        "pause_detection_parameters": {
            "algorithm": step.detector,
            "aggressiveness": step.aggressiveness,
            "threshold": step.threshold,
            "min_silence_seconds": step.min_silence_seconds,
            "min_speech_seconds": step.min_speech_seconds,
            "preprocess_denoise": step.preprocess_denoise,
        },
    });
    let Value::Object(manifest) = manifest else {
        unreachable!()
    };
    let mut run = Run {
        dir,
        manifest,
        stages: Vec::new(),
        artifacts: Vec::new(),
        announce,
    };
    run.keep("source", input, "input");
    let manifest_file =
        json!({"id": "manifest", "path": text(&run.path("manifest.json")), "kind": "manifest", "exists": true});
    run.artifacts.push(manifest_file);

    let policy = resolve_output_policy(p.format, &source.meta);
    let output = Path::new(&p.output_dir).join(format!("{}{}", p.output_stem, policy.extension));
    let kept_copy = run.path(&format!("07_final_output{}", policy.extension));
    let result = stages(&mut run, p, step, source, models, cancel, &output, &kept_copy);
    let duration_ms = result.as_ref().ok().map(|done| done.duration_ms);
    if let Err(failure) = &result {
        run.set("errors", json!([failure.message]));
    }
    run.set(
        "final_output",
        json!({"path": text(&output), "artifact_path": text(&kept_copy), "duration_ms": duration_ms}),
    );
    let written = run.write_manifest();
    let shortened = result?;
    written?;
    Ok(shortened)
}

#[allow(clippy::too_many_arguments)]
fn stages(
    run: &mut Run<'_>,
    p: &RenderParams,
    step: &PausesStep,
    source: &Probed,
    models: &Models,
    cancel: &AtomicI32,
    output: &Path,
    kept_copy: &Path,
) -> Result<Shortened, Failure> {
    let nothing = |()| ((), String::new());
    // The clip in 24 bits: what the detector hears and what the result is cut from.
    let working = run.path("01_working_original.wav");
    let seconds = source.result.duration_ms as f64 / 1000.0;
    let filters = format!("atrim=start=0.000:end={seconds:.3},asetpts=PTS-STARTPTS");
    let wav_24 = SourceMeta {
        bits_per_raw_sample: Some(24),
        ..SourceMeta::default()
    };
    let wav_24 = resolve_output_policy(OutputFormat::Wav, &wav_24);
    let mut command = argv(&["ffmpeg", "-y", "-i", &p.source, "-vn", "-filter:a", &filters]);
    command.extend(wav_24.codec_args.iter().cloned());
    command.push(text(&working));
    run.stage("render_working_original", &command, || {
        encode(Path::new(&p.source), None, &working, &filters, &wav_24, cancel).map(nothing)
    })?;
    run.keep("working_original", &working, "audio/wav");
    let duration_ms = probe(&working)?.result.duration_ms;
    run.set("working_duration_ms", json!(duration_ms));

    let policy = resolve_output_policy(p.format, &source.meta);
    let limits = (limit_ms(step.min_silence_seconds), limit_ms(step.min_speech_seconds));
    let filter = silencedetect_filter(step.threshold, limits.0);
    let mut early = None;
    let mut heard = working.clone();
    if step.preprocess_denoise {
        heard = run.path("02_denoised_analysis.wav");
        let limit = step.limit_db.to_string();
        let files = (text(&working), text(&heard));
        let command = argv(&["dpdfnet", "enhance", "--attn-limit-db", &limit, &files.0, &files.1]);
        let scratch = run.path("02_noisy.wav");
        let done = run.stage("preprocess_pause_analysis_denoise", &command, || {
            let encoder = |reader: &mut Reader<'_>| encode(&working, Some(reader), output, "anull", &policy, cancel);
            let files = (working.as_path(), scratch.as_path());
            let done = clean_detect_and_cut(
                files,
                step.limit_db,
                models,
                &filter,
                (duration_ms, limits),
                encoder,
                cancel,
            )?;
            Ok((done, String::new()))
        })?;
        run.write("02_denoised_analysis.wav", &wav(DpdfNet::SAMPLE_RATE, &done.clean))?;
        early = Some(done);
        run.keep("denoised_analysis", &heard, "audio/wav");
    }
    run.set(
        "pause_preprocessing",
        if step.preprocess_denoise {
            json!({"enabled": true, "implementation": "dpdfnet", "analysis_source": text(&heard)})
        } else {
            json!({"enabled": false, "analysis_source": text(&heard)})
        },
    );

    let detection = argv(&["ffmpeg", "-y", "-i", &text(&heard), "-af", &filter, "-f", "null", "-"]);
    let printed = run.stage("detect_silence", &detection, || {
        let mut printed = Vec::new();
        match &mut early {
            Some(early) => printed = std::mem::take(&mut early.printed),
            None => snappy_media::detect_silence(&heard, None, &filter, &mut |line| printed.push(line), cancel)?,
        }
        let log: String = printed.iter().map(|line| format!("[silencedetect] {line}\n")).collect();
        Ok((printed, log))
    })?;
    let log: String = printed.iter().map(|line| format!("[silencedetect] {line}\n")).collect();
    let file = run.write("04_detection_stderr.txt", log.as_bytes())?;
    run.keep("silencedetect_stderr", &file, "text/plain");
    let silences = silences_found(&silences_printed(&printed), duration_ms);
    let detected = intervals_json(&silences);
    let file = run.write_json("04_detected_pause_intervals.json", &detected)?;
    run.keep("detected_pause_intervals", &file, "application/json");

    let plan = cut_pauses(&silences, duration_ms, limits.0, limits.1);
    let removed = intervals_json(&plan.cut);
    let file = run.write_json("04_removed_intervals.json", &removed)?;
    run.keep("removed_intervals", &file, "application/json");
    run.set("detected_intervals", detected);
    run.set("removed_intervals", removed.clone());
    run.set("silence_intervals", removed);
    let timeline = timeline_json(&plan.keep);
    let file = run.write_json("05_timeline.json", &timeline)?;
    run.keep("timeline", &file, "application/json");
    run.set("timeline", timeline);
    let graph = pause_filter_graph(&plan.keep, &Edit::default());
    let script = run.write("06_filter_complex.ffscript", filter_script(&graph).as_bytes())?;
    run.keep("filter_complex_script", &script, "text/plain");

    let files = (text(&working), text(&script));
    let mut command = argv(&[
        "ffmpeg",
        "-y",
        "-i",
        &files.0,
        "-vn",
        "-filter_complex_script",
        &files.1,
        "-map",
        "[out]",
    ]);
    command.extend(policy.codec_args.iter().cloned());
    command.push(text(output));
    run.stage("render_final_output", &command, || {
        if early
            .as_ref()
            .is_some_and(|early| early.encoded.as_ref() == Some(&plan.keep))
        {
            return Ok(nothing(()));
        }
        encode(&working, None, output, &graph, &policy, cancel).map(nothing)
    })?;
    std::fs::copy(output, kept_copy).map_err(|error| Failure::audio(format!("Could not keep the result: {error}")))?;
    run.keep("final_output", kept_copy, mime_type(&policy.extension));
    Ok(Shortened {
        output: output.to_owned(),
        duration_ms: probe(output)?.result.duration_ms,
        format: policy.format,
        command: detection,
        model_ms: early.map(|early: Early| early.model_ms),
    })
}
