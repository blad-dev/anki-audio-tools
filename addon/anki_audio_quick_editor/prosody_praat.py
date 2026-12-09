"""Optional Parselmouth/Praat prosody analyzer backend."""

from __future__ import annotations

from bisect import bisect_left
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from .audio_processor import probe_duration_ms
from .audio_state import AudioProcessingConfig
from .prosody_fallback import SAMPLE_RATE, decode_pcm
from .prosody_settings import postprocess_points, resolve_analysis_options
from .prosody_types import ProsodyPoint, ProsodyTrack, build_prosody_track


def is_praat_available() -> bool:
    """Return True when the optional Parselmouth runtime is importable."""
    return find_spec("parselmouth") is not None


def analyze_with_praat(source_path: Path, config: AudioProcessingConfig) -> ProsodyTrack:
    """Analyze pitch and intensity with Parselmouth when it is installed."""
    sound = _load_sound(source_path, config)
    options = resolve_analysis_options(config)
    to_pitch_ac = getattr(sound, "to_pitch_ac", None)
    if callable(to_pitch_ac):
        pitch = to_pitch_ac(
            time_step=options.time_step_s,
            pitch_floor=options.pitch_floor_hz,
            max_number_of_candidates=options.max_number_of_candidates,
            silence_threshold=options.silence_threshold,
            voicing_threshold=options.voicing_threshold,
            octave_cost=options.octave_cost,
            octave_jump_cost=options.octave_jump_cost,
            voiced_unvoiced_cost=options.voiced_unvoiced_cost,
            pitch_ceiling=options.pitch_ceiling_hz,
        )
    else:
        pitch = sound.to_pitch(
            time_step=options.time_step_s,
            pitch_floor=options.pitch_floor_hz,
            pitch_ceiling=options.pitch_ceiling_hz,
        )
    intensity = sound.to_intensity(
        minimum_pitch=options.pitch_floor_hz,
        time_step=options.time_step_s,
    )
    pitch_times = list(pitch.xs())
    frequencies = list(pitch.selected_array["frequency"])
    intensity_times = list(intensity.xs())
    intensity_values = list(intensity.values[0])
    points = [
        _point(time_s, frequency, intensity_times, intensity_values)
        for time_s, frequency in zip(pitch_times, frequencies, strict=False)
    ]
    return build_prosody_track(
        duration_ms=probe_duration_ms(source_path, config),
        points=postprocess_points(points, config),
        source_filename=source_path.name,
        analyzer_name="praat-parselmouth",
    )


def _load_sound(source_path: Path, config: AudioProcessingConfig) -> Any:
    """Open a clip, decoding formats Praat cannot read (Ogg, Opus, M4A, AAC) with ffmpeg."""
    import parselmouth

    try:
        return parselmouth.Sound(str(source_path))
    except parselmouth.PraatError:
        samples = decode_pcm(source_path, config)
        return parselmouth.Sound([sample / 32768 for sample in samples], SAMPLE_RATE)


def _point(
    time_s: float,
    frequency: float,
    intensity_times: list[float],
    intensity_values: list[Any],
) -> ProsodyPoint:
    pitch_hz = float(frequency) if frequency and frequency > 0 else None
    intensity_db = _nearest_intensity(time_s, intensity_times, intensity_values)
    return ProsodyPoint(
        time_ms=round(time_s * 1000),
        pitch_hz=pitch_hz,
        intensity_db=intensity_db,
        intensity_norm=0.0,
        voiced=pitch_hz is not None,
    )


def _nearest_intensity(
    time_s: float,
    intensity_times: list[float],
    intensity_values: list[Any],
) -> float | None:
    if not intensity_times or not intensity_values:
        return None
    after = bisect_left(intensity_times, time_s)
    neighbours = range(max(0, after - 1), min(after + 1, len(intensity_times)))
    index = min(neighbours, key=lambda idx: abs(intensity_times[idx] - time_s))
    if index >= len(intensity_values):
        return None
    try:
        return float(intensity_values[index])
    except (TypeError, ValueError):
        return None
