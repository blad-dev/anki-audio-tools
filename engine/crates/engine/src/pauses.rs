//! Shorten Pauses (F-OPS-10, F-OPS-11): the pauses a detector finds are cut out of the clip. Every stage's result stays in
//! a folder of its own with a manifest, under the names the original gave them.

use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicI32;
use std::time::Instant;

use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use snappy_media::Reader;
use snappy_neural::{DpdfNet, Silero, SileroSettings};
use snappy_ops::pauses::{
    after_the_cut, cut_pauses, filter_script, limit_ms, pause_filter_graph, silencedetect_filter,
    silences_between_speech, silences_found, silences_printed, silero_flags, silero_settings_printed, speech_found,
    Interval,
};
use snappy_ops::{resolve_output_policy, Edit, OutputPolicy, SourceMeta};
use snappy_protocol::{OutputFormat, PauseDetector, PausesStep, RenderParams};

use crate::denoise::{argv, text, wav, Models};
use crate::early_cut::{clean_detect_and_cut, detect_and_cut, Detector, Early, Lengths};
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

/// A WAV of 24 bits.
fn wav_24() -> OutputPolicy {
    let source = SourceMeta {
        bits_per_raw_sample: Some(24),
        ..SourceMeta::default()
    };
    resolve_output_policy(OutputFormat::Wav, &source)
}

fn timeline_json(keep: &[Interval]) -> Value {
    let of = |i: &Interval| {
        json!({"kind": "normal", "start_ms": i.start_ms, "end_ms": i.end_ms, "speed_factor": 1.0,
               "output_duration_ms": i.end_ms - i.start_ms})
    };
    keep.iter().map(of).collect()
}

/// Cuts the pauses out of the clip, then applies `edit` to what is left.
#[allow(clippy::too_many_arguments)]
pub(crate) fn shorten_pauses(
    p: &RenderParams,
    step: &PausesStep,
    edit: &Edit,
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
        "operation": match step.detector {
            PauseDetector::Silencedetect => "silencedetect_pause_removal",
            PauseDetector::SileroVad => "silero_vad_pause_removal",
        },
        "artifact_dir": step.artifacts.dir,
        "source": source_record(input, source.result.duration_ms),
        "state": {
            "source_file": input.file_name().map(|name| name.to_string_lossy()),
            "left_trim_ms": 0,
            "right_trim_ms": 0,
            "speed": edit.speed,
            "volume_db": edit.volume_db,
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
    let result = stages(&mut run, p, step, edit, source, models, cancel, &output, &kept_copy);
    let duration_ms = result.as_ref().ok().map(|done| done.duration_ms);
    if let Err(failure) = &result {
        run.set("errors", json!([failure.message]));
    }
    run.set(
        "final_output",
        json!({"path": text(&output), "artifact_path": text(&kept_copy), "duration_ms": duration_ms}),
    );
    let shortened = run.write_manifest().and(result);
    if shortened.is_err() {
        let _ = std::fs::remove_file(&output); // its caller never hears of it
    }
    shortened
}

#[allow(clippy::too_many_arguments)]
fn stages(
    run: &mut Run<'_>,
    p: &RenderParams,
    step: &PausesStep,
    edit: &Edit,
    source: &Probed,
    models: &Models,
    cancel: &AtomicI32,
    output: &Path,
    kept_copy: &Path,
) -> Result<Shortened, Failure> {
    let nothing = |()| ((), String::new());
    let settings = SileroSettings {
        threshold: step.threshold,
        min_silence_seconds: step.min_silence_seconds,
        min_speech_seconds: step.min_speech_seconds,
    };
    let loading = (step.detector == PauseDetector::SileroVad).then(|| models.take_silero(settings));
    // The clip in 24 bits: what the detector hears and what the result is cut from.
    let working = run.path("01_working_original.wav");
    let seconds = source.result.duration_ms as f64 / 1000.0;
    let filters = format!("atrim=start=0.000:end={seconds:.3},asetpts=PTS-STARTPTS");
    let wav_24 = wav_24();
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
    let lengths = Lengths {
        clip: duration_ms,
        min_silence: limit_ms(step.min_silence_seconds),
        min_speech: limit_ms(step.min_speech_seconds),
    };
    let filter = silencedetect_filter(step.threshold, lengths.min_silence);
    let mut silero = match loading {
        Some(loading) => Some(loading.join().expect("loading thread")?),
        None => None,
    };
    let after = after_the_cut(edit);
    let encoder = |reader: &mut Reader<'_>| encode(&working, Some(reader), output, &after, &policy, cancel);
    let mut early: Option<Early> = None;
    let mut cleaning_ms = None;
    let mut heard = working.clone();
    if step.preprocess_denoise {
        heard = run.path("02_denoised_analysis.wav");
        let limit = step.limit_db.to_string();
        let files = (text(&working), text(&heard));
        let command = argv(&["dpdfnet", "enhance", "--attn-limit-db", &limit, &files.0, &files.1]);
        let scratch = run.path("02_noisy.wav");
        let detector = match &mut silero {
            Some((silero, _)) => Detector::Speech(silero),
            None => Detector::Quiet(&filter),
        };
        let (clean, done) = run.stage("preprocess_pause_analysis_denoise", &command, || {
            let files = (working.as_path(), scratch.as_path());
            clean_detect_and_cut(files, step.limit_db, models, detector, lengths, encoder, cancel)
                .map(|done| (done, String::new()))
        })?;
        run.write("02_denoised_analysis.wav", &wav(DpdfNet::SAMPLE_RATE, &clean.samples))?;
        cleaning_ms = Some(clean.model_ms);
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

    let mut silero_ms = None;
    let (silences, detection) = match silero {
        Some((mut model, releases)) => {
            let input = SileroInput {
                heard: &heard,
                working: &working,
            };
            let done = silero_silences(run, step, input, lengths, &mut model, early, encoder, cancel);
            models.put_back_silero(model, releases);
            let (silences, detection, done) = done?;
            silero_ms = Some(done.found.model_ms);
            early = Some(done);
            (silences, detection)
        }
        None => {
            let printed = early.as_mut().map(|early| std::mem::take(&mut early.found.printed));
            quiet_silences(run, &heard, &filter, duration_ms, printed, cancel)?
        }
    };
    let detected = intervals_json(&silences);
    let file = run.write_json("04_detected_pause_intervals.json", &detected)?;
    run.keep("detected_pause_intervals", &file, "application/json");

    let plan = cut_pauses(&silences, duration_ms, lengths.min_silence, lengths.min_speech);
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
    let graph = pause_filter_graph(&plan.keep, edit);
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
        model_ms: match (cleaning_ms, silero_ms) {
            (None, None) => None,
            (cleaning, silero) => Some(cleaning.unwrap_or(0.0) + silero.unwrap_or(0.0)),
        },
    })
}

