"""Tests for POST /generate-level: an invalid background is never shown or saved."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

from backend import storage
from backend.ai.base import AIGenerator, BackgroundAttemptCallback, GeneratedBackground
from backend.ai.dependencies import get_ai_generator
from backend.ai.window_outline import outline_windows_from_image
from backend.main import app
from backend.routes import generate_level

client = TestClient(app)

SPRITE_URL = "data:image/png;base64,iVBORw0KGgo="


def _eight_window_background() -> str:
    """A 1280x720 scene with eight 150x150 fuchsia windows, each with a 2 px black outline."""
    image = Image.new("RGB", (1280, 720), (40, 60, 90))
    pixels = image.load()
    for row in range(2):
        for col in range(4):
            x0 = 100 + col * 290
            y0 = 120 + row * 300
            for y in range(y0 - 2, y0 + 152):
                for x in range(x0 - 2, x0 + 152):
                    pixels[x, y] = (0, 0, 0)
            for y in range(y0, y0 + 150):
                for x in range(x0, x0 + 150):
                    pixels[x, y] = (255, 0, 255)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


class FakeAI(AIGenerator):
    def __init__(self, background: GeneratedBackground) -> None:
        self._background = background

    async def generate_level_config(self, theme: str) -> dict[str, Any]:
        return {"title": f"{theme} test", "monster_descriptions": [f"monster {i}" for i in range(8)]}

    async def generate_background(
        self,
        theme: str,
        on_attempt: BackgroundAttemptCallback | None = None,
    ) -> GeneratedBackground:
        return self._background

    async def extract_bounding_boxes(self, image_url: str) -> list[dict[str, Any]]:
        return []

    async def generate_sprite(self, character_description: str) -> str:
        return SPRITE_URL


def _run(background: GeneratedBackground, making_sausage: bool = False) -> dict[str, list[dict]]:
    app.dependency_overrides[get_ai_generator] = lambda: FakeAI(background)
    try:
        response = client.post(
            "/generate-level",
            json={"theme": "test", "generate_images": True, "making_sausage": making_sausage},
        )
    finally:
        app.dependency_overrides.pop(get_ai_generator, None)
    assert response.status_code == 200

    events: dict[str, list[dict]] = {}
    for block in response.text.split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) != 2:
            continue
        name = lines[0].removeprefix("event: ")
        events.setdefault(name, []).append(json.loads(lines[1].removeprefix("data: ")))
    return events


def _level_files(directory) -> list[str]:
    if not os.path.isdir(directory):
        return []
    return [name for name in os.listdir(directory) if name.endswith(".json") and not name.startswith("_")]


def test_invalid_background_emits_generation_failed_and_saves_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(storage, "LEVELS_DIR", str(tmp_path))
    background: GeneratedBackground = {
        "image_url": "",
        "window_key_color": "#FF00FF",
        "color_decision": {
            "attempt": 3,
            "problems": ["Only 4 playable windows; a level needs at least 6."],
        },
        "valid": False,
    }

    events = _run(background)

    assert events["generation_failed"] == [
        {"attempts": 3, "problems": ["Only 4 playable windows; a level needs at least 6."]}
    ]
    assert "layout" not in events
    assert "done" in events
    assert _level_files(tmp_path) == []


def test_valid_background_emits_layout_and_saves(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(storage, "LEVELS_DIR", str(tmp_path))
    background: GeneratedBackground = {
        "image_url": _eight_window_background(),
        "window_key_color": "#FF00FF",
        "color_decision": {"attempt": 1, "problems": []},
        "valid": True,
    }

    events = _run(background)

    assert "generation_failed" not in events
    assert len(events["layout"]) == 1
    assert len(events["layout"][0]["windows"]) == 8
    assert len(_level_files(tmp_path)) == 1


def test_making_sausage_run_is_not_saved(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(storage, "LEVELS_DIR", str(tmp_path))
    background: GeneratedBackground = {
        "image_url": _eight_window_background(),
        "window_key_color": "#FF00FF",
        "color_decision": {"attempt": 1, "problems": []},
        "valid": True,
    }

    events = _run(background, making_sausage=True)

    assert len(events["layout"]) == 1
    assert _level_files(tmp_path) == []


def test_detector_runs_once_per_level(tmp_path, monkeypatch) -> None:
    """The generator's detector result is reused: the route does not run detection a second time."""
    monkeypatch.setattr(storage, "LEVELS_DIR", str(tmp_path))
    image_url = _eight_window_background()
    outline = asyncio.run(outline_windows_from_image(image_url, "#FF00FF"))
    background: GeneratedBackground = {
        "image_url": image_url,
        "window_key_color": "#FF00FF",
        "color_decision": {"attempt": 1, "problems": []},
        "valid": True,
        "outline": outline,
    }

    async def _must_not_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("the route ran detection again")

    monkeypatch.setattr(generate_level, "outline_windows_from_image", _must_not_run)

    events = _run(background)

    assert "generation_failed" not in events
    assert len(events["layout"]) == 1
    assert len(events["layout"][0]["windows"]) == 8
