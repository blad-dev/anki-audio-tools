#!/usr/bin/env python3
"""Time graph analysis of audio files without starting Anki.

Run it with the Python that Anki uses, so the vendored wheels can load:

    <anki python> scripts/profile_prosody.py clip.mp3 [more files] [--functions]
"""

from __future__ import annotations

import argparse
import cProfile
import importlib
import json
import pstats
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON_DIR = ROOT / "addon" / "anki_audio_quick_editor"
PACKAGE = "anki_audio_quick_editor"


def _import_addon_without_anki() -> None:
    """Register the package without running its ``__init__``, which needs aqt."""
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(ADDON_DIR)]
    sys.modules[PACKAGE] = package


def _activate_vendor_in(directory: Path) -> None:
    """Extract the vendored wheels outside the source tree."""
    from anki_audio_quick_editor.vendor_runtime import activate_vendor

    (directory / "vendor").mkdir()
    (directory / "vendor" / "wheels").symlink_to(ADDON_DIR / "vendor" / "wheels")
    activate_vendor(directory)


def main(argv: list[str] | None = None) -> int:
    """Command-line entrypoint."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path, help="Audio files to analyze")
    parser.add_argument("--functions", action="store_true", help="Also list the slowest functions")
    args = parser.parse_args(argv)

    _import_addon_without_anki()
    with tempfile.TemporaryDirectory(prefix="aqe_profile_") as temporary:
        _activate_vendor_in(Path(temporary))
        _profile_files(args.files, show_functions=args.functions)
    return 0


def _profile_files(files: list[Path], *, show_functions: bool) -> None:
    from anki_audio_quick_editor.audio_state import AudioProcessingConfig
    from anki_audio_quick_editor.ffmpeg_defaults import with_platform_ffmpeg_default
    from anki_audio_quick_editor.prosody_fallback import analyze_with_fallback
    from anki_audio_quick_editor.prosody_praat import (
        analyze_with_praat,
        is_praat_available,
    )

    defaults = json.loads((ADDON_DIR / "config.json").read_text(encoding="utf-8"))
    config = AudioProcessingConfig.from_config(with_platform_ffmpeg_default(defaults))
    analyzers = [analyze_with_fallback]
    if is_praat_available():
        importlib.import_module("parselmouth")  # Keep the one-time import out of the first timing.
        analyzers.insert(0, analyze_with_praat)
    else:
        print("Praat is not available for this Python; timing only the fallback.")
    for path in files:
        for analyze in analyzers:
            profiler = cProfile.Profile()
            started = time.perf_counter()
            track = profiler.runcall(analyze, path, config) if show_functions else analyze(path, config)
            elapsed_ms = (time.perf_counter() - started) * 1000
            print(
                f"{path.name}: {track.analyzer_name} {elapsed_ms:.0f} ms "
                f"for {track.duration_ms / 1000:.1f} s of audio, {len(track.points)} points"
            )
            if show_functions:
                pstats.Stats(profiler).sort_stats("tottime").print_stats(10)


if __name__ == "__main__":
    raise SystemExit(main())
