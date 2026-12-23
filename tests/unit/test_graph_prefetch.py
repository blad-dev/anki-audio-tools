"""The graph's analysis ahead of the click (P5): when it starts, for which clips, and when it is dropped."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest
from snappy_audio_editor.graph_prefetch import DELAY_MS, MAX_DURATION_MS, GraphPrefetch

SETTINGS: Any = {"voice_range": "general"}
OTHER: Any = {"voice_range": "child"}


class FakeClient:
    """Requests stay open until ``reply``; a cancelled one is gone, as in EngineClient."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], str]] = []
        self.open: dict[int, Callable[[dict[str, Any]], None]] = {}
        self.cancelled: list[int] = []

    def request(self, method: str, params: dict[str, Any], *, callback, lane, on_reply=None) -> int:
        self.sent.append((method, params, lane))
        self.open[len(self.sent)] = callback
        return len(self.sent)

    def cancel(self, request_id: int) -> None:
        self.cancelled.append(request_id)

    def reply(self, request_id: int, ok: dict[str, Any] | None) -> None:
        self.open.pop(request_id)({"ok": ok} if ok is not None else {"error": {"code": "AQE-MEDIA-001"}})


class FakeTimer:
    def __init__(self) -> None:
        self.running: int | None = None
        self.starts = 0

    def start(self, msec: int) -> None:
        self.running = msec
        self.starts += 1

    def stop(self) -> None:
        self.running = None


@pytest.fixture
def setup() -> tuple[GraphPrefetch, FakeClient, FakeTimer]:
    client, timer = FakeClient(), FakeTimer()
    return GraphPrefetch(lambda: cast("Any", client), timer), client, timer


def test_a_shown_clip_is_probed_then_analyzed_in_the_background_after_the_delay(setup) -> None:
    prefetch, client, timer = setup
    prefetch.add("a.mp3", SETTINGS)
    assert (timer.running, client.sent) == (DELAY_MS, [])
    prefetch.fire()
    assert client.sent == [("probe", {"path": "a.mp3"}, "background")]
    client.reply(1, {"duration_ms": 3000})
    assert client.sent[1:] == [("analyze", {"path": "a.mp3", "settings": SETTINGS}, "background")]
    client.reply(2, {})
    prefetch.fire()
    assert len(client.sent) == 2, "fires once"


@pytest.mark.parametrize(("duration_ms", "analyzed"), [(MAX_DURATION_MS, True), (MAX_DURATION_MS + 1, False)])
def test_only_clips_up_to_10_s_are_analyzed(setup, duration_ms: int, analyzed: bool) -> None:
    prefetch, client, _ = setup
    prefetch.add("a.mp3", SETTINGS)
    prefetch.fire()
    client.reply(1, {"duration_ms": duration_ms})
    assert (len(client.sent) == 2) is analyzed


def test_a_file_that_cannot_be_probed_is_left_alone(setup) -> None:
    prefetch, client, _ = setup
    prefetch.add("gone.mp3", SETTINGS)
    prefetch.fire()
    client.reply(1, None)
    assert len(client.sent) == 1


def test_clear_drops_what_waits_and_what_runs(setup) -> None:
    prefetch, client, timer = setup
    prefetch.add("a.mp3", SETTINGS)
    prefetch.fire()
    prefetch.add("b.mp3", SETTINGS)
    prefetch.clear()
    assert (timer.running, client.cancelled) == (None, [1])
    prefetch.fire()
    assert len(client.sent) == 1


def test_a_probe_reply_already_on_its_way_when_cancelled_starts_no_analysis(setup) -> None:
    prefetch, client, _ = setup
    prefetch.add("a.mp3", SETTINGS)
    prefetch.fire()
    prefetch.clear()
    client.reply(1, {"duration_ms": 3000})
    assert len(client.sent) == 1


def test_drop_cancels_one_file_only(setup) -> None:
    prefetch, client, _ = setup
    prefetch.add("a.mp3", SETTINGS)
    prefetch.add("b.mp3", SETTINGS)
    prefetch.fire()
    prefetch.drop("a.mp3")
    assert client.cancelled == [1]
    client.reply(2, {"duration_ms": 3000})
    assert client.sent[-1][:2] == ("analyze", {"path": "b.mp3", "settings": SETTINGS})


def test_new_settings_replace_the_running_analysis_of_the_file(setup) -> None:
    prefetch, client, timer = setup
    prefetch.add("a.mp3", SETTINGS)
    prefetch.fire()
    client.reply(1, {"duration_ms": 3000})
    prefetch.add("a.mp3", OTHER)
    assert (client.cancelled, timer.starts) == ([2], 2)
    prefetch.fire()
    client.reply(3, {"duration_ms": 3000})
    assert client.sent[-1][1]["settings"] == OTHER


def test_an_analysis_that_is_done_is_not_cancelled_when_the_clip_goes(setup) -> None:
    prefetch, client, _ = setup
    prefetch.add("a.mp3", SETTINGS)
    prefetch.fire()
    client.reply(1, {"duration_ms": 3000})
    client.reply(2, {})
    prefetch.drop("a.mp3")
    assert client.cancelled == []
