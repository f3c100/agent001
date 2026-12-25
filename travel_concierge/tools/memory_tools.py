"""Traveler preference persistence tools using ADK user-scoped state."""

from __future__ import annotations

from typing import Any

from google.adk.tools.tool_context import ToolContext

from travel_concierge.observability.pii import redact_pii_text
from travel_concierge.schemas import ToolResult

ALLOWED_PREFERENCE_KEYS = {
    "home_airport",
    "dietary_restriction",
    "travel_style",
    "default_budget_usd",
    "traveling_with_kids",
    "nonstop_preferred",
    "preferred_currency",
    "interests",
}


def save_traveler_preference(
    preference_key: str,
    preference_value: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Persist a traveler preference into cross-session user-scoped state.

    Args:
        preference_key: Canonical preference name (e.g., "home_airport",
            "dietary_restriction", "travel_style", "default_budget_usd",
            "traveling_with_kids", "nonstop_preferred", "preferred_currency", "interests").
        preference_value: Preference value to store (e.g., "SFO", "vegetarian", "midrange").

    Returns:
        Structured envelope with updated preference profile.
    """
    key = preference_key.strip().lower()
    value = redact_pii_text(preference_value.strip())

    if key not in ALLOWED_PREFERENCE_KEYS:
        return ToolResult(
            status="error",
            error_code="INVALID_PREFERENCE_KEY",
            message=(
                f"Unsupported preference_key '{preference_key}'. "
                f"Allowed keys: {', '.join(sorted(ALLOWED_PREFERENCE_KEYS))}."
            ),
            retryable=False,
        ).to_dict()

    if not value:
        return ToolResult(
            status="error",
            error_code="EMPTY_PREFERENCE_VALUE",
            message="preference_value cannot be empty.",
            retryable=False,
        ).to_dict()

    prefs: dict[str, str] = {}
    if tool_context is not None:
        # ADK `user:` prefix shares state across sessions for the same user_id.
        existing = tool_context.state.get("user:travel_preferences", {})
        prefs = dict(existing) if isinstance(existing, dict) else {}
        prefs[key] = value
        tool_context.state["user:travel_preferences"] = prefs
    else:
        prefs[key] = value

    return ToolResult(
        status="ok",
        data={"saved_key": key, "saved_value": value, "travel_preferences": prefs},
        message=f"Saved traveler preference '{key}={value}'.",
    ).to_dict()


def get_traveler_preferences(
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Retrieve all stored cross-session preferences for the active traveler.

    Returns:
        Structured envelope containing saved traveler preferences.
    """
    prefs: dict[str, str] = {}
    if tool_context is not None:
        raw = tool_context.state.get("user:travel_preferences", {})
        if isinstance(raw, dict):
            prefs = dict(raw)

    return ToolResult(
        status="ok",
        data={"travel_preferences": prefs, "count": len(prefs)},
        message=(
            f"Loaded {len(prefs)} saved traveler preference(s)."
            if prefs
            else "No saved traveler preferences found yet."
        ),
    ).to_dict()