/// What silencedetect finds in `heard`, and its command. It may have `printed` that already.
fn quiet_silences(
    run: &mut Run<'_>,
    heard: &Path,
    filter: &str,
    duration_ms: u64,
    printed: Option<Vec<String>>,
    cancel: &AtomicI32,
) -> Result<(Vec<Interval>, Vec<String>), Failure> {
    let detection = argv(&["ffmpeg", "-y", "-i", &text(heard), "-af", filter, "-f", "null", "-"]);
    let log =
        |printed: &[String]| -> String { printed.iter().map(|line| format!("[silencedetect] {line}\n")).collect() };
    let printed = run.stage("detect_silence", &detection, || {
        let printed = match printed {
            Some(printed) => printed,
            None => {
                let mut printed = Vec::new();
                snappy_media::detect_silence(heard, None, filter, &mut |line| printed.push(line), cancel)?;
                printed
            }
        };
        let log = log(&printed);
        Ok((printed, log))
    })?;
    let file = run.write("04_detection_stderr.txt", log(&printed).as_bytes())?;
    run.keep("silencedetect_stderr", &file, "text/plain");
    Ok((silences_found(&silences_printed(&printed), duration_ms), detection))
}

/// What Silero hears, and the clip in full quality.
struct SileroInput<'a> {
    heard: &'a Path,
    working: &'a Path,
}

