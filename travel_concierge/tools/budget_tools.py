"""Deterministic financial calculation and refinement-loop termination tools."""

from __future__ import annotations

from typing import Any

from google.adk.tools.tool_context import ToolContext

from travel_concierge.data.repository import list_destination_keys, resolve_destination
from travel_concierge.schemas import BudgetBreakdown, ToolResult

CONTINGENCY_RATE = 0.10


def calculate_trip_budget(
    destination: str,
    nights: int,
    travelers: int,
    flight_id: str,
    hotel_id: str,
    activity_ids: list[str] | None = None,
    dining_tier: str = "midrange",
    budget_limit_usd: float | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Calculate an exact, itemized trip budget including a 10% contingency reserve.

    Args:
        destination: Target destination city.
        nights: Number of hotel nights (>= 1).
        travelers: Number of travelers (>= 1).
        flight_id: Selected synthetic flight ID from search_flights.
        hotel_id: Selected synthetic hotel ID from search_hotels.
        activity_ids: Optional list of selected synthetic activity IDs.
        dining_tier: Daily dining level ("budget", "midrange", or "luxury").
        budget_limit_usd: Optional hard budget ceiling in USD.

    Returns:
        Structured envelope containing itemized BudgetBreakdown and savings hints if over budget.
    """
    if nights < 1 or nights > 30:
        return ToolResult(
            status="error",
            error_code="INVALID_NIGHTS",
            message="nights must be between 1 and 30.",
            retryable=False,
        ).to_dict()

    if travelers < 1 or travelers > 12:
        return ToolResult(
            status="error",
            error_code="INVALID_TRAVELERS",
            message="travelers must be between 1 and 12.",
            retryable=False,
        ).to_dict()

    tier = dining_tier.strip().lower()
    if tier not in {"budget", "midrange", "luxury"}:
        return ToolResult(
            status="error",
            error_code="INVALID_DINING_TIER",
            message="dining_tier must be one of: budget, midrange, luxury.",
            retryable=False,
        ).to_dict()

    if budget_limit_usd is not None and budget_limit_usd <= 0:
        return ToolResult(
            status="error",
            error_code="INVALID_BUDGET_LIMIT",
            message="budget_limit_usd must be a positive number.",
            retryable=False,
        ).to_dict()

    resolved = resolve_destination(destination)
    if resolved is None:
        return ToolResult(
            status="error",
            error_code="UNSUPPORTED_DESTINATION",
            message=(
                f"Destination '{destination}' not found. "
                f"Supported destinations: {', '.join(list_destination_keys())}."
            ),
            retryable=False,
        ).to_dict()

    _, info = resolved
    flight = next((f for f in info["flights"] if f["flight_id"] == flight_id), None)
    if flight is None:
        return ToolResult(
            status="error",
            error_code="UNKNOWN_FLIGHT_ID",
            message=f"Flight ID '{flight_id}' does not exist for {info['city']}.",
            data={"available_flight_ids": [f["flight_id"] for f in info["flights"]]},
            retryable=True,
        ).to_dict()

    hotel = next((h for h in info["hotels"] if h["hotel_id"] == hotel_id), None)
    if hotel is None:
        return ToolResult(
            status="error",
            error_code="UNKNOWN_HOTEL_ID",
            message=f"Hotel ID '{hotel_id}' does not exist for {info['city']}.",
            data={"available_hotel_ids": [h["hotel_id"] for h in info["hotels"]]},
            retryable=True,
        ).to_dict()

    activity_map = {a["activity_id"]: a for a in info["activities"]}
    selected_ids = activity_ids or []
    unknown_activities = [aid for aid in selected_ids if aid not in activity_map]
    if unknown_activities:
        return ToolResult(
            status="error",
            error_code="UNKNOWN_ACTIVITY_ID",
            message=f"Unknown activity ID(s): {', '.join(unknown_activities)}.",
            data={"available_activity_ids": sorted(activity_map.keys())},
            retryable=True,
        ).to_dict()

    days = nights + 1
    flights_total = round(flight["roundtrip_usd"] * travelers, 2)
    # Assume 1 hotel room accommodates up to 2 travelers.
    rooms_needed = (travelers + 1) // 2
    lodging_total = round(hotel["nightly_usd"] * nights * rooms_needed, 2)
    food_total = round(info["avg_daily_food_usd"][tier] * days * travelers, 2)
    transit_total = round(info["avg_daily_local_transit_usd"] * days * travelers, 2)
    activities_total = round(
        sum(activity_map[aid]["cost_usd"] for aid in selected_ids) * travelers,
        2,
    )
    subtotal = flights_total + lodging_total + food_total + transit_total + activities_total
    contingency = round(subtotal * CONTINGENCY_RATE, 2)
    grand_total = round(subtotal + contingency, 2)

    within_budget = True
    remaining_budget: float | None = None
    over_budget = 0.0
    suggestions: list[str] = []

    if budget_limit_usd is not None:
        diff = round(budget_limit_usd - grand_total, 2)
        if diff >= 0:
            within_budget = True
            remaining_budget = diff
        else:
            within_budget = False
            over_budget = round(abs(diff), 2)
            remaining_budget = 0.0
            cheaper_hotels = [
                h for h in info["hotels"] if h["nightly_usd"] < hotel["nightly_usd"]
            ]
            if cheaper_hotels:
                best_alt = min(cheaper_hotels, key=lambda item: item["nightly_usd"])
                est_save = round(
                    (hotel["nightly_usd"] - best_alt["nightly_usd"]) * nights * rooms_needed,
                    2,
                )
                suggestions.append(
                    f"Switch hotel to {best_alt['hotel_id']} ({best_alt['name']}) "
                    f"to save ~${est_save} on lodging."
                )
            cheaper_flights = [
                f
                for f in info["flights"]
                if f["origin"] == flight["origin"]
                and f["roundtrip_usd"] < flight["roundtrip_usd"]
            ]
            if cheaper_flights:
                best_fl = min(cheaper_flights, key=lambda item: item["roundtrip_usd"])
                est_save = round(
                    (flight["roundtrip_usd"] - best_fl["roundtrip_usd"]) * travelers, 2
                )
                suggestions.append(
                    f"Switch flight to {best_fl['flight_id']} ({best_fl['airline']}) "
                    f"to save ~${est_save} on airfare."
                )
            if tier != "budget":
                suggestions.append(
                    "Lower dining_tier to 'budget' or replace paid activities with free stops."
                )

    breakdown = BudgetBreakdown(
        destination=info["city"],
        nights=nights,
        travelers=travelers,
        dining_tier=tier,  # type: ignore[arg-type]
        flight_id=flight_id,
        hotel_id=hotel_id,
        activity_ids=selected_ids,
        flights_total_usd=flights_total,
        lodging_total_usd=lodging_total,
        food_total_usd=food_total,
        local_transit_total_usd=transit_total,
        activities_total_usd=activities_total,
        contingency_buffer_usd=contingency,
        grand_total_usd=grand_total,
        budget_limit_usd=budget_limit_usd,
        within_budget=within_budget,
        remaining_budget_usd=remaining_budget,
        over_budget_usd=over_budget,
        savings_suggestions=suggestions,
    )

    breakdown_dict = breakdown.model_dump()
    if tool_context is not None:
        tool_context.state["latest_budget"] = breakdown_dict

    return ToolResult(
        status="ok",
        data=breakdown_dict,
        message=(
            f"Grand total is ${grand_total:.2f} USD "
            f"({'within budget' if within_budget else f'over budget by ${over_budget:.2f}'})."
        ),
    ).to_dict()


def validate_and_finalize_budget(
    approved: bool,
    audit_summary: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Deterministically enforce budget approval rules and exit the refinement loop when valid.

    Args:
        approved: Whether the auditor recommends approving the current itinerary.
        audit_summary: Concise explanation of the audit verdict and any required revisions.

    Returns:
        Structured verdict. Sets tool_context.actions.escalate = True ONLY when the latest
        calculated budget exists and satisfies within_budget == True.
    """
    latest_budget = (
        tool_context.state.get("latest_budget") if tool_context is not None else None
    )

    if approved and latest_budget is None:
        return ToolResult(
            status="error",
            error_code="MISSING_BUDGET_CALCULATION",
            message=(
                "Cannot approve itinerary before running calculate_trip_budget. "
                "Calculate the exact budget first."
            ),
            retryable=True,
        ).to_dict()

    if approved and latest_budget is not None and not latest_budget.get("within_budget", False):
        over_by = latest_budget.get("over_budget_usd", 0.0)
        return ToolResult(
            status="error",
            error_code="BUDGET_EXCEEDED_BLOCK",
            message=(
                f"Deterministic guardrail rejected approval: itinerary exceeds budget by "
                f"${over_by:.2f} USD. Revise selections and recalculate."
            ),
            data={"savings_suggestions": latest_budget.get("savings_suggestions", [])},
            retryable=True,
        ).to_dict()

    escalated = False
    if approved and tool_context is not None:
        tool_context.state["budget_approved"] = True
        tool_context.state["budget_audit_summary"] = audit_summary
        tool_context.actions.escalate = True
        escalated = True
    elif tool_context is not None:
        tool_context.state["budget_approved"] = False
        tool_context.state["budget_audit_summary"] = audit_summary

    return ToolResult(
        status="ok",
        data={
            "approved": approved,
            "loop_exited": escalated,
            "audit_summary": audit_summary,
        },
        message=(
            "Budget approved and refinement loop finalized."
            if escalated
            else "Revision requested; returning feedback to itinerary planner."
        ),
    ).to_dict()
