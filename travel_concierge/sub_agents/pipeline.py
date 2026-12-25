"""Sequential end-to-end trip planning pipeline combining Parallel + Loop workflows."""

from __future__ import annotations

from typing import Any

from google.adk.agents import SequentialAgent
from google.adk.models.base_llm import BaseLlm

from travel_concierge.routing import ModelRouter
from travel_concierge.sub_agents.planning_agents import build_budget_refinement_loop
from travel_concierge.sub_agents.research_agents import build_parallel_discovery_agent


def build_trip_planning_pipeline(
    model: str | BaseLlm | None = None,
    router: ModelRouter | None = None,
    max_refinement_iterations: int = 3,
    extra_research_tools: list[Any] | None = None,
) -> SequentialAgent:
    """Build the 2-stage SequentialAgent: Parallel Discovery -> Bounded Budget Refinement Loop."""
    return SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "End-to-end multi-agent trip planning workflow: runs parallel flight, hotel, "
            "and activity discovery (fast tier), followed by an iterative itinerary & budget "
            "audit loop (reasoning tier)."
        ),
        sub_agents=[
            build_parallel_discovery_agent(
                model=model,
                router=router,
                extra_research_tools=extra_research_tools,
            ),
            build_budget_refinement_loop(
                model=model,
                router=router,
                max_iterations=max_refinement_iterations,
            ),
        ],
    )
