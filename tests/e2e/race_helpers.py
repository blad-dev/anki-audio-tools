"""Hold engine results mid-flight, for the busy and stale-result scenarios (F-OPS-22).

Ported idea of the original's e2e/race_helpers.py DelayedRenderer. v2 renders in the engine, so the
seam is the engine client: each reply waits on the reader thread, before the media copy, until released.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from tests.e2e.conftest import import_runtime_addon_module
from tests.e2e.helpers import wait_for_condition


class HeldReplies:
    def __init__(self, monkeypatch) -> None:
        self.arrived = threading.Event()
        self.release = threading.Event()
        self.completed = threading.Event()
        client = import_runtime_addon_module(".runtime").client()
        request = client.request

        def held_request(method: str, params: dict[str, Any], *, on_reply=None, **kwargs: Any) -> int:
            if kwargs.get("lane") == "background":  # the graph's prefetch is not what these tests hold
                return request(method, params, on_reply=on_reply, **kwargs)

            def hold(reply: dict[str, Any]) -> dict[str, Any]:
                self.arrived.set()
                self.release.wait(30.0)
                try:
                    return on_reply(reply) if on_reply is not None else reply
                finally:
                    self.completed.set()

            return request(method, params, on_reply=hold, **kwargs)

        monkeypatch.setattr(client, "request", held_request)

    def wait_arrived(self) -> None:
        """The engine's result is back and waits before its media copy."""
        wait_for_condition(self.arrived.is_set, timeout=10.0, message="engine reply did not arrive")

    def allow_completion(self) -> None:
        self.release.set()

    def wait_completed(self) -> None:
        wait_for_condition(self.completed.is_set, timeout=10.0, message="held reply did not complete")


def generated_files(media_dir: Path) -> list[str]:
    return sorted(path.name for path in media_dir.glob("*__aqe_*"))