/// The silences around the speech Silero VAD hears, its program's command, and what it found; `early` is that if it has
/// listened already.
#[allow(clippy::too_many_arguments)]
fn silero_silences(
    run: &mut Run<'_>,
    step: &PausesStep,
    files: SileroInput<'_>,
    lengths: Lengths,
    model: &mut Silero,
    early: Option<Early>,
    encoder: impl FnOnce(&mut Reader<'_>) -> Result<(), Failure> + Send,
    cancel: &AtomicI32,
) -> Result<(Vec<Interval>, Vec<String>, Early), Failure> {
    const MODEL: &str = "silero_vad.onnx";
    let input = run.path("02_analysis_input.wav");
    let rate = Silero::SAMPLE_RATE.to_string();
    let names = (text(files.heard), text(&input));
    let from = ["ffmpeg", "-y", "-i", &names.0, "-vn", "-ac", "1", "-ar", &rate];
    let command = argv(&[&from[..], &["-codec:a", "pcm_s16le", &names.1]].concat());
    let samples = run.stage("prepare_silero_vad_input", &command, || {
        let mono = SourceMeta {
            sample_rate: Some(Silero::SAMPLE_RATE),
            channels: Some(1),
            ..SourceMeta::default()
        };
        let policy = resolve_output_policy(OutputFormat::Wav, &mono);
        encode(files.heard, None, &input, "anull", &policy, cancel)?;
        let samples = snappy_media::decode(&input, cancel)?.channels.swap_remove(0);
        let samples: Vec<i16> = samples.iter().map(|s| (s * 32768.0) as i16).collect();
        Ok((samples, String::new()))
    })?;
    run.keep("silero_vad_input", &input, "audio/wav");

    let output = run.path("03_silero_vad_output.wav");
    let numbers = (step.threshold, step.min_silence_seconds, step.min_speech_seconds);
    let mut command = argv(&["sherpa-onnx-vad", &format!("--silero-vad-model={MODEL}")]);
    command.extend(silero_flags(numbers.0, numbers.1, numbers.2));
    command.extend(argv(&[
        "--vad-num-threads=1",
        "--print-args=false",
        &names.1,
        &text(&output),
    ]));
    let log = |printed: &[String]| {
        let first = silero_settings_printed(MODEL, numbers.0, numbers.1, numbers.2);
        [&[first], printed, &[format!("Saved to {}", text(&output))]]
            .concat()
            .join("\n")
    };
    let early = run.stage("silero_vad_analysis", &command, || {
        let early = match early {
            Some(early) => early,
            None => detect_and_cut(files.working, &samples, model, lengths, encoder, cancel)?,
        };
        let log = log(&early.found.printed);
        Ok((early, log))
    })?;
    let parts = early.found.speech.iter().cloned();
    let spoken: Vec<i16> = parts
        .flat_map(|part| samples[part].iter().copied().map(Silero::written))
        .collect();
    run.write("03_silero_vad_output.wav", &wav(Silero::SAMPLE_RATE, &spoken))?;
    run.keep("silero_vad_output", &output, "audio/wav");
    let log = run.write("04_silero_vad_stderr.txt", log(&early.found.printed).as_bytes())?;
    run.keep("silero_vad_stderr", &log, "text/plain");
    let speech = speech_found(&early.found.printed, lengths.clip);
    let file = run.write_json("04_silero_speech_intervals.json", &intervals_json(&speech))?;
    run.keep("silero_speech_intervals", &file, "application/json");
    Ok((silences_between_speech(&speech, lengths.clip), command, early))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_command_is_quoted_as_shlex_does() {
        let words = ["ffmpeg", "", "a b", "it's", "/x/y-1_2.wav", "a=0:b,c@%+", "ä"].map(str::to_owned);
        let want = r#"ffmpeg '' 'a b' 'it'"'"'s' /x/y-1_2.wav a=0:b,c@%+ 'ä'"#;
        assert_eq!(shell_line(&words), want);
    }

    #[test]
    fn every_kind_of_source_has_its_mime_type() {
        for (extension, kind) in [
            (".m4a", "mp4"),
            (".aac", "aac"),
            (".wav", "wav"),
            (".flac", "flac"),
            (".ogg", "ogg"),
            (".oga", "ogg"),
            (".opus", "ogg"),
            (".webm", "webm"),
            (".mp3", "mpeg"),
        ] {
            assert_eq!(mime_type(extension), format!("audio/{kind}"));
        }
    }

    #[test]
    fn the_timeline_has_every_part_at_its_own_speed() {
        let part = Interval {
            start_ms: 100,
            end_ms: 350,
        };
        let want = json!([{"kind": "normal", "start_ms": 100, "end_ms": 350, "speed_factor": 1.0,
                           "output_duration_ms": 250}]);
        assert_eq!(timeline_json(&[part]), want);
    }

    #[test]
    fn the_working_copy_has_24_bits() {
        assert!(wav_24().codec_args.contains(&"pcm_s24le".to_owned()));
    }
}
