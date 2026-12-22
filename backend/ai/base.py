"""Abstract base class defining the AI generator interface.

This module provides a model-agnostic interface so that any AI provider
(Gemini, OpenAI, Anthropic, etc.) can be swapped in by implementing this
interface without touching the rest of the application.
"""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any, NotRequired, TypedDict


class GeneratedBackground(TypedDict):
    """Background image plus chroma-key metadata for window detection."""

    image_url: str
    window_key_color: str
    color_decision: NotRequired[dict[str, Any]]
    # True only when the background passed every check (see ``level_rules``). False after the last failed attempt.
    valid: NotRequired[bool]
    # The detector result for the returned attempt, so the caller does not run detection again.
    outline: NotRequired[dict[str, Any]]


BackgroundAttemptCallback = Callable[[dict[str, Any]], Awaitable[None]]


class AIGenerator(ABC):
    """Abstract interface for AI-powered game content generation."""

    @abstractmethod
    async def generate_level_config(self, theme: str) -> dict[str, Any]:
        """Generate a level configuration: title and monsters.

        Window positions are never taken from here; they are detected in the background image.

        Args:
            theme: A text description of the level theme (e.g. "haunted house").

        Returns:
            A dict containing at minimum:
              - ``title`` (str): Display name for the level.
              - ``monster_descriptions`` (list[str]): Text descriptions for
                sprites to generate, one per window.
        """

    @abstractmethod
    async def generate_background(
        self,
        theme: str,
        on_attempt: BackgroundAttemptCallback | None = None,
    ) -> GeneratedBackground:
        """Generate or retrieve a background image for the given theme.

        Args:
            theme: A text description of the level theme.

        Returns:
            A dict containing the background image URL/data URI and the
            per-image chroma-key color used for empty windows/openings.

        Args:
            on_attempt: Optional async callback invoked with per-attempt
                metadata (including the generated attempt image data URI)
                as retries progress.
        """

    @abstractmethod
    async def extract_bounding_boxes(self, image_url: str) -> list[dict[str, Any]]:
        """Use vision AI to extract window / opening bounding boxes from an image.

        Args:
            image_url: Public URL (or data-URI) of the background image.

        Returns:
            A list of dicts, each containing ``x``, ``y``, ``width``, and
            ``height`` keys (all in pixels) measured in the source image's
            coordinate space (top-left origin). For generated backgrounds in
            this project, coordinates should align with a 1280x720 image-space
            board contract unless the API returns explicit board dimensions.
        """

    @abstractmethod
    async def generate_sprite(self, character_description: str) -> str:
        """Generate a monster sprite image for the given description.

        Args:
            character_description: Text description of the character/monster.

        Returns:
            A URL or base-64 data-URI string for the sprite image.
        """
