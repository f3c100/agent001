"""Read-only repository backed by the synthetic travel catalog JSON."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from travel_concierge.config import DEFAULT_CATALOG_PATH


@lru_cache(maxsize=4)
def load_catalog(path: str | Path = DEFAULT_CATALOG_PATH) -> dict[str, Any]:
    """Load and cache the synthetic catalog JSON file."""
    catalog_path = Path(path)
    with catalog_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def resolve_destination(
    destination: str,
    catalog: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """Resolve a user-supplied city or country string to a canonical catalog key."""
    data = catalog or load_catalog()
    destinations: dict[str, dict[str, Any]] = data.get("destinations", {})
    normalized = destination.strip().lower()
    if not normalized:
        return None

    if normalized in destinations:
        return normalized, destinations[normalized]

    for key, info in destinations.items():
        city = str(info.get("city", "")).lower()
        country = str(info.get("country", "")).lower()
        if normalized == city or normalized in city or normalized == country:
            return key, info

    return None


def list_destination_keys(catalog: dict[str, Any] | None = None) -> list[str]:
    """Return canonical destination keys present in the synthetic catalog."""
    data = catalog or load_catalog()
    return sorted(data.get("destinations", {}).keys())
