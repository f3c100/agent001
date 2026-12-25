"""Catalog discovery tools for synthetic destinations, flights, hotels, and activities."""

from __future__ import annotations

from typing import Any

from google.adk.tools.tool_context import ToolContext

from travel_concierge.data.repository import (
    list_destination_keys,
    load_catalog,
    resolve_destination,
)
from travel_concierge.schemas import ToolResult


def list_supported_destinations() -> dict[str, Any]:
    """List all supported synthetic destinations, seasons, and daily cost benchmarks.

    Returns:
        Structured dictionary containing available destinations and metadata.
    """
    catalog = load_catalog()
    destinations = []
    for key, info in sorted(catalog.get("destinations", {}).items()):
        destinations.append(
            {
                "key": key,
                "city": info["city"],
                "country": info["country"],
                "region": info["region"],
                "local_currency": info["local_currency"],
                "best_seasons": info["best_seasons"],
                "avg_daily_food_usd": info["avg_daily_food_usd"],
            }
        )
    return ToolResult(
        status="ok",
        data={
            "destinations": destinations,
            "supported_currencies": sorted(catalog.get("exchange_rates_to_usd", {}).keys()),
        },
        message=f"Found {len(destinations)} synthetic travel destinations.",
    ).to_dict()


def search_flights(
    destination: str,
    origin: str = "",
    max_price_usd: float | None = None,
    nonstop_only: bool = False,
    refundable_only: bool = False,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search synthetic roundtrip flights to a supported destination.

    Args:
        destination: Target city name (e.g., "Kyoto", "Lisbon", "Singapore", "Banff").
        origin: Optional 3-letter origin airport code (e.g., "SFO", "LAX", "JFK").
        max_price_usd: Optional maximum roundtrip fare per traveler in USD.
        nonstop_only: If True, only return direct flights with zero stops.
        refundable_only: If True, only return refundable fares.

    Returns:
        Structured envelope with matching flights sorted by roundtrip price.
    """
    if max_price_usd is not None and max_price_usd <= 0:
        return ToolResult(
            status="error",
            error_code="INVALID_PRICE_FILTER",
            message="max_price_usd must be a positive number.",
            retryable=False,
        ).to_dict()

    resolved = resolve_destination(destination)
    if resolved is None:
        return ToolResult(
            status="error",
            error_code="UNSUPPORTED_DESTINATION",
            message=(
                f"Destination '{destination}' is not in the synthetic catalog. "
                f"Supported destinations: {', '.join(list_destination_keys())}."
            ),
            data={"supported_destinations": list_destination_keys()},
            retryable=False,
        ).to_dict()

    dest_key, info = resolved
    origin_norm = origin.strip().upper()
    flights = list(info.get("flights", []))

    if origin_norm:
        flights = [f for f in flights if f["origin"].upper() == origin_norm]
    if max_price_usd is not None:
        flights = [f for f in flights if f["roundtrip_usd"] <= max_price_usd]
    if nonstop_only:
        flights = [f for f in flights if f["stops"] == 0]
    if refundable_only:
        flights = [f for f in flights if f["refundable"]]

    flights.sort(key=lambda item: (item["roundtrip_usd"], item["duration_hours"]))

    if tool_context is not None:
        tool_context.state["candidate_flights"] = flights
        tool_context.state["active_destination"] = dest_key

    if not flights:
        return ToolResult(
            status="ok",
            data={
                "destination": info["city"],
                "flights": [],
                "hint": "Relax max_price_usd, nonstop_only, refundable_only, or origin filter.",
            },
            message=f"No synthetic flights matched the filters for {info['city']}.",
        ).to_dict()

    return ToolResult(
        status="ok",
        data={
            "destination": info["city"],
            "flights": flights,
            "cheapest_flight_id": flights[0]["flight_id"],
        },
        message=f"Found {len(flights)} synthetic flight option(s) to {info['city']}.",
    ).to_dict()


def search_hotels(
    destination: str,
    max_nightly_usd: float | None = None,
    tier: str = "",
    kid_friendly_only: bool = False,
    required_amenity: str = "",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search synthetic hotels in a supported destination.

    Args:
        destination: Target city name (e.g., "Kyoto", "Lisbon", "Singapore", "Banff").
        max_nightly_usd: Optional nightly room rate ceiling in USD.
        tier: Optional price tier filter ("budget", "midrange", or "luxury").
        kid_friendly_only: If True, filter to family/kid-friendly properties.
        required_amenity: Optional amenity tag (e.g., "breakfast", "wifi", "pool").

    Returns:
        Structured envelope with matching hotels sorted by nightly price.
    """
    valid_tiers = {"", "budget", "midrange", "luxury"}
    tier_norm = tier.strip().lower()
    if tier_norm not in valid_tiers:
        return ToolResult(
            status="error",
            error_code="INVALID_HOTEL_TIER",
            message=f"Invalid tier '{tier}'. Choose one of: budget, midrange, luxury.",
            retryable=False,
        ).to_dict()

    if max_nightly_usd is not None and max_nightly_usd <= 0:
        return ToolResult(
            status="error",
            error_code="INVALID_PRICE_FILTER",
            message="max_nightly_usd must be a positive number.",
            retryable=False,
        ).to_dict()

    resolved = resolve_destination(destination)
    if resolved is None:
        return ToolResult(
            status="error",
            error_code="UNSUPPORTED_DESTINATION",
            message=(
                f"Destination '{destination}' is not in the synthetic catalog. "
                f"Supported destinations: {', '.join(list_destination_keys())}."
            ),
            data={"supported_destinations": list_destination_keys()},
            retryable=False,
        ).to_dict()

    dest_key, info = resolved
    hotels = list(info.get("hotels", []))
    amenity_norm = required_amenity.strip().lower()

    if max_nightly_usd is not None:
        hotels = [h for h in hotels if h["nightly_usd"] <= max_nightly_usd]
    if tier_norm:
        hotels = [h for h in hotels if h["tier"] == tier_norm]
    if kid_friendly_only:
        hotels = [h for h in hotels if h.get("kid_friendly", False)]
    if amenity_norm:
        hotels = [
            h for h in hotels if amenity_norm in [a.lower() for a in h.get("amenities", [])]
        ]

    hotels.sort(key=lambda item: (item["nightly_usd"], -item["rating"]))

    if tool_context is not None:
        tool_context.state["candidate_hotels"] = hotels
        tool_context.state["active_destination"] = dest_key

    return ToolResult(
        status="ok",
        data={
            "destination": info["city"],
            "hotels": hotels,
            "advisories": info.get("travel_advisories", []),
        },
        message=f"Found {len(hotels)} synthetic hotel option(s) in {info['city']}.",
    ).to_dict()


def search_activities(
    destination: str,
    interest_tags: list[str] | None = None,
    max_cost_usd: float | None = None,
    kid_friendly_only: bool = False,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search synthetic local activities and tours in a destination.

    Args:
        destination: Target city name.
        interest_tags: Optional list of interest tags (e.g., ["food", "culture", "nature"]).
        max_cost_usd: Optional maximum per-person ticket cost in USD.
        kid_friendly_only: If True, only include kid-friendly activities.

    Returns:
        Structured envelope with matching activities sorted by relevance and cost.
    """
    if max_cost_usd is not None and max_cost_usd < 0:
        return ToolResult(
            status="error",
            error_code="INVALID_PRICE_FILTER",
            message="max_cost_usd cannot be negative.",
            retryable=False,
        ).to_dict()

    resolved = resolve_destination(destination)
    if resolved is None:
        return ToolResult(
            status="error",
            error_code="UNSUPPORTED_DESTINATION",
            message=(
                f"Destination '{destination}' is not in the synthetic catalog. "
                f"Supported destinations: {', '.join(list_destination_keys())}."
            ),
            data={"supported_destinations": list_destination_keys()},
            retryable=False,
        ).to_dict()

    dest_key, info = resolved
    activities = list(info.get("activities", []))
    norm_tags = {t.strip().lower() for t in (interest_tags or []) if t.strip()}

    if max_cost_usd is not None:
        activities = [a for a in activities if a["cost_usd"] <= max_cost_usd]
    if kid_friendly_only:
        activities = [a for a in activities if a.get("kid_friendly", False)]

    if norm_tags:
        scored: list[tuple[int, dict[str, Any]]] = []
        for activity in activities:
            act_tags = {t.lower() for t in activity.get("tags", [])} | {
                str(activity.get("category", "")).lower()
            }
            overlap = len(act_tags & norm_tags)
            if overlap > 0:
                scored.append((overlap, activity))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["cost_usd"]))
        activities = [item for _, item in scored]
    else:
        activities.sort(key=lambda item: item["cost_usd"])

    if tool_context is not None:
        tool_context.state["candidate_activities"] = activities
        tool_context.state["active_destination"] = dest_key

    return ToolResult(
        status="ok",
        data={
            "destination": info["city"],
            "activities": activities,
            "avg_daily_food_usd": info["avg_daily_food_usd"],
            "avg_daily_local_transit_usd": info["avg_daily_local_transit_usd"],
        },
        message=f"Found {len(activities)} synthetic activity option(s) in {info['city']}.",
    ).to_dict()


def convert_currency(
    amount: float,
    from_currency: str,
    to_currency: str = "USD",
) -> dict[str, Any]:
    """Convert an amount between supported currencies using deterministic toy FX rates.

    Args:
        amount: Non-negative monetary amount to convert.
        from_currency: 3-letter ISO currency code (USD, EUR, JPY, GBP, SGD).
        to_currency: Target 3-letter ISO currency code (default USD).

    Returns:
        Structured envelope containing converted amount and effective exchange rate.
    """
    if amount < 0:
        return ToolResult(
            status="error",
            error_code="INVALID_AMOUNT",
            message="Amount must be non-negative.",
            retryable=False,
        ).to_dict()

    rates: dict[str, float] = load_catalog().get("exchange_rates_to_usd", {})
    src = from_currency.strip().upper()
    dst = to_currency.strip().upper()

    if src not in rates or dst not in rates:
        return ToolResult(
            status="error",
            error_code="UNSUPPORTED_CURRENCY",
            message=(
                f"Unsupported currency pair {src}->{dst}. "
                f"Supported currencies: {', '.join(sorted(rates.keys()))}."
            ),
            data={"supported_currencies": sorted(rates.keys())},
            retryable=False,
        ).to_dict()

    usd_value = amount * rates[src]
    converted = round(usd_value / rates[dst], 2)
    effective_rate = round(rates[src] / rates[dst], 6)

    return ToolResult(
        status="ok",
        data={
            "original_amount": amount,
            "from_currency": src,
            "to_currency": dst,
            "converted_amount": converted,
            "effective_rate": effective_rate,
        },
        message=f"Converted {amount} {src} to {converted} {dst}.",
    ).to_dict()
