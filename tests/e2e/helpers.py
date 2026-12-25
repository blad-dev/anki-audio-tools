"""Polling, JS and click helpers for E2E tests (ported from the original's e2e/helpers.py)."""
# ruff: noqa: E501  (verbatim JS from the original harness)

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QEvent, QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

DEFAULT_E2E_TIMEOUT = 10.0  # a busy Mac of GitHub has stood still for 7.5 s; how fast we are is what tests/perf judges


_TICK: QTimer | None = None


def _run_event_loop_step() -> None:
    """Wait for Qt events and handle them, as Anki's own event loop does: a page's message or an engine reply
    is handled the moment it arrives (sleeping between polls delayed each by up to 10 ms, which P3 and P5
    measured). A 10 ms timer wakes the wait, so the callers still check their conditions and deadlines."""
    global _TICK
    if _TICK is None:
        _TICK = QTimer()
        _TICK.setInterval(10)
        _TICK.start()
    QApplication.processEvents(QEventLoop.ProcessEventsFlag.WaitForMoreEvents)
    # processEvents() leaves out what deleteLater() was called on, as it cannot know that the code that did so has
    # returned. Anki's loop deletes it: else each closed window stays, and slows the next modal one down (P10).
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def run_js(target, expr: str, callback: Callable[[Any], None] | None = None) -> None:
    """Evaluate JavaScript against a settings dialog or raw Anki webview."""
    if hasattr(target, "run_js"):
        target.run_js(expr, callback)
        return
    if hasattr(target, "evalWithCallback"):
        target.evalWithCallback(expr, callback)
        return
    target.page().runJavaScript(expr, callback)


