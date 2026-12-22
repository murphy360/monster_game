"""The one rule for what makes a level playable.

A valid level has MIN_WINDOWS to MAX_WINDOWS playable windows. A playable window is at least
MIN_WINDOW_WIDTH_RATIO of the board's width and MIN_WINDOW_HEIGHT_RATIO of its height, and no two overlap.
These are the owner's starting values (2026-11-13). If real backgrounds fail too often, lower the ratios first.
"""

from __future__ import annotations

from typing import Any

MIN_WINDOWS = 6
MAX_WINDOWS = 9
MIN_WINDOW_WIDTH_RATIO = 0.09
MIN_WINDOW_HEIGHT_RATIO = 0.12


def _area(window: dict[str, Any]) -> int:
    return int(window["width"]) * int(window["height"])


def _overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a["x"] < b["x"] + b["width"]
        and b["x"] < a["x"] + a["width"]
        and a["y"] < b["y"] + b["height"]
        and b["y"] < a["y"] + a["height"]
    )


def playable_windows(windows: list[dict], board_width: int, board_height: int) -> list[dict]:
    """Return the windows a player can tap, sorted by (y, x).

    1. Drop a window narrower than board_width * MIN_WINDOW_WIDTH_RATIO or shorter than
       board_height * MIN_WINDOW_HEIGHT_RATIO.
    2. Where two boxes overlap, drop the smaller one.
    3. If more than MAX_WINDOWS remain, keep the MAX_WINDOWS largest by area.
    """
    min_width = board_width * MIN_WINDOW_WIDTH_RATIO
    min_height = board_height * MIN_WINDOW_HEIGHT_RATIO
    big_enough = [win for win in windows if win["width"] >= min_width and win["height"] >= min_height]

    # Largest first, so each window is only checked against bigger ones that were kept.
    kept: list[dict] = []
    for win in sorted(big_enough, key=_area, reverse=True):
        if not any(_overlaps(win, other) for other in kept):
            kept.append(win)

    kept = kept[:MAX_WINDOWS]
    return sorted(kept, key=lambda win: (win["y"], win["x"]))


def level_problems(windows: list[dict], board_width: int, board_height: int) -> list[str]:
    """Return plain sentences saying why a level is not valid. Empty when it is valid.

    *windows* are the playable windows (see ``playable_windows``).
    """
    problems: list[str] = []
    if len(windows) < MIN_WINDOWS:
        problems.append(f"Only {len(windows)} playable windows; a level needs at least {MIN_WINDOWS}.")
    return problems
