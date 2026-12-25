"""Unit tests for deterministic catalog, budget, booking, memory, and MCP tools."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from travel_concierge.mcp_server.travel_mcp_server import (
    generate_packing_checklist,
    get_destination_advisory,
)
from travel_concierge.tools.booking_tools import (
    requires_high_value_approval,
    reserve_synthetic_trip,
)
from travel_concierge.tools.budget_tools import (
    calculate_trip_budget,
    validate_and_finalize_budget,
)
from travel_concierge.tools.catalog_tools import (
    convert_currency,
    list_supported_destinations,
    search_activities,
    search_flights,
    search_hotels,
)
from travel_concierge.tools.memory_tools import (
    get_traveler_preferences,
    save_traveler_preference,
)


@dataclass
class _StubActions:
    escalate: bool = False


@dataclass
class _StubToolContext:
    state: dict[str, Any] = field(default_factory=dict)
    actions: _StubActions = field(default_factory=_StubActions)


def test_list_supported_destinations() -> None:
    res = list_supported_destinations()
    assert res["status"] == "ok"
    keys = [d["key"] for d in res["data"]["destinations"]]
    assert keys == ["banff", "kyoto", "lisbon", "singapore"]


def test_search_flights_filters_and_state() -> None:
    ctx = _StubToolContext()
    res = search_flights(
        destination="Kyoto",
        origin="SFO",
        nonstop_only=True,
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert res["status"] == "ok"
    flights = res["data"]["flights"]
    assert len(flights) == 1
    assert flights[0]["flight_id"] == "SYN-KY-102"
    assert ctx.state["active_destination"] == "kyoto"
    assert len(ctx.state["candidate_flights"]) == 1


def test_search_flights_unsupported_destination_returns_structured_error() -> None:
    res = search_flights(destination="Atlantis")
    assert res["status"] == "error"
    assert res["error_code"] == "UNSUPPORTED_DESTINATION"
    assert "kyoto" in res["data"]["supported_destinations"]


def test_search_hotels_and_invalid_tier() -> None:
    res = search_hotels(destination="Lisbon", tier="midrange", kid_friendly_only=True)
    assert res["status"] == "ok"
    assert len(res["data"]["hotels"]) == 1
    assert res["data"]["hotels"][0]["hotel_id"] == "HTL-LI-02"

    err = search_hotels(destination="Lisbon", tier="ultra-mega")
    assert err["status"] == "error"
    assert err["error_code"] == "INVALID_HOTEL_TIER"


def test_search_activities_by_interest_tags() -> None:
    res = search_activities(destination="Kyoto", interest_tags=["food", "vegetarian_friendly"])
    assert res["status"] == "ok"
    ids = [a["activity_id"] for a in res["data"]["activities"]]
    assert ids[0] == "ACT-KY-02"


def test_convert_currency_and_error_handling() -> None:
    ok = convert_currency(amount=500, from_currency="EUR", to_currency="USD")
    assert ok["status"] == "ok"
    assert ok["data"]["converted_amount"] == 540.0

    bad = convert_currency(amount=100, from_currency="ZZZ", to_currency="USD")
    assert bad["status"] == "error"
    assert bad["error_code"] == "UNSUPPORTED_CURRENCY"

    neg = convert_currency(amount=-10, from_currency="USD", to_currency="EUR")
    assert neg["status"] == "error"
    assert neg["error_code"] == "INVALID_AMOUNT"


def test_calculate_trip_budget_over_and_within_budget_guardrail() -> None:
    ctx = _StubToolContext()

    # Luxury Kyoto selection exceeds $3,200 ceiling
    over = calculate_trip_budget(
        destination="Kyoto",
        nights=4,
        travelers=2,
        flight_id="SYN-KY-102",
        hotel_id="HTL-KY-03",
        activity_ids=["ACT-KY-01", "ACT-KY-02"],
        dining_tier="midrange",
        budget_limit_usd=3200.0,
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert over["status"] == "ok"
    assert over["data"]["within_budget"] is False
    assert over["data"]["over_budget_usd"] > 0
    assert len(over["data"]["savings_suggestions"]) >= 1

    # Deterministic guardrail must BLOCK approving an over-budget itinerary!
    blocked = validate_and_finalize_budget(
        approved=True,
        audit_summary="Attempting to approve over-budget trip",
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert blocked["status"] == "error"
    assert blocked["error_code"] == "BUDGET_EXCEEDED_BLOCK"
    assert ctx.actions.escalate is False

    # Switch to budget selections -> fits cleanly under $3,200
    within = calculate_trip_budget(
        destination="Kyoto",
        nights=4,
        travelers=2,
        flight_id="SYN-KY-101",
        hotel_id="HTL-KY-01",
        activity_ids=["ACT-KY-01", "ACT-KY-02", "ACT-KY-05"],
        dining_tier="budget",
        budget_limit_usd=3200.0,
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert within["status"] == "ok"
    assert within["data"]["within_budget"] is True
    assert within["data"]["grand_total_usd"] == 2675.2

    approved = validate_and_finalize_budget(
        approved=True,
        audit_summary="Fits comfortably under $3,200",
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert approved["status"] == "ok"
    assert approved["data"]["loop_exited"] is True
    assert ctx.actions.escalate is True


def test_hitl_threshold_and_idempotent_booking() -> None:
    assert requires_high_value_approval("Kyoto", "SYN-KY-101", "HTL-KY-01", 4, 2, 2675.0) is True
    assert requires_high_value_approval("Banff", "SYN-BF-101", "HTL-BF-01", 2, 1, 900.0) is False

    ctx = _StubToolContext()
    first = reserve_synthetic_trip(
        destination="Kyoto",
        flight_id="SYN-KY-101",
        hotel_id="HTL-KY-01",
        nights=4,
        travelers=2,
        estimated_total_usd=2675.2,
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert first["status"] == "ok"
    assert first["data"]["status"] == "confirmed"
    res_id = first["data"]["reservation_id"]

    # Re-calling with same parameters returns idempotent cached reservation.
    second = reserve_synthetic_trip(
        destination="Kyoto",
        flight_id="SYN-KY-101",
        hotel_id="HTL-KY-01",
        nights=4,
        travelers=2,
        estimated_total_usd=2675.2,
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert second["status"] == "ok"
    assert second["data"]["reservation_id"] == res_id
    assert second["data"]["status"] == "already_confirmed"


def test_traveler_preference_tools() -> None:
    ctx = _StubToolContext()
    saved = save_traveler_preference(
        "home_airport", "SFO", tool_context=ctx  # type: ignore[arg-type]
    )
    assert saved["status"] == "ok"
    assert ctx.state["user:travel_preferences"]["home_airport"] == "SFO"

    loaded = get_traveler_preferences(tool_context=ctx)  # type: ignore[arg-type]
    assert loaded["status"] == "ok"
    assert loaded["data"]["travel_preferences"] == {"home_airport": "SFO"}

    bad = save_traveler_preference(
        "unsupported_key", "foo", tool_context=ctx  # type: ignore[arg-type]
    )
    assert bad["status"] == "error"
    assert bad["error_code"] == "INVALID_PREFERENCE_KEY"


def test_mcp_server_tool_functions() -> None:
    adv = get_destination_advisory("Kyoto")
    assert adv["status"] == "ok"
    assert adv["local_currency"] == "JPY"
    assert len(adv["advisories"]) >= 1

    checklist = generate_packing_checklist(
        destination="Banff",
        nights=3,
        season="winter",
        traveling_with_kids=True,
    )
    assert checklist["status"] == "ok"
    assert len(checklist["checklist"]["weather_gear"]) >= 1
    assert len(checklist["checklist"]["family_items"]) >= 1
