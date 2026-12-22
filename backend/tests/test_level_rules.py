"""Tests for the one rule that decides what a playable level is."""

from backend.ai.level_rules import MAX_WINDOWS, level_problems, playable_windows

BOARD_WIDTH = 1280
BOARD_HEIGHT = 720


def _window(x: int, y: int, width: int = 150, height: int = 150) -> dict:
    return {"x": x, "y": y, "width": width, "height": height}


def _row_of(count: int) -> list[dict]:
    """*count* non-overlapping 150x150 windows, in rows of five."""
    return [_window(20 + (index % 5) * 240, 20 + (index // 5) * 230) for index in range(count)]


def test_small_windows_are_not_playable() -> None:
    windows = [_window(100, 100, 26, 22), _window(400, 100)]

    playable = playable_windows(windows, BOARD_WIDTH, BOARD_HEIGHT)

    assert playable == [_window(400, 100)]


def test_the_smaller_of_two_overlapping_windows_is_dropped() -> None:
    big = _window(100, 100, 200, 200)
    small = _window(250, 250, 150, 150)

    playable = playable_windows([small, big], BOARD_WIDTH, BOARD_HEIGHT)

    assert playable == [big]


def test_more_than_nine_keeps_the_nine_largest() -> None:
    windows = _row_of(10)
    windows[3] = {**windows[3], "width": 160, "height": 160}
    windows[7] = {**windows[7], "width": 120, "height": 120}

    playable = playable_windows(windows, BOARD_WIDTH, BOARD_HEIGHT)

    assert len(playable) == MAX_WINDOWS
    assert windows[7] not in playable
    assert windows[3] in playable
    assert playable == sorted(playable, key=lambda win: (win["y"], win["x"]))


def test_five_windows_is_a_problem() -> None:
    playable = playable_windows(_row_of(5), BOARD_WIDTH, BOARD_HEIGHT)

    assert level_problems(playable, BOARD_WIDTH, BOARD_HEIGHT) == [
        "Only 5 playable windows; a level needs at least 6."
    ]


def test_six_windows_is_valid() -> None:
    playable = playable_windows(_row_of(6), BOARD_WIDTH, BOARD_HEIGHT)

    assert len(playable) == 6
    assert level_problems(playable, BOARD_WIDTH, BOARD_HEIGHT) == []
