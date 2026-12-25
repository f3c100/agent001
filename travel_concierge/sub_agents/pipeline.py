"""Sequential end-to-end trip planning pipeline combining Parallel + Loop workflows."""

from __future__ import annotations

from typing import Any

from google.adk.agents import SequentialAgent
from google.adk.models.base_llm import BaseLlm

from travel_concierge.sub_agents.planning_agents import build_budget_refinement_loop
from travel_concierge.sub_agents.research_agents import build_parallel_discovery_agent


def build_trip_planning_pipeline(
    model: str | BaseLlm,
    max_refinement_iterations: int = 3,
    extra_research_tools: list[Any] | None = None,
) -> SequentialAgent:
    """Build the 2-stage SequentialAgent: Parallel Discovery -> Bounded Budget Refinement Loop."""
    return SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "End-to-end multi-agent trip planning workflow: runs parallel flight, hotel, "
            "and activity discovery, followed by an iterative itinerary & budget audit loop."
        ),
        sub_agents=[
            build_parallel_discovery_agent(
                model=model,
                extra_research_tools=extra_research_tools,
            ),
            build_budget_refinement_loop(
                model=model,
                max_iterations=max_refinement_iterations,
            ),
        ],
    )