def wait_for_condition(
    predicate: Callable[[], bool],
    timeout: float = DEFAULT_E2E_TIMEOUT,
    message: str = "Timed out waiting for condition",
) -> None:
    """Process Qt events until a Python predicate becomes true."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        _run_event_loop_step()
    if not predicate():  # one step can outlast the deadline: a busy Windows runner stood still for 2 s
        raise TimeoutError(message)


def wait_for_js(target, expr: str, timeout: float = DEFAULT_E2E_TIMEOUT):
    """Evaluate a JS expression until it returns a non-None value."""
    result = [None]

    def _capture(value):
        result[0] = value

    deadline = time.time() + timeout
    while time.time() < deadline:
        result[0] = None
        run_js(target, expr, _capture)
        inner_deadline = time.time() + 0.25
        while result[0] is None and time.time() < inner_deadline:
            _run_event_loop_step()
        if result[0] is not None:
            return result[0]
        _run_event_loop_step()
    raise TimeoutError(f"Timed out waiting for JS result: {expr}")


def wait_for_js_condition(
    target,
    expr: str,
    predicate: Callable[[Any], bool] = bool,
    timeout: float = DEFAULT_E2E_TIMEOUT,
):
    """Poll a JS expression until ``predicate(result)`` returns True.

    Returns the result that satisfied the predicate. Raises ``TimeoutError``
    if the predicate is never satisfied within ``timeout`` seconds. The
    default predicate is :class:`bool`, i.e. wait until the JS result is
    truthy.
    """
    deadline = time.time() + timeout
    last_result: Any = None
    answered = time.time()
    while time.time() < deadline:
        remaining = max(0.01, deadline - time.time())
        try:
            result = wait_for_js(target, expr, timeout=min(0.5, remaining))
            last_result, answered = result, time.time()
            if predicate(result):
                return result
        except TimeoutError:
            # Inner poll got no JS callback yet — keep the outer loop alive.
            pass
        _run_event_loop_step()
    age = time.time() - answered  # seconds old: the page itself hangs
    raise TimeoutError(
        f"Condition not met within {timeout}s for: {expr} (last result, {age:.1f}s old: {last_result!r})"
    )


def wait_for_selector(target, selector: str, timeout: float = DEFAULT_E2E_TIMEOUT) -> bool:
    """Poll until ``document.querySelector(selector)`` returns an element."""
    deadline = time.time() + timeout
    expr = f"document.querySelector({json.dumps(selector)}) !== null"
    while time.time() < deadline:
        try:
            if wait_for_js(target, expr, timeout=min(0.5, timeout)):
                return True
        except TimeoutError:
            pass
        _run_event_loop_step()
    try:
        body = wait_for_js(
            target,
            "document.body ? document.body.outerHTML.slice(0, 4000) : ''",
            timeout=0.5,
        )
    except TimeoutError:
        body = "<unavailable>"
    raise TimeoutError(f"Timed out waiting for selector: {selector}\nDOM excerpt: {body}")


# The box in the page's pixels: up to Chromium 127 (Anki 25.09) an enlarged element's comes in its own.
PAGE_BOX = """((node) => {
  const { left, top, width, height } = node.getBoundingClientRect();
  let size = 1;
  if (!("currentCSSZoom" in Element.prototype))
    for (let at = node; at; at = at.parentElement) size *= Number(getComputedStyle(at).zoom) || 1;
  return new DOMRect(left * size, top * size, width * size, height * size);
})"""


def click_selector(
    target, selector: str, timeout: float = DEFAULT_E2E_TIMEOUT, *, closed: Callable[[], bool] = lambda: False
) -> None:
    """``closed``: whether the click has closed the page's window. If that destroys the page, no answer comes."""
    wait_for_js(target, "1", timeout=20.0)  # a slow Mac of GitHub's took more than 5 s to open an editor's page
    deadline = time.time() + timeout
    result: list[str | None] = [None]

    def _capture(value):
        result[0] = str(value)

    while time.time() < deadline:
        result[0] = None
        run_js(
            target,
            f"""
            (() => {{
              let node = document.querySelector({json.dumps(selector)});
              if (!node) return "missing";
              if (node.disabled === true || node.getAttribute("aria-disabled") === "true") return "disabled";
              const style = window.getComputedStyle(node);
              if (
                style.display === "none" ||
                style.visibility !== "visible" ||
                style.pointerEvents === "none" ||
                Number(style.opacity) === 0
              ) return `style:${{style.display}}:${{style.visibility}}:${{style.pointerEvents}}:${{style.opacity}}`;
              let rect = {PAGE_BOX}(node);
              if (rect.bottom <= 0 || rect.top >= window.innerHeight) {{
                node.scrollIntoView({{ block: "center", inline: "nearest" }});
                rect = {PAGE_BOX}(node);
              }}
              if (rect.width <= 0 || rect.height <= 0) return `geometry:${{rect.width}}x${{rect.height}}`;
              const left = Math.max(0, rect.left);
              const right = Math.min(window.innerWidth, rect.right);
              const top = Math.max(0, rect.top);
              const bottom = Math.min(window.innerHeight, rect.bottom);
              const clientX = (left + right) / 2;
              const clientY = (top + bottom) / 2;
              if (
                right <= left || bottom <= top
              ) return `viewport ${{innerWidth}}x${{innerHeight}}:${{clientX}},${{clientY}}`;
              const candidates = [
                [clientX, clientY], [left + 2, top + 2], [right - 2, top + 2],
                [left + 2, bottom - 2], [right - 2, bottom - 2],
              ];
              const point = candidates.find(([x, y]) => {{
                const candidateHit = document.elementFromPoint(x, y);
                const currentNode = candidateHit?.closest?.({json.dumps(selector)});
                return candidateHit && (
                  candidateHit === node || node.contains(candidateHit) || currentNode === document.querySelector({json.dumps(selector)})
                );
              }});
              const hit = document.elementFromPoint(clientX, clientY);
              if (!point) {{
                let overlay = hit;
                while (overlay) {{
                  const position = window.getComputedStyle(overlay).position;
                  if (position === "sticky" || position === "fixed") break;
                  overlay = overlay.parentElement;
                }}
                if (overlay) {{
                  const overlayRect = overlay.getBoundingClientRect();
                  const delta = rect.top >= overlayRect.top ? overlayRect.height + 8 : -(overlayRect.height + 8);
                  let scroller = node.parentElement;
                  while (scroller) {{
                    const scrollerStyle = window.getComputedStyle(scroller);
                    const canScroll = /(auto|scroll|overlay)/.test(scrollerStyle.overflowY)
                      && scroller.scrollHeight > scroller.clientHeight;
                    if (canScroll) break;
                    scroller = scroller.parentElement;
                  }}
                  const before = scroller?.scrollTop ?? window.scrollY;
                  if (scroller) scroller.scrollTop += delta;
                  else window.scrollBy(0, delta);
                  const after = scroller?.scrollTop ?? window.scrollY;
                  return `scrolling-overlay:target=${{rect.top}}-${{rect.bottom}}:overlay=${{overlayRect.top}}-${{overlayRect.bottom}}:scroll=${{before}}-${{after}}:max=${{scroller ? scroller.scrollHeight - scroller.clientHeight : document.documentElement.scrollHeight - window.innerHeight}}`
                    + `:by=${{overlay.outerHTML.slice(0, 400)}}`
                    + `:body=${{[...document.body.children].map((n) => `${{n.tagName}}.${{n.className}} ${{n.getBoundingClientRect().height}}`)}}`;
                }}
                if (node.getAttribute("data-sae-click-scroll-attempted") !== "true") {{
                  node.setAttribute("data-sae-click-scroll-attempted", "true");
                  node.scrollIntoView({{ block: "center", inline: "nearest" }});
                  return "scrolling-covered-target";
                }}
                return `covered:${{hit?.tagName || "none"}}:${{hit?.getAttribute?.("data-testid") || ""}}:${{hit?.className || ""}}:command=${{hit?.closest?.('[data-sae-command]')?.getAttribute?.('data-sae-command') || ''}}:html=${{hit?.parentElement?.outerHTML?.slice?.(0, 500) || ''}}:rect=${{rect.left}},${{rect.top}},${{rect.right}},${{rect.bottom}}`;
              }}
              const [clickX, clickY] = point;
              const resolvedNode = document.elementFromPoint(clickX, clickY)?.closest?.({json.dumps(selector)});
              if (resolvedNode) node = resolvedNode;
              node.removeAttribute("data-sae-click-scroll-attempted");
              const base = {{ bubbles: true, button: 0, buttons: 1, clientX: clickX, clientY: clickY, composed: true }};
              if (typeof PointerEvent === "function") {{
                node.dispatchEvent(new PointerEvent("pointerdown", {{ ...base, pointerId: 1, pointerType: "mouse" }}));
              }}
              node.dispatchEvent(new MouseEvent("mousedown", base));
              if (typeof PointerEvent === "function") {{
                node.dispatchEvent(new PointerEvent("pointerup", {{ ...base, buttons: 0, pointerId: 1, pointerType: "mouse" }}));
              }}
              node.dispatchEvent(new MouseEvent("mouseup", {{ ...base, buttons: 0 }}));
              node.dispatchEvent(new MouseEvent("click", {{ ...base, buttons: 0, detail: 1 }}));
              return "clicked";
            }})()
            """,
            _capture,
        )
        while result[0] is None and time.time() < deadline and not closed():
            _run_event_loop_step()
        if result[0] == "clicked" or closed():
            _run_event_loop_step()
            return
        _run_event_loop_step()
    raise TimeoutError(f"Timed out clicking selector: {selector}; last result={result[0]!r}")


