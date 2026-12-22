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


def _sprite_source() -> bytes:
    """A 200x200 white image with a green circle of radius 60 at the centre and a white 10x10 square inside it."""
    image = Image.new("RGB", (200, 200), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 40, 159, 159), fill=(40, 180, 60))
    draw.rectangle((95, 95, 104, 104), fill=(255, 255, 255))
    return _png(image)


def _strip(image_bytes: bytes) -> Image.Image:
    return Image.open(io.BytesIO(GeminiAdapter._strip_white_background(image_bytes))).convert("RGBA")


def test_enclosed_white_is_kept() -> None:
    output = _strip(_sprite_source())

    # The circle spans 40..159, so after trimming with 4 px padding the square's centre (100, 100) moves by 36.
    assert output.getpixel((100 - 36, 100 - 36))[3] == 255


def test_outer_white_is_removed() -> None:
    output = _strip(_sprite_source())

    assert output.getpixel((0, 0))[3] == 0


def test_sprite_is_trimmed_to_its_content() -> None:
    output = _strip(_sprite_source())

    assert abs(output.width - 128) <= 2, output.size
    assert abs(output.height - 128) <= 2, output.size


def test_blank_sprite_is_returned_without_error() -> None:
    blank = _png(Image.new("RGB", (64, 64), (255, 255, 255)))

    output = _strip(blank)

    assert output.size == (64, 64)
