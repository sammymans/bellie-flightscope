"""Shared colors and cached fonts for the touchscreen."""
from functools import lru_cache
from pathlib import Path

import pygame

# Flight display
GROUND = (11, 18, 25)
RULE_STRONG = (53, 74, 90)
RISK = (226, 112, 95)

# Setup, keyboard and charging
PAPER, INK, INK_SOFT = (252, 252, 250), (28, 38, 48), (98, 112, 126)
CHIP, OUTLINE, SHADOW = (232, 236, 240), (150, 162, 174), (170, 180, 190)
ORANGE, GREEN, RED = (255, 149, 0), (52, 168, 83), (226, 84, 70)

_DIR = Path(__file__).resolve().parent.parent / "fonts"
_NUNITO = {"regular": "Regular", "bold": "Bold", "extrabold": "ExtraBold", "black": "Black"}


@lru_cache(maxsize=128)
def font(size: int, bold=False, weight: str | None = None) -> pygame.font.Font:
    style = _NUNITO[weight or ("bold" if bold else "regular")]
    path = _DIR / f"Nunito-{style}.ttf"
    return pygame.font.Font(str(path) if path.is_file() else None, size)
