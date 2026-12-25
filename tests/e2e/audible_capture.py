"""What the editor really plays: PCM captured from a field's <audio>, checked by the acoustic oracle.

Ported from the original's e2e/audible_audio_capture.py. An AudioWorklet (fixtures/audible_probe_worklet.js,
served from the test add-on's web exports) records the element's output, bounded in length; the oracle in
tests/audible (bundled once per session by esbuild, run with node) says which source ranges played.
"""

from __future__ import annotations

import array
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from tests.e2e.conftest import ADDON_NUMERIC_ID, ROOT, ffmpeg_tool
from tests.e2e.helpers import run_js, wait_for_js_condition

AUDIBLE_FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "audio"
AUDIBLE_SOURCE_NAME = "addressable-timecode.wav"
AUDIBLE_MANIFEST = AUDIBLE_FIXTURE_DIR / "addressable-timecode.manifest.json"
WORKLET = Path(__file__).resolve().parent / "fixtures" / "audible_probe_worklet.js"
WORKLET_PATH = "web/test_support/audible_probe_worklet.js"
ANALYZER = ROOT / "tests" / "audible" / "analyze-capture.ts"
ESBUILD = ROOT / "ui" / "node_modules" / "esbuild" / "lib" / "main.js"  # .bin has a shell script on Windows

_bundle: Path | None = None


def enable_audible_worklet(anki_mw) -> None:
    """Put the worklet in the installed test add-on, where its web exports (web/*.js) serve it."""
    target = Path(anki_mw.addonManager.addonsFolder(ADDON_NUMERIC_ID)) / WORKLET_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(WORKLET, target)


def install_audible_capture(editor, *, ord_: int = 0, max_duration_ms: int = 1500) -> None:
    """Attach a bounded capture to the field's <audio> (and to any that replaces it) before a trusted Play."""
    run_js(editor.web, _install_script(ord_, max_duration_ms))
    status = wait_for_js_condition(
        editor.web,
        "window.__saeAudibleCapture?.status() || null",
        lambda value: value is not None and (value["ready"] or value["error"] is not None),
        timeout=5.0,
    )
    if status["error"] is not None or not status["attached"]:
        raise AssertionError(f"audible capture installation failed: {status!r}")


def audible_capture_status(editor) -> dict[str, Any]:
    """Capture health, without transferring PCM."""
    return wait_for_js_condition(
        editor.web, "window.__saeAudibleCapture?.status() || null", lambda value: value is not None, timeout=5.0
    )


def finish_audible_capture(editor) -> dict[str, Any]:
    """Stop capturing and transfer the PCM; the page's audio plays on."""
    result = wait_for_js_condition(
        editor.web,
        "window.__saeAudibleCapture?.finish() || null",
        lambda value: value is not None and value.get("finished") is True,
        timeout=8.0,
    )
    if not result["samples"]:
        raise AssertionError(f"audible capture returned no PCM: {_without_samples(result)!r}")
    return result


def analyze_audible_capture(
    capture: dict[str, Any],
    *,
    contract: list[dict[str, Any]],
    manifest_path: Path,
    source_file_name: str,
    options: dict[str, int | float | bool] | None = None,
    oracle_options: dict[str, int | float | bool] | None = None,
) -> dict[str, Any]:
    """The oracle's verdict on ``capture`` against ``contract`` (which source ranges, in which order)."""
    with tempfile.TemporaryDirectory(prefix="sae-audible-") as directory_name:
        directory = Path(directory_name)
        pcm_path = directory / "capture.f32le"
        pcm_path.write_bytes(array.array("f", (float(value) for value in capture["samples"])).tobytes())
        request_path = directory / "request.json"
        request_path.write_text(
            json.dumps(
                {
                    "contract": contract,
                    "manifestPath": str(manifest_path),
                    "oracleOptions": oracle_options or {},
                    "options": options or {},
                    "pcmPath": str(pcm_path),
                    "sampleRate": capture["sampleRate"],
                    "sourceFileName": source_file_name,
                }
            ),
            encoding="utf-8",
        )
        completed = subprocess.run(
            ["node", str(_analyzer_bundle()), str(request_path)],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "SAE_E2E_FFMPEG": str(ffmpeg_tool("ffmpeg"))},
        )
    return json.loads(completed.stdout)


