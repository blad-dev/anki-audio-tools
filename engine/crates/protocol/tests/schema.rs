//! Every serde type must produce (and accept) exactly what contracts/engine.schema.json allows
//! (with the definitions it shares from contracts/common.schema.json).

use serde_json::{json, Value};
use snappy_protocol::*;

fn schema() -> Value {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../../contracts/engine.schema.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

/// A validator for one of engine.schema.json's definitions; common.schema.json resolves through its $id.
fn validator(def: &str) -> jsonschema::Validator {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../../contracts/common.schema.json");
    let common: Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    let uri = common["$id"].as_str().unwrap().to_owned();
    let mut root = schema();
    root["$ref"] = json!(format!("#/$defs/{def}"));
    root.as_object_mut().unwrap().remove("oneOf");
    jsonschema::options()
        .with_resource(uri, jsonschema::Resource::from_contents(common).unwrap())
        .build(&root)
        .unwrap()
}

fn assert_valid(def: &str, value: &Value) {
    let validator = validator(def);
    let errors: Vec<String> = validator.iter_errors(value).map(|e| e.to_string()).collect();
    assert!(errors.is_empty(), "{def} {value}: {errors:?}");
}

fn assert_invalid(def: &str, value: &Value) {
    assert!(!validator(def).is_valid(value), "{def} accepted {value}");
}

#[test]
fn engine_messages_match_the_schema() {
    assert_valid(
        "ReadyEvent",
        &serde_json::to_value(ReadyEvent::new("0.1.0", &["probe"])).unwrap(),
    );
    assert_valid(
        "OkResponse",
        &serde_json::to_value(OkResponse { id: 3, ok: json!({}) }).unwrap(),
    );
    let error = ErrorResponse {
        id: 4,
        error: EngineError {
            code: ErrorCode::Cancelled,
            message: "cancelled".into(),
            detail: None,
        },
    };
    assert_valid("ErrorResponse", &serde_json::to_value(error).unwrap());
    for code in [
        ErrorCode::AudioProcessingFailed,
        ErrorCode::MediaMissing,
        ErrorCode::GraphAnalysisFailed,
        ErrorCode::Cancelled,
        ErrorCode::Protocol,
    ] {
        assert_valid("ErrorCode", &serde_json::to_value(code).unwrap());
    }
    let probe = ProbeResult {
        duration_ms: 3000,
        codec: Some("mp3".into()),
        sample_rate: Some(44100),
        channels: Some(1),
        bit_rate: None,
        bits_per_raw_sample: None,
        sample_fmt: Some("fltp".into()),
    };
    assert_valid("ProbeResult", &serde_json::to_value(probe).unwrap());
    let render = RenderResult {
        output: "/tmp/x.mp3".into(),
        duration_ms: 2000,
        format: "mp3".into(),
        ffmpeg_equivalent: vec!["ffmpeg".into()],
        compute_ms: 9.5,
        model_ms: Some(4.5),
    };
    assert_valid("RenderResult", &serde_json::to_value(render).unwrap());
    let analysis = AnalyzeResult {
        duration_ms: 2430,
        pitch_min_hz: Some(98.5),
        pitch_max_hz: None,
        times_ms: vec![10, 20],
        pitch_hz: vec![Some(98.5), None],
        intensity: vec![0.0, 1.0],
        decoder: AnalysisDecoder::Ffmpeg,
        cached: false,
        compute_ms: 3.25,
    };
    assert_valid("AnalyzeResult", &serde_json::to_value(analysis).unwrap());
    assert_valid(
        "StatsResult",
        &serde_json::to_value(StatsResult {
            rss_bytes: 1,
            jobs_running: 0,
            models: vec![NeuralModel::Standard],
        })
        .unwrap(),
    );
}

#[test]
fn python_messages_in_the_schema_parse_and_round_trip() {
    let lines = [
        json!({"id": 1, "method": "probe", "params": {"path": "/a.mp3"}, "lane": "interactive"}),
        json!({"id": 2, "method": "render", "params": {}, "lane": "background", "key": "1:0"}),
        json!({"id": 4, "method": "warm", "params": {"model": "standard", "post_filter": true}, "lane": "interactive"}),
        json!({"control": "release"}),
        json!({"control": "workers", "count": 8}),
        json!({"id": 3, "method": "analyze", "params": {}, "lane": "interactive", "key": "graph:1:0:0"}),
        json!({"control": "cancel", "id": 2}),
        json!({"control": "shutdown"}),
    ];
    for line in lines {
        assert_valid("PythonToEngine", &line);
        let parsed = parse_incoming(&line.to_string()).unwrap();
        assert_eq!(serde_json::to_value(parsed).unwrap(), line);
    }
    let params = json!({"source": "/a.mp3", "output_dir": "/t", "output_stem": "a__aqe_x",
                        "steps": [{"op": "speed", "speed": 1.5}], "format": "source"});
    assert_valid("RenderParams", &params);
    let parsed: RenderParams = serde_json::from_value(params.clone()).unwrap();
    assert_eq!(serde_json::to_value(parsed).unwrap(), params);
    let compress = json!({"source": "/a.mp3", "output_dir": "/t", "output_stem": "a__aqe_x", "format": "mp3",
                          "steps": [{"op": "compress", "mode": "gentle", "bitrate_kbps": 96,
                                     "sample_rate_hz": 44100, "channels": 2}]});
    assert_valid("RenderParams", &compress);
    let parsed: RenderParams = serde_json::from_value(compress.clone()).unwrap();
    assert_eq!(serde_json::to_value(parsed).unwrap(), compress);
    // the shared definitions in common.schema.json are enforced too
    let step = compress["steps"][0].clone();
    for (key, value) in [
        ("mode", json!("tiny")),
        ("sample_rate_hz", json!(44000)),
        ("bitrate_kbps", json!(321)),
        ("channels", json!(3)),
    ] {
        let mut bad = step.clone();
        bad[key] = value;
        assert_invalid("CompressStep", &bad);
    }
    // every graph setting value parses and round-trips (common.schema.json's tables)
    for (voice_range, recording_condition, smoothness, voice_lock) in [
        ("bass", "auto", "raw", "loose"),
        ("low", "very_noisy", "balanced", "balanced"),
        ("general", "noisy", "smooth", "stable"),
        ("high", "normal", "very_smooth", "stable"),
        ("child", "clean", "raw", "loose"),
        ("general", "studio", "balanced", "balanced"),
    ] {
        let params = json!({"path": "/a.ogg", "settings": {"voice_range": voice_range,
            "recording_condition": recording_condition, "smoothness": smoothness, "voice_lock": voice_lock,
            "connect_short_dropouts_ms": 240}});
        assert_valid("AnalyzeParams", &params);
        let parsed: AnalyzeParams = serde_json::from_value(params.clone()).unwrap();
        assert_eq!(serde_json::to_value(parsed).unwrap(), params);
    }
    let svg = json!({"path": "/a.ogg", "output_dir": "/tmp/x", "output_stem": "a__aqe_viz_1", "settings": {
        "voice_range": "general", "recording_condition": "auto", "smoothness": "very_smooth", "voice_lock": "balanced",
        "connect_short_dropouts_ms": 240}});
    assert_valid("SvgParams", &svg);
    let parsed: SvgParams = serde_json::from_value(svg.clone()).unwrap();
    assert_eq!(serde_json::to_value(parsed).unwrap(), svg);
    for step in [
        json!({"make": "entry", "source": "/a.ogg", "output": "/tmp/x/1.mp3"}),
        json!({"make": "clip", "source": "/a.ogg", "output": "/tmp/x/1.wav", "normalize": true}),
        json!({"make": "join", "clips": ["/tmp/x/1.wav"], "output": "/tmp/x.mp3", "silence_seconds": 0.5}),
    ] {
        assert_valid("ExportParams", &step);
        let parsed: ExportParams = serde_json::from_value(step.clone()).unwrap();
        assert_eq!(serde_json::to_value(parsed).unwrap(), step);
    }
    let made = SvgResult {
        output: "/tmp/x/a.svg".into(),
        compute_ms: 1.5,
    };
    assert_valid("SvgResult", &serde_json::to_value(made).unwrap());
    for format in ["source", "mp3", "m4a", "wav", "flac"] {
        assert_valid("OutputFormat", &json!(format));
        let _: OutputFormat = serde_json::from_value(json!(format)).unwrap();
    }
}

#[test]
fn messages_outside_the_schema_are_rejected_by_both() {
    let bad = [
        json!({"id": 1, "method": "explode", "params": {}, "lane": "interactive"}),
        json!({"id": 1, "method": "probe", "params": {}, "lane": "fast"}),
        json!({"id": 1, "method": "probe", "params": {}, "lane": "interactive", "extra": 1}),
        json!({"control": "pause"}),
    ];
    for line in bad {
        assert_invalid("PythonToEngine", &line);
        assert!(parse_incoming(&line.to_string()).is_err(), "parsed {line}");
    }
    assert_invalid(
        "RenderParams",
        &json!({"source": "a", "output_dir": "b", "output_stem": "c", "steps": [], "format": "ogg"}),
    );
    assert!(serde_json::from_value::<OutputFormat>(json!("ogg")).is_err());
    let settings = json!({"voice_range": "general", "recording_condition": "auto", "smoothness": "smooth",
                          "voice_lock": "balanced", "connect_short_dropouts_ms": 240});
    for (key, value) in [
        ("voice_range", json!("tenor")),
        ("recording_condition", json!("loud")),
        ("smoothness", json!("silky")),
        ("voice_lock", json!("tight")),
    ] {
        let mut bad = settings.clone();
        bad[key] = value;
        assert_invalid("AnalyzeParams", &json!({"path": "/a.mp3", "settings": bad}));
        assert!(serde_json::from_value::<GraphSettings>(bad).is_err());
    }
    for dropout in [json!(-1), json!(501)] {
        let mut bad = settings.clone();
        bad["connect_short_dropouts_ms"] = dropout;
        assert_invalid("AnalyzeParams", &json!({"path": "/a.mp3", "settings": bad}));
    }
    let loud = json!({"op": "compress", "mode": "loud", "bitrate_kbps": 96, "sample_rate_hz": 44100, "channels": 2});
    assert_invalid("Step", &loud);
    assert!(serde_json::from_value::<Step>(loud).is_err());
}
