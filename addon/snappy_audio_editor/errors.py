"""Error types and the user-facing error codes (kept from the original: AQE-…)."""

from __future__ import annotations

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
AQE_PERSISTENT_UNDO_UNAVAILABLE = "AQE-UNDO-001"
AQE_SETTINGS_INVALID_PAYLOAD = "AQE-SETTINGS-001"


class AudioEditorError(Exception):
    """Base class for errors shown to the user."""


class UnsupportedAudioError(AudioEditorError):
    """The first sound reference has an extension the editor does not handle."""
