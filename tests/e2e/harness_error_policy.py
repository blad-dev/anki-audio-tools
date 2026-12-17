"""Fail-closed E2E error-channel policy (ported from the original)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

PLATFORM_NOISE_PATTERNS: tuple[str, ...] = ()


def unexpected_messages(messages: Iterable[str], allowed_patterns: Sequence[str]) -> tuple[str, ...]:
    compiled = tuple(re.compile(pattern) for pattern in (*PLATFORM_NOISE_PATTERNS, *allowed_patterns))
    return tuple(message for message in messages if not any(pattern.search(message) for pattern in compiled))
