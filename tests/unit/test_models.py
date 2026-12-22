"""The engine's models are freed 120 s after the last editor with audio closed (SPEC §5.2)."""

from __future__ import annotations

from collections.abc import Callable

from addon.snappy_audio_editor.models import CHECK_MS, KEEP_MS, ModelKeeper


class Clock:
    def __init__(self) -> None:
        self.due: list[Callable[[], None]] = []

    def schedule(self, ms: int, fn: Callable[[], None]) -> None:
        assert ms == CHECK_MS
        self.due.append(fn)

    def pass_ms(self, ms: int) -> None:
        for _ in range(ms // CHECK_MS):
            due, self.due = self.due, []
            for fn in due:
                fn()


def test_models_stay_while_an_editor_shows_audio_and_go_120_s_after_the_last_one_closed() -> None:
    clock, released, shown = Clock(), [], [True]
    keeper = ModelKeeper(lambda: shown[0], lambda: released.append(1), clock.schedule)
    assert not clock.due  # nothing to watch before the first use
    keeper.used()
    clock.pass_ms(10 * KEEP_MS)
    shown[0] = False
    clock.pass_ms(KEEP_MS - CHECK_MS)
    assert not released
    clock.pass_ms(CHECK_MS)
    assert released == [1]
    assert not clock.due  # and nothing after


def test_an_editor_opened_again_or_another_use_starts_the_wait_afresh() -> None:
    clock, released, shown = Clock(), [], [False]
    keeper = ModelKeeper(lambda: shown[0], lambda: released.append(1), clock.schedule)
    keeper.used()
    clock.pass_ms(KEEP_MS - CHECK_MS)
    keeper.used()
    assert len(clock.due) == 1
    clock.pass_ms(KEEP_MS - CHECK_MS)
    shown[0] = True
    clock.pass_ms(CHECK_MS)
    shown[0] = False
    clock.pass_ms(KEEP_MS - CHECK_MS)
    assert not released
    clock.pass_ms(CHECK_MS)
    assert released == [1]
    keeper.used()
    clock.pass_ms(KEEP_MS)
    assert released == [1, 1]
