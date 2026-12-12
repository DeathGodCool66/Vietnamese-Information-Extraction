"""Shared helpers for PDF document processing."""

from collections.abc import Iterable


def _normalize_bbox(bbox: Iterable[float], width: float, height: float) -> list[float]:
    """Scale xmin, ymin, xmax, ymax by the page dimensions and clip to [0, 1]."""
    return [
        max(0.0, min(1.0, float(coordinate) / dimension))
        for coordinate, dimension in zip(bbox, (width, height, width, height), strict=True)
    ]
