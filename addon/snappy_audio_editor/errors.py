"""Error types and the user-facing error codes (kept from the original: AQE-…)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .l10n import tr

if TYPE_CHECKING:
    from urllib.error import URLError

AQE_MEDIA_CURRENT_FIELD_AUDIO_MISSING = "AQE-MEDIA-001"
AQE_MEDIA_REFERENCED_AUDIO_MISSING = "AQE-MEDIA-002"
AQE_RUNTIME_ASSET_MISSING = "AQE-RUNTIME-003"
AQE_RUNTIME_ENGINE_STOPPED = "AQE-RUNTIME-004"
AQE_RUNTIME_ENGINE_FAILED = "AQE-RUNTIME-005"
AQE_RUNTIME_ENGINE_MISMATCH = "AQE-RUNTIME-006"
AQE_AUDIO_PROCESSING_FAILED = "AQE-AUDIO-001"
AQE_GRAPH_ANALYSIS_FAILED = "AQE-GRAPH-001"
AQE_FILE_REVEAL_FAILED = "AQE-FILE-001"
AQE_SHARE_FAILED = "AQE-SHARE-001"
AQE_RECORDING_FAILED = "AQE-RECORDING-001"
AQE_PERSISTENT_UNDO_UNAVAILABLE = "AQE-UNDO-001"
AQE_SETTINGS_INVALID_PAYLOAD = "AQE-SETTINGS-001"
AQE_BATCH_INVALID_REQUEST = "AQE-BATCH-001"
SUPPORT_REPORT_HINT = tr("Open Settings > Diagnostics to copy logs for the developer.")

SITE = "https://ganqqwerty.github.io/anki-audio-tools/"
_HELP = f"{SITE}errors/"
# The codes that have a page there, as in ui/src/editor/links.ts; those this version added have none.
EXPLAINED = (
    "AUDIO-001 BATCH-001 GRAPH-001 MEDIA-001 MEDIA-002 PLAYBACK-002 RECORDING-001 RUNTIME-003 SETTINGS-001 UNDO-001"
)


def coded(code: str, message: str) -> str:
    """An error as a line of text: its code, the message and where the original's site explains it."""
    message = message.strip()
    if message.startswith("AQE-"):
        return message
    page = f" Help: {_HELP}{code}/" if code.removeprefix("AQE-") in EXPLAINED.split() else ""
    return f"{code}: {message}{page}"


class AudioEditorError(Exception):
    """Base class for errors shown to the user."""


class UnsupportedAudioError(AudioEditorError):
    """The first sound reference has an extension the editor does not handle."""


def why_no_connection(error: URLError) -> object:
    """The reason to show. Windows' and macOS' own certificate checks (Anki's truststore) give a text that Python
    would show as ``('…',)``."""
    from ssl import SSLError

    reason = error.reason
    if isinstance(reason, SSLError) and len(reason.args) == 1:
        return reason.args[0]
    return reason
