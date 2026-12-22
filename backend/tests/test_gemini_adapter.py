"""Tests for the background shape: requested at 16:9, cropped and never stretched to the board."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
from typing import Any

from PIL import Image, ImageDraw

from backend.ai.gemini_adapter import GeminiAdapter


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_square_source_is_cropped_not_stretched() -> None:
    source = Image.new("RGB", (1024, 1024), (0, 0, 0))
    ImageDraw.Draw(source).ellipse((512 - 200, 512 - 200, 512 + 200, 512 + 200), fill=(255, 255, 255))

    output = Image.open(io.BytesIO(GeminiAdapter._resize_background_to_canvas(_png(source), 1280, 720)))

    assert output.size == (1280, 720)
    left, top, right, bottom = output.convert("L").point(lambda value: 255 if value > 128 else 0).getbbox()
    assert abs((right - left) - (bottom - top)) <= 4, (left, top, right, bottom)


def test_wide_source_is_resized_without_a_crop() -> None:
    source = Image.new("RGB", (1344, 768), (0, 0, 0))
    ImageDraw.Draw(source).rectangle((0, 0, 9, 767), fill=(255, 0, 0))

    output = Image.open(io.BytesIO(GeminiAdapter._resize_background_to_canvas(_png(source), 1280, 720)))

    assert output.size == (1280, 720)
    red, green, blue = output.convert("RGB").getpixel((2, 360))
    assert red > 200 and green < 50 and blue < 50


def test_gemini_image_request_carries_the_aspect_ratio(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_IMAGE_MODEL", raising=False)
    adapter = GeminiAdapter()
    recorded: dict[str, Any] = {}

    async def _generate_content(**kwargs: Any) -> SimpleNamespace:
        recorded.update(kwargs)
        part = SimpleNamespace(
            inline_data=SimpleNamespace(data=b"image", mime_type="image/png"), thought=False
        )
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

    adapter._client = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=_generate_content))
    )

    image_bytes, mime = asyncio.run(adapter._generate_image_bytes("x", aspect_ratio="16:9"))

    assert (image_bytes, mime) == (b"image", "image/png")
    assert recorded["config"].image_config.aspect_ratio == "16:9"
