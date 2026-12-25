"""Synthetic booking tool protected by ADK Human-in-the-Loop (HITL) confirmation."""

from __future__ import annotations

import hashlib
from typing import Any

from google.adk.tools.function_tool import FunctionTool
from google.adk.tools.tool_context import ToolContext

from travel_concierge.config import get_settings
from travel_concierge.data.repository import resolve_destination
from travel_concierge.schemas import BookingReceipt, ToolResult


def requires_high_value_approval(
    destination: str,
    flight_id: str,
    hotel_id: str,
    nights: int,
    travelers: int,
    estimated_total_usd: float,
) -> bool:
    """Return True when estimated trip spend exceeds the configured HITL approval threshold."""
    del destination, flight_id, hotel_id, nights, travelers
    threshold = get_settings().high_value_booking_threshold_usd
    return estimated_total_usd >= threshold


def reserve_synthetic_trip(
    destination: str,
    flight_id: str,
    hotel_id: str,
    nights: int,
    travelers: int,
    estimated_total_usd: float,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Create a synthetic (toy) trip reservation with idempotency protection.

    High-value trips (>= HIGH_VALUE_BOOKING_THRESHOLD_USD) trigger ADK's native
    human-in-the-loop confirmation workflow before this tool executes.

    Args:
        destination: Target destination city.
        flight_id: Confirmed synthetic flight ID.
        hotel_id: Confirmed synthetic hotel ID.
        nights: Number of hotel nights.
        travelers: Number of travelers.
        estimated_total_usd: Verified total cost in USD.

    Returns:
        Structured BookingReceipt envelope (synthetic only, no real transaction).
    """
    resolved = resolve_destination(destination)
    if resolved is None:
        return ToolResult(
            status="error",
            error_code="UNSUPPORTED_DESTINATION",
            message=f"Destination '{destination}' is not in the synthetic catalog.",
            retryable=False,
        ).to_dict()

    _, info = resolved
    if not any(f["flight_id"] == flight_id for f in info["flights"]):
        return ToolResult(
            status="error",
            error_code="UNKNOWN_FLIGHT_ID",
            message=f"Flight ID '{flight_id}' is invalid for {info['city']}.",
            retryable=False,
        ).to_dict()

    if not any(h["hotel_id"] == hotel_id for h in info["hotels"]):
        return ToolResult(
            status="error",
            error_code="UNKNOWN_HOTEL_ID",
            message=f"Hotel ID '{hotel_id}' is invalid for {info['city']}.",
            retryable=False,
        ).to_dict()

    if nights < 1 or travelers < 1 or estimated_total_usd <= 0:
        return ToolResult(
            status="error",
            error_code="INVALID_RESERVATION_PARAMS",
            message="nights, travelers, and estimated_total_usd must be positive.",
            retryable=False,
        ).to_dict()

    # Deterministic idempotency key prevents duplicate toy bookings across retries.
    idempotency_seed = f"{info['city']}|{flight_id}|{hotel_id}|{nights}|{travelers}"
    digest = hashlib.sha256(idempotency_seed.encode("utf-8")).hexdigest()[:10].upper()
    reservation_id = f"SYN-RES-{digest}"

    existing = (
        tool_context.state.get("reservations", {}) if tool_context is not None else {}
    )
    if reservation_id in existing:
        cached = dict(existing[reservation_id])
        cached["status"] = "already_confirmed"
        return ToolResult(
            status="ok",
            data=cached,
            message=f"Idempotent hit: synthetic reservation {reservation_id} already exists.",
        ).to_dict()

    receipt = BookingReceipt(
        reservation_id=reservation_id,
        destination=info["city"],
        flight_id=flight_id,
        hotel_id=hotel_id,
        nights=nights,
        travelers=travelers,
        estimated_total_usd=round(estimated_total_usd, 2),
        requires_human_approval=requires_high_value_approval(
            destination=destination,
            flight_id=flight_id,
            hotel_id=hotel_id,
            nights=nights,
            travelers=travelers,
            estimated_total_usd=estimated_total_usd,
        ),
        status="confirmed",
    )
    receipt_dict = receipt.model_dump()

    if tool_context is not None:
        reservations = dict(tool_context.state.get("reservations", {}))
        reservations[reservation_id] = receipt_dict
        tool_context.state["reservations"] = reservations

    return ToolResult(
        status="ok",
        data=receipt_dict,
        message=(
            f"Synthetic reservation {reservation_id} confirmed for {info['city']} "
            f"(toy transaction only)."
        ),
    ).to_dict()


reserve_synthetic_trip_tool = FunctionTool(
    reserve_synthetic_trip,
    require_confirmation=requires_high_value_approval,
)
