"""Pydantic domain schemas and structured tool contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    """Consistent structured envelope returned by all deterministic tools."""

    status: Literal["ok", "error", "pending_confirmation"]
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    message: str = ""
    retryable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


class FlightOption(BaseModel):
    """Synthetic flight itinerary option."""

    flight_id: str
    airline: str
    origin: str
    destination: str
    roundtrip_usd: float = Field(gt=0)
    stops: int = Field(ge=0)
    duration_hours: float = Field(gt=0)
    cabin: str = "economy"
    refundable: bool = False


class HotelOption(BaseModel):
    """Synthetic lodging option."""

    hotel_id: str
    name: str
    tier: Literal["budget", "midrange", "luxury"]
    nightly_usd: float = Field(gt=0)
    rating: float = Field(ge=0.0, le=5.0)
    neighborhood: str
    amenities: list[str] = Field(default_factory=list)
    kid_friendly: bool = True


class ActivityOption(BaseModel):
    """Synthetic local experience or sightseeing option."""

    activity_id: str
    name: str
    category: str
    cost_usd: float = Field(ge=0)
    duration_hours: float = Field(gt=0)
    tags: list[str] = Field(default_factory=list)
    kid_friendly: bool = True


class BudgetBreakdown(BaseModel):
    """Deterministic trip cost ledger produced by calculate_trip_budget."""

    destination: str
    nights: int = Field(ge=1)
    travelers: int = Field(ge=1)
    dining_tier: Literal["budget", "midrange", "luxury"]
    flight_id: str
    hotel_id: str
    activity_ids: list[str] = Field(default_factory=list)
    flights_total_usd: float = Field(ge=0)
    lodging_total_usd: float = Field(ge=0)
    food_total_usd: float = Field(ge=0)
    local_transit_total_usd: float = Field(ge=0)
    activities_total_usd: float = Field(ge=0)
    contingency_buffer_usd: float = Field(ge=0)
    grand_total_usd: float = Field(ge=0)
    budget_limit_usd: float | None = Field(default=None, gt=0)
    within_budget: bool = True
    remaining_budget_usd: float | None = None
    over_budget_usd: float = 0.0
    savings_suggestions: list[str] = Field(default_factory=list)


class BookingReceipt(BaseModel):
    """Synthetic confirmation receipt for a reserved toy trip."""

    reservation_id: str
    destination: str
    flight_id: str
    hotel_id: str
    nights: int = Field(ge=1)
    travelers: int = Field(ge=1)
    estimated_total_usd: float = Field(ge=0)
    requires_human_approval: bool
    status: Literal["confirmed", "already_confirmed"] = "confirmed"


class ChatRequest(BaseModel):
    """HTTP API request payload for /v1/chat."""

    user_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)


class ChatResponse(BaseModel):
    """HTTP API response payload for /v1/chat."""

    session_id: str
    user_id: str
    reply: str
    events_count: int
    trace_id: str | None = None
