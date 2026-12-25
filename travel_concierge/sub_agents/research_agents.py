"""Parallel fan-out discovery agents for flights, lodging, and local activities."""

from __future__ import annotations

from typing import Any

from google.adk.agents import LlmAgent, ParallelAgent
from google.adk.models.base_llm import BaseLlm

from travel_concierge.routing import AgentRole, ModelRouter
from travel_concierge.tools.catalog_tools import (
    convert_currency,
    search_activities,
    search_flights,
    search_hotels,
)
from travel_concierge.tools.memory_tools import get_traveler_preferences


def build_flight_research_agent(model: str | BaseLlm) -> LlmAgent:
    """Create the specialist agent that researches synthetic flight options and FX."""
    return LlmAgent(
        name=AgentRole.FLIGHT_RESEARCH.value,
        model=model,
        description="Researches synthetic roundtrip flights and currency exchange rates.",
        instruction=(
            "You are the Flight & FX Specialist in a synthetic travel concierge team.\n"
            "1. Call `get_traveler_preferences` first if origin airport or nonstop preference "
            "is missing from the user's request.\n"
            "2. Call `search_flights` for the requested destination and constraints.\n"
            "3. If the traveler mentions a non-USD budget, call `convert_currency` to USD.\n"
            "4. Summarize the top 2-3 flight options clearly with their exact `flight_id`, "
            "airline, stops, duration, and `roundtrip_usd`.\n"
            "Never invent flight IDs or prices not returned by tools."
        ),
        tools=[get_traveler_preferences, search_flights, convert_currency],
        output_key="flight_research",
    )


def build_stay_activity_research_agent(
    model: str | BaseLlm,
    extra_tools: list[Any] | None = None,
) -> LlmAgent:
    """Create the specialist agent that researches hotels, activities, and advisories."""
    tools: list[Any] = [get_traveler_preferences, search_hotels, search_activities]
    if extra_tools:
        tools.extend(extra_tools)

    return LlmAgent(
        name=AgentRole.STAY_ACTIVITY_RESEARCH.value,
        model=model,
        description="Researches synthetic hotels, local activities, and travel advisories.",
        instruction=(
            "You are the Lodging & Experiences Specialist in a synthetic travel concierge team.\n"
            "1. Call `get_traveler_preferences` to honor dietary, family/kid-friendly, "
            "and travel-style constraints.\n"
            "2. Call `search_hotels` and `search_activities` for the target destination.\n"
            "3. Summarize matching hotels with exact `hotel_id`, tier, `nightly_usd`, and "
            "matching activities with exact `activity_id`, tags, and `cost_usd`.\n"
            "Never invent hotel or activity IDs."
        ),
        tools=tools,
        output_key="stay_and_activity_research",
    )


def build_parallel_discovery_agent(
    model: str | BaseLlm | None = None,
    router: ModelRouter | None = None,
    extra_research_tools: list[Any] | None = None,
) -> ParallelAgent:
    """Compose flight and stay/activity specialists into a concurrent ParallelAgent."""
    flight_model = router.resolve(AgentRole.FLIGHT_RESEARCH) if router else model
    stay_model = router.resolve(AgentRole.STAY_ACTIVITY_RESEARCH) if router else model
    if flight_model is None or stay_model is None:
        raise ValueError("Provide either a ModelRouter or an explicit model.")

    return ParallelAgent(
        name="parallel_discovery_stage",
        description=(
            "Concurrently gathers flight, lodging, activity, and FX options from synthetic "
            "catalog tools using fast-tier models."
        ),
        sub_agents=[
            build_flight_research_agent(model=flight_model),
            build_stay_activity_research_agent(model=stay_model, extra_tools=extra_research_tools),
        ],
    )
