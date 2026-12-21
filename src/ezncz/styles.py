"""Shared interpretation of NCZ style codes for preview and exchange."""

from __future__ import annotations

import json
from pathlib import Path

from .model import Layer, LineStyle

RGB = tuple[int, int, int]

# Indices 1-16 match the corresponding entries in the observed LEX.ST2 tables.
# Indices 17-95 hold darker rows of seven of those colors and a gray column.
# Eight higher indices hold a color that layers of two or more publishers
# share. An index without an entry is unknown. See "Header and layers" in
# docs/NCZ_FORMAT.md. The fallback is only used when the drawing does not
# supply an RGB.
_PALETTE: dict[int, RGB] = {
    int(key): (r, g, b)
    for key, (r, g, b) in json.loads(
        Path(__file__).with_name("palette.json").read_text(encoding="utf-8")
    ).items()
}


def palette(index: int | None) -> RGB | None:
    return _PALETTE.get(index) if index else None


def layer_rgb(layer: Layer) -> RGB | None:
    return layer.rgb or palette(layer.color_index)


def drawing_palette(layers: tuple[Layer, ...]) -> dict[int, RGB]:
    """Supplement the fallback with unambiguous index/RGB pairs in LEX.ST2."""
    colors: dict[int, set[RGB]] = {}
    for layer in layers:
        if layer.color_index and layer.rgb is not None:
            colors.setdefault(layer.color_index, set()).add(layer.rgb)
    return _PALETTE | {
        i: next(iter(rgbs)) for i, rgbs in colors.items() if len(rgbs) == 1
    }


def dashes(styles: tuple[LineStyle, ...], index: int) -> tuple[float, ...]:
    return styles[index].dashes if 0 < index < len(styles) else ()