def _analyzer_bundle() -> Path:
    global _bundle
    if _bundle is None:
        out = Path(tempfile.mkdtemp(prefix="sae-audible-oracle-")) / "analyze-capture.mjs"
        options = {
            "entryPoints": [str(ANALYZER)],
            "bundle": True,
            "platform": "node",
            "format": "esm",
            "outfile": str(out),
        }
        subprocess.run(
            ["node", "-e", f"require({json.dumps(str(ESBUILD))}).buildSync({json.dumps(options)})"],
            check=True,
            capture_output=True,
        )
        _bundle = out
    return _bundle


def _without_samples(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key != "samples"}


def _install_script(ord_: int, max_duration_ms: int) -> str:
    selector = json.dumps(f'.sae-controls[data-sae-ord="{ord_}"] audio')
    worklet_url = json.dumps(f"/_addons/{ADDON_NUMERIC_ID}/{WORKLET_PATH}")
    return f"""
    (() => {{
      const controller = {{
        chunks: [], context: null, error: null, finished: false, maxFrames: 0,
        audio: null, node: null, observer: null, ready: false, sampleRate: 0,
        source: null, totalFrames: 0,
        status() {{ return {{
          attached: this.audio !== null, error: this.error, finished: this.finished, ready: this.ready,
          maxFrames: this.maxFrames, sampleRate: this.sampleRate, totalFrames: this.totalFrames,
          contextState: this.context?.state || 'unavailable',
        }}; }},
        finish() {{
          if (!this.finished) {{
            this.finished = true;
            try {{ this.node?.disconnect(); }} catch (_error) {{}}
            try {{ this.source?.disconnect(this.node); }} catch (_error) {{}}
            try {{ this.observer?.disconnect(); }} catch (_error) {{}}
          }}
          const samples = [];
          for (const chunk of this.chunks) for (const value of chunk) samples.push(value);
          return {{ ...this.status(), finished: true, samples }};
        }},
      }};
      window.__saeAudibleCapture = controller;
      // An <audio> belongs to its first AudioContext for good, and the editor keeps its element for the next file: the
      // page has one context, which stays open (closing it would stop the editor's playback).
      const shared = window.__saeAudibleShared ??= {{ context: null, sources: new WeakMap() }};
      void (async () => {{
        try {{
          const context = shared.context ??= new AudioContext({{ latencyHint: 'interactive' }});
          controller.context = context;
          controller.sampleRate = context.sampleRate;
          controller.maxFrames = Math.floor(context.sampleRate * {max_duration_ms} / 1000);
          await context.audioWorklet.addModule({worklet_url});
          const node = new AudioWorkletNode(context, 'sae-audible-probe');
          const sink = context.createGain();
          sink.gain.value = 0;
          node.connect(sink).connect(context.destination);
          controller.node = node;
          node.port.onmessage = (event) => {{
            if (controller.finished) return;
            const remaining = controller.maxFrames - controller.totalFrames;
            if (remaining <= 0) return;
            const values = Array.from(new Float32Array(event.data).slice(0, remaining));
            controller.chunks.push(values);
            controller.totalFrames += values.length;
          }};
          const attach = () => {{
            const current = document.querySelector({selector});
            if (!current || current === controller.audio || controller.finished) return;
            try {{ controller.source?.disconnect(); }} catch (_error) {{}}
            const source = shared.sources.get(current) ?? context.createMediaElementSource(current);
            shared.sources.set(current, source);
            source.connect(node);
            source.connect(context.destination);
            controller.audio = current;
            controller.source = source;
          }};
          attach();
          controller.observer = new MutationObserver(attach);
          controller.observer.observe(document.body, {{ childList: true, subtree: true }});
          document.addEventListener('click', () => {{
            void context.resume();
            // The silence before the sound counts from the click, however late a slow machine lets the test click.
            if (controller.chunks.some((chunk) => chunk.some((value) => Math.abs(value) > 1e-4))) return;
            controller.chunks = [];
            controller.totalFrames = 0;
          }}, {{ capture: true, once: true }});
          controller.ready = true;
        }} catch (error) {{ controller.error = String(error?.stack || error); }}
      }})();
    }})()
    """
