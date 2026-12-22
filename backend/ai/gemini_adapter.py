"""Concrete AIGenerator implementation backed by Google Gemini.

Uses:
- ``gemini-2.5-flash`` (or ``GEMINI_TEXT_MODEL``) for text generation and vision.
- ``gemini-2.5-flash-image`` (or ``GEMINI_IMAGE_MODEL``) for image generation.

Two image-generation backends are supported automatically:
- Imagen models (model name starts with ``imagen``): uses ``generate_images``.
- Nano Banana / Gemini image models: uses ``generate_content`` with
  ``response_modalities=["IMAGE"]``.

The adapter reads ``GEMINI_API_KEY`` from the environment (or a .env file
loaded by python-dotenv). Model IDs can be overridden with
``GEMINI_TEXT_MODEL`` and ``GEMINI_IMAGE_MODEL``.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import re
from collections import deque
from typing import Any

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import types as genai_types
from PIL import Image

from .base import AIGenerator, BackgroundAttemptCallback, GeneratedBackground
from .level_rules import MAX_WINDOWS, MIN_WINDOWS, level_problems, playable_windows
from .window_outline import outline_windows_from_image

load_dotenv()

logger = logging.getLogger(__name__)


class GeminiAdapter(AIGenerator):
    """AIGenerator implementation using Google Gemini models."""

    # Text / vision model
    DEFAULT_TEXT_MODEL = "gemini-2.5-flash"
    # Image generation model (Nano Banana by default)
    DEFAULT_IMAGE_MODEL = "gemini-2.5-flash-image"
    BACKGROUND_WIDTH = 1280
    BACKGROUND_HEIGHT = 720
    BACKGROUND_MAX_RETRIES = 3
    # A background whose shape is off the board's by more than this fraction is cropped, never stretched.
    ASPECT_RATIO_CROP_TOLERANCE = 0.02
    TARGET_WINDOW_COUNT_MIN = MIN_WINDOWS
    TARGET_WINDOW_COUNT_MAX = MAX_WINDOWS
    # Fuchsia is the default key color. Lime is the second choice, used from the third attempt on.
    WINDOW_KEY_COLORS = ("#FF00FF", "#A7EF46")
    WINDOW_KEY_COLOR_LABELS = {
        "#FF00FF": "neon fuchsia",
        "#A7EF46": "neon lime",
    }

    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise OSError(
                "GEMINI_API_KEY environment variable is not set. "
                "Create a .env file in the backend/ directory with GEMINI_API_KEY=<your key>."
            )
        self._client = genai.Client(api_key=api_key)
        self._text_model = os.getenv("GEMINI_TEXT_MODEL", self.DEFAULT_TEXT_MODEL)
        self._image_model = os.getenv("GEMINI_IMAGE_MODEL", self.DEFAULT_IMAGE_MODEL)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def generate_level_config(self, theme: str) -> dict[str, Any]:
        """Ask Gemini to produce a JSON level configuration."""
        prompt = (
            f"You are a game designer for a whack-a-mole style monster game.\n"
            f"Theme: {theme}\n\n"
            "Return ONLY a JSON object (no markdown fences) with this exact shape:\n"
            "{\n"
            '  "title": "<level name>",\n'
            '  "monster_names": ["<short spooky name for monster 1>", ...],\n'
            '  "monster_flavor": ["<one short punchy tagline for monster 1>", ...],\n'
            '  "monster_descriptions": ["<detailed image-generation description for monster 1>", ...]\n'
            "}\n\n"
            "monster_names: short, evocative names (2-4 words, e.g. 'The Wailing Widow').\n"
            "monster_flavor: one witty or spooky sentence shown to the player while loading.\n"
            "monster_descriptions: detailed visual descriptions used to generate sprite art."
        )
        response = await self._client.aio.models.generate_content(
            model=self._text_model,
            contents=prompt,
        )
        raw = response.text.strip()
        # Strip optional markdown fences
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
        return json.loads(raw)

    @staticmethod
    def _strip_white_background(image_bytes: bytes, threshold: int = 240) -> bytes:
        """Make the white around a sprite transparent, trim to the sprite, and return PNG bytes.

        Only near-white pixels (every channel at or above *threshold*) connected to the image's outer edge are
        removed, by a 4-neighbour flood fill from the edge. White enclosed by the monster (eyes, teeth,
        highlights) stays.
        """
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        width, height = img.size
        pixels = img.load()

        def _near_white(x: int, y: int) -> bool:
            r, g, b, _ = pixels[x, y]
            return r >= threshold and g >= threshold and b >= threshold

        reached = bytearray(width * height)
        queue: deque[tuple[int, int]] = deque()

        def _enqueue(x: int, y: int) -> None:
            idx = y * width + x
            if not reached[idx] and _near_white(x, y):
                reached[idx] = 1
                queue.append((x, y))

        for x in range(width):
            _enqueue(x, 0)
            _enqueue(x, height - 1)
        for y in range(height):
            _enqueue(0, y)
            _enqueue(width - 1, y)

        while queue:
            x, y = queue.popleft()
            r, g, b, _ = pixels[x, y]
            pixels[x, y] = (r, g, b, 0)
            if x > 0:
                _enqueue(x - 1, y)
            if x < width - 1:
                _enqueue(x + 1, y)
            if y > 0:
                _enqueue(x, y - 1)
            if y < height - 1:
                _enqueue(x, y + 1)

        img = GeminiAdapter._trim_to_content(img)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def _trim_to_content(image: Image.Image, padding: int = 4) -> Image.Image:
        """Crop to the pixels with alpha above 0, grown by *padding* and kept inside the image.

        An image with no visible pixel is returned unchanged.
        """
        bbox = image.getchannel("A").getbbox()
        if bbox is None:
            return image
        left, top, right, bottom = bbox
        return image.crop(
            (
                max(0, left - padding),
                max(0, top - padding),
                min(image.width, right + padding),
                min(image.height, bottom + padding),
            )
        )

    @staticmethod
    def _resize_background_to_canvas(
        image_bytes: bytes,
        target_width: int,
        target_height: int,
    ) -> bytes:
        """Fit a generated background to an exact target pixel canvas without stretching it.

        When the source's width-to-height ratio differs from the target's by more than
        ASPECT_RATIO_CROP_TOLERANCE, the source is first cropped to the target ratio around its centre.
        """
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        source_width, source_height = img.size
        source_ratio = source_width / source_height
        target_ratio = target_width / target_height
        cropped = abs(source_ratio - target_ratio) / target_ratio > GeminiAdapter.ASPECT_RATIO_CROP_TOLERANCE
        if cropped:
            if source_ratio > target_ratio:
                crop_width = round(source_height * target_ratio)
                left = (source_width - crop_width) // 2
                img = img.crop((left, 0, left + crop_width, source_height))
            else:
                crop_height = round(source_width / target_ratio)
                top = (source_height - crop_height) // 2
                img = img.crop((0, top, source_width, top + crop_height))
        logger.info(
            "Background raw size %dx%d, crop to %dx%d ratio %s",
            source_width,
            source_height,
            target_width,
            target_height,
            "applied" if cropped else "not needed",
        )
        resized = img.resize((target_width, target_height), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def _strip_markdown_fences(raw: str) -> str:
        """Remove optional markdown code fences from model output."""
        raw = raw.strip()
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
        return raw.strip()

    @classmethod
    def _safe_load_json(cls, raw: str, default: Any) -> Any:
        """Best-effort JSON parse with a safe fallback value."""
        try:
            return json.loads(cls._strip_markdown_fences(raw))
        except json.JSONDecodeError:
            logger.warning("Failed to parse model JSON; using fallback value")
            return default

    async def _has_occupied_windows(self, image_bytes: bytes, mime_type: str) -> bool:
        """Return True when the generated background already contains characters in windows."""
        image_part = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
        prompt = (
            "Check whether this scene has any people, monsters, animals, or characters inside "
            "the INTERIOR area of architectural windows/openings where gameplay sprites should appear. "
            "Ignore characters that are outside openings (for example on rooftops, balconies, decks, or ground). "
            'Respond with ONLY JSON object: {"has_occupied_windows": true|false}.'
        )
        response = await self._client.aio.models.generate_content(
            model=self._text_model,
            contents=[image_part, prompt],
        )
        parsed = self._safe_load_json(response.text or "", {"has_occupied_windows": False})
        return bool(parsed.get("has_occupied_windows", False))

    async def _generate_image_bytes(self, prompt: str, aspect_ratio: str = "1:1") -> tuple[bytes, str]:
        """Generate an image and return (raw_bytes, mime_type), routing to the correct API."""
        if self._image_model.lower().startswith("imagen"):
            result = await self._client.aio.models.generate_images(
                model=self._image_model,
                prompt=prompt,
                config=genai_types.GenerateImagesConfig(
                    number_of_images=1,
                    aspect_ratio=aspect_ratio,
                ),
            )
            return result.generated_images[0].image.image_bytes, "image/png"
        else:
            # Nano Banana / Gemini image models use generate_content
            response = await self._client.aio.models.generate_content(
                model=self._image_model,
                contents=prompt,
                config=genai_types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=genai_types.ImageConfig(aspect_ratio=aspect_ratio),
                ),
            )
            for part in response.candidates[0].content.parts:
                if part.inline_data is not None and not getattr(part, "thought", False):
                    return part.inline_data.data, part.inline_data.mime_type or "image/png"
            raise ValueError("No image part found in Gemini response")

    async def _generate_image(self, prompt: str, aspect_ratio: str = "1:1") -> str:
        """Generate an image and return a data-URI."""
        image_bytes, mime = await self._generate_image_bytes(prompt, aspect_ratio)
        b64 = base64.b64encode(image_bytes).decode()
        return f"data:{mime};base64,{b64}"

    @classmethod
    def _window_key_color_list_text(cls) -> str:
        """Return supported key colors with text aliases for prompting."""
        return ", ".join(
            f"{color} ({cls.WINDOW_KEY_COLOR_LABELS.get(color, 'key color')})"
            for color in cls.WINDOW_KEY_COLORS
        )

    @classmethod
    def _window_key_color_label(cls, color: str) -> str:
        """Return a human-friendly text alias for a supported key color."""
        return cls.WINDOW_KEY_COLOR_LABELS.get(color, "key color")

    async def generate_background(
        self,
        theme: str,
        on_attempt: BackgroundAttemptCallback | None = None,
    ) -> GeneratedBackground:
        """Generate a background image and return a data-URI plus key-color metadata."""
        try:
            last_key_color = self.WINDOW_KEY_COLORS[0]
            last_image_url = ""
            last_outline: dict[str, Any] | None = None
            last_decision: dict[str, Any] = {
                "supported_key_colors": list(self.WINDOW_KEY_COLORS),
                "message": "No attempts completed",
            }
            for attempt in range(1, self.BACKGROUND_MAX_RETRIES + 1):
                chosen_key_color = self.WINDOW_KEY_COLORS[0] if attempt <= 2 else self.WINDOW_KEY_COLORS[1]
                chosen_key_color_label = self._window_key_color_label(chosen_key_color)
                other_key_colors = [c for c in self.WINDOW_KEY_COLORS if c != chosen_key_color]
                other_key_colors_text = ", ".join(
                    f"{c} ({self._window_key_color_label(c)})" for c in other_key_colors
                )
                prompt = (
                    f"A detailed game background scene for a whack-a-mole monster game. "
                    f"Theme: {theme}. "
                    "The scene must show architecture with clearly visible rectangular windows/openings that are EMPTY and unobstructed. "
                    f"Include exactly {self.TARGET_WINDOW_COUNT_MIN} to {self.TARGET_WINDOW_COUNT_MAX} window openings "
                    "in total - no more, even if the architecture style (e.g. a tall or multi-story building) would "
                    "suggest more floors or windows than that; treat any additional windows as shuttered, painted "
                    "over, or simply omitted from the facade. "
                    "Make every window opening large: each at least one tenth of the image width and one eighth of "
                    "the image height, with clear wall between neighbouring openings. "
                    f"This scene uses a chroma-key mask color of {chosen_key_color} ({chosen_key_color_label}). "
                    "Use ONLY that exact color for opening interiors and for one solid outer border band. "
                    f"{chosen_key_color} is a technical chroma-key marker, like a video-production green screen - it is "
                    "NOT a material or lit surface that exists within the scene. Render it as a completely flat, "
                    "unlit, maximum-saturation digital color swatch: it must NOT be tinted, dimmed, warmed, cooled, "
                    "shaded, or blended with the scene's ambient lighting, shadows, or overall color grading the way "
                    "every other part of the image is. It should look like an overlay pasted on top of the finished "
                    "artwork, jarringly artificial against the scene, not harmonized with it. "
                    "For each opening, the interior fill must be a single flat block of that exact color, surrounded by EXACTLY ONE continuous 2-pixel pure black (#000000) outline. "
                    "Immediately outside that black opening outline, use normal scene colors (non-mask), and do not place the chosen color outside the outline. "
                    "At the image edge, draw EXACTLY ONE solid outer border band in that exact color, 10-15 pixels wide, around the entire image. "
                    "Immediately inside that border band, draw EXACTLY ONE continuous 2-pixel pure black (#000000) rectangle on all four sides. "
                    "On the scene side of that black rectangle, there must be zero chosen-color pixels. "
                    "Do not use the chosen color anywhere else in the scene outside opening interiors and the single outer border band. "
                    f"Avoid using these other reserved mask colors in scene content: {other_key_colors_text}. "
                    "Do not include monsters, creatures, people, silhouettes, faces, or characters inside windows/openings. "
                    "Do not include any text, letters, numbers, symbols, logos, signs, labels, watermarks, or UI elements anywhere in the image. Cartoon/illustrated style, vivid colours. "
                    f"Attempt variation {attempt}: emphasize clean, empty opening interiors suitable for sprite pop-outs."
                )
                image_bytes, _ = await self._generate_image_bytes(prompt, aspect_ratio="16:9")
                fixed = await asyncio.to_thread(
                    self._resize_background_to_canvas,
                    image_bytes,
                    self.BACKGROUND_WIDTH,
                    self.BACKGROUND_HEIGHT,
                )
                has_occupied_windows = await self._has_occupied_windows(fixed, "image/png")
                attempt_image_url = "data:image/png;base64," + base64.b64encode(fixed).decode()
                outlined = await outline_windows_from_image(attempt_image_url, chosen_key_color)
                selected_key_color = outlined["window_key_color"]
                selected_window_count = len(outlined["windows"])
                playable = playable_windows(
                    outlined["windows"], outlined["board_width"], outlined["board_height"]
                )
                problems = level_problems(playable, outlined["board_width"], outlined["board_height"])
                if has_occupied_windows:
                    problems.append("A window already has a character in it.")
                last_key_color = selected_key_color
                last_outline = outlined
                last_image_url = attempt_image_url
                last_decision = {
                    "supported_key_colors": list(self.WINDOW_KEY_COLORS),
                    "candidate_key_colors": outlined["candidate_key_colors"],
                    "prompt_requested_key_color": chosen_key_color,
                    "selected_key_color": selected_key_color,
                    "selected_window_count": selected_window_count,
                    "playable_window_count": len(playable),
                    "problems": problems,
                    "boundary_color": outlined["boundary_color"],
                    "has_occupied_windows": has_occupied_windows,
                    "attempt": attempt,
                    "candidate_scores": [
                        {
                            "key_color": selected_key_color,
                            "window_count": selected_window_count,
                            "windows": outlined["windows"],
                        }
                    ],
                }

                is_valid_attempt = not has_occupied_windows and not problems

                if on_attempt is not None:
                    attempt_status = "success" if is_valid_attempt else "retrying"
                    try:
                        await on_attempt(
                            {
                                "attempt": attempt,
                                "max_attempts": self.BACKGROUND_MAX_RETRIES,
                                "status": attempt_status,
                                "url": attempt_image_url,
                                "window_key_color": selected_key_color,
                                "color_decision": dict(last_decision),
                            }
                        )
                    except Exception as exc:
                        logger.warning("Attempt callback failed: %s", exc)

                if is_valid_attempt:
                    return {
                        "image_url": attempt_image_url,
                        "window_key_color": selected_key_color,
                        "color_decision": last_decision,
                        "valid": True,
                        "outline": outlined,
                    }

                logger.warning(
                    "Background generation attempt %s/%s failed validation (occupied_windows=%s, "
                    "selected_key=%s, selected_windows=%s, boundary_color=%s, problems=%s); retrying",
                    attempt,
                    self.BACKGROUND_MAX_RETRIES,
                    has_occupied_windows,
                    selected_key_color,
                    selected_window_count,
                    outlined["boundary_color"],
                    problems,
                )

            logger.warning(
                "Unable to generate a background with valid windows after %s attempts",
                self.BACKGROUND_MAX_RETRIES,
            )
            return {
                "image_url": last_image_url,
                "window_key_color": last_key_color,
                "color_decision": last_decision,
                "valid": False,
                **({"outline": last_outline} if last_outline is not None else {}),
            }
        except Exception as exc:
            logger.warning("Strict background generation failed; returning no background: %s", exc)
            return {
                "image_url": "",
                "window_key_color": self.WINDOW_KEY_COLORS[0],
                "color_decision": {
                    "supported_key_colors": list(self.WINDOW_KEY_COLORS),
                    "message": f"Background generation failed: {exc}",
                },
                "valid": False,
            }

    async def extract_bounding_boxes(self, image_url: str) -> list[dict[str, Any]]:
        """Use Gemini vision to detect window bounding boxes in an image."""
        # Fetch image bytes when given a URL
        if image_url.startswith("http"):
            async with httpx.AsyncClient() as client:
                resp = await client.get(image_url)
                resp.raise_for_status()
                image_bytes = resp.content
                mime = resp.headers.get("content-type", "image/png").split(";")[0]
        else:
            # Assume data-URI: data:<mime>;base64,<data>
            header, encoded = image_url.split(",", 1)
            mime = header.split(":")[1].split(";")[0]
            image_bytes = base64.b64decode(encoded)

        image_part = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime)
        prompt = (
            "Identify all EMPTY rectangular windows or openings in this image that a monster "
            "could pop out of. Return only openings that are clearly visible and not occupied by "
            "any person, animal, creature, object, or decoration. "
            "Ignore doors, signs, reflections, railings, and decorative non-openings. "
            "Respond with ONLY a JSON array where each item has keys "
            '"x", "y", "width", "height". Use integer pixel values with origin at top-left, '
            "no decimals, no extra keys, no markdown. Use tight bounds around the opening interior. "
            "If none are found, return []."
        )
        response = await self._client.aio.models.generate_content(
            model=self._text_model,
            contents=[image_part, prompt],
        )
        candidates = self._safe_load_json(response.text or "", [])
        if not isinstance(candidates, list) or not candidates:
            return []

        refine_prompt = (
            "You are refining candidate window boxes for gameplay snapping. "
            "Adjust each candidate to the nearest EMPTY window/opening interior in the image. "
            "Keep boxes axis-aligned and tight. Remove candidates that are not true empty windows. "
            "Return ONLY a JSON array with keys x,y,width,height as integers. "
            f"Candidates: {json.dumps(candidates)}"
        )
        refined_response = await self._client.aio.models.generate_content(
            model=self._text_model,
            contents=[image_part, refine_prompt],
        )
        refined = self._safe_load_json(refined_response.text or "", candidates)
        return refined if isinstance(refined, list) else candidates

    async def generate_sprite(self, character_description: str) -> str:
        """Generate a monster sprite with background removed and return a data-URI."""
        prompt = (
            f"A cartoon monster character: {character_description}. "
            "Plain white background, full-body portrait, facing forward, "
            "vivid colours, game sprite style."
        )
        image_bytes, _ = await self._generate_image_bytes(prompt, aspect_ratio="1:1")
        stripped = await asyncio.to_thread(self._strip_white_background, image_bytes)
        b64 = base64.b64encode(stripped).decode()
        return "data:image/png;base64," + b64
