"""The pictures of README.md, taken in a real Anki: ``python scripts/dev.py readme-pictures`` writes docs/images/.

They are for people to look at, so they use this computer's fonts, twice the pixels, and the add-on's defaults; nothing
compares them (tests/screenshots does that for every state of the UI).
"""

from __future__ import annotations

import os

os.environ |= {"QT_QPA_PLATFORM": "offscreen", "QT_SCREEN_SCALE_FACTORS": "2", "QT_FONT_DPI": "96"}
os.environ.pop("DISPLAY", None)
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"

from tests.e2e.conftest import *  # noqa: F403 - the e2e fixtures and hooks
from tests.e2e.conftest import (  # * leaves names with _ out
    _fail_on_unexpected_error_channels,  # noqa: F401
    _guard_unfaked_native_playback,  # noqa: F401
    _isolate_process_global_state,  # noqa: F401
    _no_modal_dialogs,  # noqa: F401
    _restore_canonical_config,  # noqa: F401
)
