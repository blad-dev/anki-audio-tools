"""ffmpeg/PCM fallback prosody analyzer."""

from __future__ import annotations

import math
import subprocess  # nosec B404
import sys
from array import array
from itertools import accumulate
from pathlib import Path

from .audio_processor import (
    external_command_run_kwargs,
    find_ffmpeg,
    probe_duration_ms,
)
from .audio_state import AudioProcessingConfig
from .errors import AudioProcessingError
from .permission_guidance import launch_error_message
from .prosody_settings import (
    ProsodyAnalysisOptions,
    postprocess_points,
    resolve_analysis_options,
)
from .prosody_types import (
    FFMPEG_PCM_ANALYZER,
    ProsodyPoint,
    ProsodyTrack,
    build_prosody_track,
)

SAMPLE_RATE = 16_000


def analyze_with_fallback(source_path: Path, config: AudioProcessingConfig) -> ProsodyTrack:
    """Analyze pitch and intensity using ffmpeg-decoded mono PCM."""
    samples = decode_pcm(source_path, config)
    duration_ms = probe_duration_ms(source_path, config)
    options = resolve_analysis_options(config)
    frame_size = SAMPLE_RATE * options.frame_ms // 1000
    hop_size = max(1, round(SAMPLE_RATE * options.time_step_s))
    points: list[ProsodyPoint] = []
    if not samples:
        return build_prosody_track(
            duration_ms=duration_ms,
            points=[],
            source_filename=source_path.name,
            analyzer_name=FFMPEG_PCM_ANALYZER,
        )
    for start in range(0, len(samples), hop_size):
        frame = samples[start : start + frame_size]
        if len(frame) < frame_size:
            frame = frame + [0] * (frame_size - len(frame))
        rms = _rms(frame)
        pitch_hz = _estimate_pitch(frame, rms, options)
        time_ms = round(start * 1000 / SAMPLE_RATE)
        points.append(
            ProsodyPoint(
                time_ms=time_ms,
                pitch_hz=pitch_hz,
                intensity_db=_rms_to_db(rms),
                intensity_norm=0.0,
                voiced=pitch_hz is not None,
            )
        )
        if time_ms >= duration_ms:
            break
    return build_prosody_track(
        duration_ms=duration_ms,
        points=postprocess_points(points, config),
        source_filename=source_path.name,
        analyzer_name=FFMPEG_PCM_ANALYZER,
    )


def decode_pcm(source_path: Path, config: AudioProcessingConfig) -> list[int]:
    """Decode a clip to mono 16-bit samples at ``SAMPLE_RATE``."""
    ffmpeg_path = find_ffmpeg(config.ffmpeg_path)
    command = [
        str(ffmpeg_path),
        "-v",
        "error",
        "-i",
        str(source_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            check=False,
            **external_command_run_kwargs(),
        )  # nosec B603
    except OSError as exc:
        raise AudioProcessingError(launch_error_message("Could not start audio decoding for visualization.", exc)) from exc
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise AudioProcessingError(message or "Could not decode audio for visualization.")
    pcm = array("h")
    pcm.frombytes(result.stdout)
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tolist()


def _rms(frame: list[int]) -> float:
    if not frame:
        return 0.0
    return math.sqrt(math.sumprod(frame, frame) / len(frame))


def _rms_to_db(rms: float) -> float:
    if rms <= 0:
        return -120.0
    return max(-120.0, 20 * math.log10(rms / 32768.0))


def _estimate_pitch(frame: list[int], rms: float, options: ProsodyAnalysisOptions) -> float | None:
    if rms < options.min_rms:
        return None
    min_lag = max(1, int(SAMPLE_RATE // options.pitch_ceiling_hz))
    max_lag = max(min_lag, int(SAMPLE_RATE // options.pitch_floor_hz))
    lag_scores = _lag_scores(frame, min_lag, min(max_lag, len(frame) - 1))
    best_score = max((score for _lag, score in lag_scores), default=0.0)
    if best_score < options.min_correlation:
        return None
    best_lag = _first_confident_peak(lag_scores, best_score)
    return SAMPLE_RATE / best_lag


def _lag_scores(frame: list[int], min_lag: int, max_lag: int) -> list[tuple[int, float]]:
    """Return the mean-centered normalized autocorrelation for each lag.

    The sums stay integers, scaled by ``count**2``, so ``math.sumprod`` runs its
    C fast path and the energies come from running totals instead of a Python
    loop per lag.
    """
    count = len(frame)
    total = sum(frame)
    sums = [0, *accumulate(frame)]
    energies = [0, *accumulate(sample * sample for sample in frame)]

    def centered(product_sum: int, left_sum: int, right_sum: int, overlap: int) -> int:
        return count * count * product_sum - count * total * (left_sum + right_sum) + overlap * total * total

    scores: list[tuple[int, float]] = []
    for lag in range(min_lag, max_lag + 1):
        overlap = count - lag
        left_sum = sums[overlap]
        right_sum = total - sums[lag]
        product_sum = int(math.sumprod(frame[:overlap], frame[lag:]))
        numerator = centered(product_sum, left_sum, right_sum, overlap)
        left_energy = centered(energies[overlap], left_sum, left_sum, overlap)
        right_energy = centered(energies[count] - energies[lag], right_sum, right_sum, overlap)
        denominator = math.sqrt(left_energy * right_energy)
        scores.append((lag, numerator / denominator if denominator > 0 else 0.0))
    return scores


def _first_confident_peak(lag_scores: list[tuple[int, float]], best_score: float) -> int:
    minimum = best_score * 0.9
    for index, (lag, _score) in enumerate(lag_scores):
        if _is_confident_peak(lag_scores, index, minimum):
            return lag
    return next(lag for lag, score in lag_scores if score >= minimum)


def _is_confident_peak(
    lag_scores: list[tuple[int, float]],
    index: int,
    minimum: float,
) -> bool:
    score = lag_scores[index][1]
    if score < minimum:
        return False
    previous_score = lag_scores[index - 1][1] if index > 0 else float("-inf")
    next_score = lag_scores[index + 1][1] if index + 1 < len(lag_scores) else float("-inf")
    return score >= previous_score and score >= next_score