def trusted_pointer_to_selector(target, selector: str, *, click: bool, disabled: bool = False) -> None:
    """Move or click through Qt at the center of a verified WebView element, one that is ``disabled`` or not."""
    from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    # A scroll, by this or by the click before, is told to the page with its next frame, and closes its tooltips: the
    # pointer comes after that.
    asked = time.monotonic_ns() // 1000
    point = wait_for_js_condition(
        target,
        f"""
        (() => {{
          const node = document.querySelector({json.dumps(selector)});
          if (!node || (node.disabled || node.getAttribute('aria-disabled') === 'true') !== {json.dumps(disabled)}) return null;
          const middle = () => {{
            const rect = {PAGE_BOX}(node);
            return {{ x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) }};
          }};
          // Scrolled out of the window, or under Anki's Tags area at its bottom, a click would hit something else.
          const reached = ({{ x, y }}) => node.contains(document.elementFromPoint(x, y));
          const drawn = window.__saeDrawn ??= {{}};
          if (drawn.asked !== {asked}) {{
            drawn.asked = {asked};
            const over = () => {{ drawn.for = {asked}; }};
            requestAnimationFrame(over);
            setTimeout(over, 300); // a window that draws nothing
          }}
          if (drawn.for !== {asked}) return null;
          if (reached(middle())) return middle();
          node.scrollIntoView({{ block: "center" }});
          drawn.asked = drawn.for = null;
          return null;
        }})()
        """,
        lambda value: isinstance(value, dict),
        timeout=5.0,
    )
    web_point = QPoint(int(point["x"]), int(point["y"]))
    widget = target.childAt(web_point) or target.focusProxy() or target
    widget_point = widget.mapFrom(target, web_point) if widget is not target else web_point
    if click:
        QTest.mouseClick(
            widget,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            widget_point,
        )
        _run_event_loop_step()
        return
    # On Windows the first move into a window that has just come up can get lost; a user's goes on.
    over = f"document.querySelector({json.dumps(selector)})?.matches(':hover') ?? false"
    for last in (False, False, True):
        QTest.mouseMove(target, QPoint(1, 1))
        _run_event_loop_step()
        QTest.mouseMove(widget, widget_point)
        if last:  # that moved the system's pointer, which something else may cover: tell the page itself
            place = QPointF(widget_point), QPointF(widget.mapToGlobal(widget_point))
            nothing = Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
            QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, *place, *nothing))
        _run_event_loop_step()
        try:
            wait_for_js_condition(target, over, lambda hovered: hovered is True, timeout=1.0)
            return
        except TimeoutError:
            if last:
                raise


def generate_tone(path: Path, duration_s: float, *extra: str) -> None:
    """A deterministic audio fixture, made with the ffmpeg built from the engine's FFmpeg."""
    from tests.e2e.conftest import ffmpeg_tool

    subprocess.run(
        [
            str(ffmpeg_tool("ffmpeg")),
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_s}",
            *extra,
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def generate_tone_silence_tone(path: Path) -> None:
    """0.4 s of a 220 Hz tone, 0.45 s of silence and 0.4 s of 330 Hz: the original's clip for Shorten Pauses. Its
    ffmpeg command needs a silence source the engine's FFmpeg is built without."""
    import math
    import wave
    from array import array

    rate = 44_100

    def tone(frequency: int) -> list[int]:
        return [round(4096 * math.sin(2 * math.pi * frequency * i / rate)) for i in range(int(0.4 * rate))]

    samples = array("h", [*tone(220), *[0] * int(0.45 * rate), *tone(330)])
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
