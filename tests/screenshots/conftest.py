"""Suite #7 of SPEC §8.4: pictures of the add-on's UI in real Anki, compared with approved ones.

    python scripts/dev.py screenshots                      compare
    python scripts/dev.py screenshots --approve            take the pictures as they are now, and look at them in git
    python scripts/dev.py screenshots [--approve] -k ...   some of the tests

A picture lies in approved/<platform>/<theme>/<state>.png. One that differs fails its test, with the approved, the new
and the difference picture in e2e-artifacts/screenshots/. pictures.py says what differing means.

What a picture shows must depend on the add-on's code only, so:
- Text is drawn with the font of font/ (make_font.py tells how it differs from others), the only one fontconfig finds,
  without hinting or subpixel colours. Lengths of text and layout are those of that font on every machine.
- Anki runs offscreen and without a display or a GPU, also where there is one: no window manager, mouse, desktop theme
  or graphics driver takes part. So "linux" is one platform, whatever the distribution. Windows and macOS draw form
  controls and fonts of their own and have no approved pictures yet; there the suite is skipped.
- Only the add-on's own elements are in the picture. Anki's page around them is hidden, and the toolbar has a fixed
  place and width. Anki's colours and its look of buttons remain, as the add-on takes them over.
- Nothing moves: no animation, transition, caret or focus ring. A picture is taken when it matches the approved one,
  or when it has not changed for SETTLED_S. States that pass by (processing, a countdown, a running recording or
  batch) are not photographed.
- Versions, paths and note types are made up.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LINUX = sys.platform.startswith("linux")
if LINUX:  # before Qt starts
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP", "DESKTOP_SESSION", "KDE_FULL_SESSION"):
        os.environ.pop(name, None)
    for name in ("QT_QPA_PLATFORMTHEME", "QT_STYLE_OVERRIDE", "QT_SCREEN_SCALE_FACTORS", "GTK_THEME"):
        os.environ.pop(name, None)
    os.environ |= {
        "FONTCONFIG_FILE": str(HERE / "font" / "fonts.conf"),
        "QT_QPA_PLATFORM": "offscreen",
        "QT_QUICK_BACKEND": "software",
        "QT_SCALE_FACTOR": "1",
        "QT_FONT_DPI": "96",
        "XDG_DATA_DIRS": str(HERE / "font"),  # no icon themes
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
    }
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(
        [
            os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""),
            "--disable-gpu --disable-lcd-text --force-color-profile=srgb --force-device-scale-factor=1",
        ]
    ).strip()

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PyQt6.QtWidgets import QWidget  # noqa: E402

from tests.e2e.conftest import *  # noqa: E402, F403 - the e2e fixtures and hooks
from tests.e2e.conftest import (  # noqa: E402 - * leaves names with _ out
    ROOT,
    _fail_on_unexpected_error_channels,  # noqa: F401
    _guard_unfaked_native_playback,  # noqa: F401
    _isolate_process_global_state,  # noqa: F401
    _no_modal_dialogs,  # noqa: F401
    _restore_canonical_config,  # noqa: F401
)
from tests.e2e.helpers import _run_event_loop_step, run_js, wait_for_js_condition  # noqa: E402
from tests.screenshots import pictures  # noqa: E402
from tests.screenshots.straight import crooked  # noqa: E402

APPROVED = HERE / "approved" / "linux"
OUT = ROOT / "e2e-artifacts" / "screenshots"
APPROVE = os.environ.get("SNAPPY_APPROVE") == "1"
SETTLED_S = 0.25
GIVE_UP_S = 10.0
THEMES = ("light", "dark")
MARGIN = 6  # px around the elements
taken: dict[str, set[str]] = {theme: set() for theme in THEMES}

# The toolbar's place: the same in every version of Anki, with room for a popover under or over it.
STILL = """
*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}
:focus,:focus-visible{outline-color:transparent!important}
"""
ALONE = """
html,body{background:%s!important}
body :not(.sae-controls,.sae-controls *,.sae-tooltip,.sae-tooltip *,.sae-review-open){visibility:hidden!important}
body :is(.sae-controls,.sae-tooltip,.sae-review-open){visibility:visible!important}
.sae-controls:not(#_#_#_#_){position:fixed!important;left:20px!important;top:20px!important;width:860px!important;
margin:0!important;box-sizing:border-box!important;z-index:9}
"""
BACKGROUND = {"light": "#f5f5f5", "dark": "#2c2c2c"}
TOOLBAR = ".sae-controls,.sae-controls>[data-sae-split=file]"
POPOVER = ".sae-menu,.sae-menu-arrow,[aria-expanded=true].sae-split-toggle"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if not LINUX:
        for item in items:
            item.add_marker(pytest.mark.skip(reason="the pictures are approved for Linux only"))


@pytest.fixture(scope="session", autouse=True)
def _empty_artifacts() -> None:
    shutil.rmtree(OUT, ignore_errors=True)


@pytest.fixture(params=THEMES)
def camera(request, anki_mw) -> Iterator[Camera]:
    from aqt.theme import Theme

    anki_mw.set_theme(Theme[request.param.upper()])
    yield Camera(request.param)


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> Iterator[Any]:
    """A test that went through all of its states fails with every picture that differs."""
    result = yield
    camera = pyfuncitem.funcargs.get("camera")
    if isinstance(camera, Camera) and camera.problems:
        pytest.fail("\n".join(camera.problems), pytrace=False)
    return result


class Camera:
    """Takes the pictures of one theme, and remembers what differs until the test has taken all of its pictures."""

    def __init__(self, theme: str) -> None:
        self.theme = theme
        self.problems: list[str] = []

    def prepare(self, web: Any, *, alone: bool = False) -> None:
        """Hold the page still, and with ``alone`` show nothing of it but the add-on's elements."""
        css = STILL + (ALONE % BACKGROUND[self.theme] if alone else "")
        run_js(
            web,
            f"""(() => {{
              if (document.getElementById('shot-style')) return;
              const style = document.createElement('style');
              style.id = 'shot-style';
              style.textContent = {json.dumps(css)};
              document.head.append(style);
            }})()""",
        )
        wait_for_js_condition(web, "!!document.getElementById('shot-style') && document.fonts.status === 'loaded'")

    def elements(self, web: Any, name: str, selector: str = TOOLBAR) -> None:
        """The visible elements that match, in one picture."""

        painted(web)

        def grab() -> np.ndarray:
            left, top, right, bottom = wait_for_js_condition(web, _box_js(selector), bool, timeout=5.0)
            return pictures.pixels(web.grab())[top:bottom, left:right]

        self._measure(web, name)
        self._take(name, grab)

    def page(self, web: Any, name: str) -> None:
        """All of a web view, with the focus on nothing: a window opens with it on its first control."""
        run_js(web, "document.activeElement?.blur()")
        painted(web)
        self._measure(web, name)
        self._take(name, lambda: pictures.pixels(web.grab()))

    def _measure(self, web: Any, name: str) -> None:
        self.problems += [f"{self.theme}/{name}: {what}" for what in crooked(web)]

    def widget(self, widget: QWidget, name: str) -> None:
        self._take(name, lambda: pictures.pixels(widget.grab()))

    def _take(self, name: str, grab: Callable[[], np.ndarray]) -> None:
        assert name not in taken[self.theme], f"two pictures named {name}"
        taken[self.theme].add(name)
        path = APPROVED / self.theme / f"{name}.png"
        approved = pictures.read(path)
        picture, since = grab(), time.monotonic()
        give_up = since + GIVE_UP_S
        while True:
            if not APPROVE and approved is not None and not pictures.difference(approved, picture):
                return
            _run_event_loop_step()
            again = grab()
            now = time.monotonic()
            if not np.array_equal(again, picture):
                picture, since = again, now
                assert now < give_up, f"{name} never stands still"
            elif now - since > SETTLED_S and picture.size and (picture != picture[0, 0]).any():
                break
            assert now < give_up, f"{name} is blank"
        if APPROVE:
            if approved is None or pictures.difference(approved, picture):
                pictures.write(path, picture)
            return
        out = OUT / self.theme
        pictures.write(out / f"{name}.new.png", picture)
        said = f"{self.theme}/{name}: "
        if approved is None:
            self.problems.append(
                f"{said}has no approved picture (dev.py screenshots --approve)\n  {out}/{name}.new.png"
            )
            return
        shutil.copy(path, out / f"{name}.approved.png")
        pictures.write(out / f"{name}.difference.png", pictures.marked(approved, picture))
        files = "".join(f"\n  {out}/{name}.{kind}.png" for kind in ("approved", "new", "difference"))
        self.problems.append(said + pictures.difference(approved, picture) + files)


def painted(web: Any) -> None:
    """The page has drawn what it holds now."""
    run_js(web, "window.__shot = 0, requestAnimationFrame(() => requestAnimationFrame(() => (window.__shot = 1)))")
    wait_for_js_condition(web, "window.__shot === 1", timeout=GIVE_UP_S)


def _box_js(selector: str) -> str:
    """[left, top, right, bottom] around the visible elements that match, in whole pixels; null without any."""
    return f"""
    (() => {{
      const boxes = [...document.querySelectorAll({json.dumps(selector)})]
        .filter((node) => getComputedStyle(node).visibility === 'visible')
        .map((node) => node.getBoundingClientRect()).filter((box) => box.width && box.height);
      if (!boxes.length) return null;
      const side = (of, name) => of(...boxes.map((box) => box[name]));
      return [
        Math.max(0, Math.floor(side(Math.min, 'left')) - {MARGIN}), Math.max(0, Math.floor(side(Math.min, 'top')) - {MARGIN}),
        Math.min(innerWidth, Math.ceil(side(Math.max, 'right')) + {MARGIN}),
        Math.min(innerHeight, Math.ceil(side(Math.max, 'bottom')) + {MARGIN}),
      ];
    }})()
    """  # noqa: E501
