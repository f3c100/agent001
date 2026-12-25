"""Maker-Checker LoopAgent for itinerary drafting and deterministic budget auditing."""

from __future__ import annotations

from google.adk.agents import LlmAgent, LoopAgent
from google.adk.models.base_llm import BaseLlm

from travel_concierge.routing import AgentRole, ModelRouter
from travel_concierge.tools.budget_tools import (
    calculate_trip_budget,
    validate_and_finalize_budget,
)


def build_itinerary_planner_agent(model: str | BaseLlm) -> LlmAgent:
    """Create the maker agent that drafts or revises a day-by-day travel itinerary."""
    return LlmAgent(
        name=AgentRole.ITINERARY_PLANNER.value,
        model=model,
        description="Synthesizes and revises structured day-by-day travel itineraries.",
        instruction=(
            "You are the Itinerary Architect.\n"
            "Use the research stored in session state:\n"
            "- Flight Research:\n{flight_research?}\n\n"
            "- Lodging & Activity Research:\n{stay_and_activity_research?}\n\n"
            "- Previous Budget Audit Feedback (empty on iteration 1):\n{budget_audit_report?}\n\n"
            "Instructions:\n"
            "1. Select ONE exact `flight_id`, ONE exact `hotel_id`, a `dining_tier` "
            "(budget/midrange/luxury), and 2-4 exact `activity_ids` matching user interests.\n"
            "2. If Previous Budget Audit Feedback says the draft exceeded budget, apply the "
            "concrete savings suggestions (switch to a cheaper hotel/flight/dining_tier or drop "
            "costly activities) so the revised selection fits within budget.\n"
            "3. Present a clear day-by-day plan and explicitly list the chosen IDs: "
            "destination, nights, travelers, flight_id, hotel_id, activity_ids, dining_tier, "
            "and budget_limit_usd."
        ),
        output_key="itinerary_draft",
    )


def build_budget_auditor_agent(model: str | BaseLlm) -> LlmAgent:
    """Create the checker agent that enforces deterministic math and exits the loop when valid."""
    return LlmAgent(
        name=AgentRole.BUDGET_AUDITOR.value,
        model=model,
        description=(
            "Audits itinerary cost via deterministic budget calculation and either approves "
            "or requests targeted revisions."
        ),
        instruction=(
            "You are the Budget & Policy Auditor.\n"
            "Review the latest itinerary draft:\n{itinerary_draft?}\n\n"
            "Mandatory steps:\n"
            "1. ALWAYS call `calculate_trip_budget` with the exact destination, nights, "
            "travelers, flight_id, hotel_id, activity_ids, dining_tier, and budget_limit_usd.\n"
            "2. Inspect the returned `within_budget` flag and itemized breakdown.\n"
            "3. If `within_budget` is True, call `validate_and_finalize_budget(approved=True)` "
            "to lock the plan and exit the refinement loop.\n"
            "4. If `within_budget` is False, call `validate_and_finalize_budget(approved=False)` "
            "and clearly state the exact overage and savings_suggestions for the next round.\n"
            "5. Output a concise budget ledger table with exact USD totals."
        ),
        tools=[calculate_trip_budget, validate_and_finalize_budget],
        output_key="budget_audit_report",
    )


def build_budget_refinement_loop(
    model: str | BaseLlm | None = None,
    router: ModelRouter | None = None,
    max_iterations: int = 3,
) -> LoopAgent:
    """Compose planner + auditor inside a bounded LoopAgent (maker-checker pattern)."""
    planner_model = router.resolve(AgentRole.ITINERARY_PLANNER) if router else model
    auditor_model = router.resolve(AgentRole.BUDGET_AUDITOR) if router else model
    if planner_model is None or auditor_model is None:
        raise ValueError("Provide either a ModelRouter or an explicit model.")

    return LoopAgent(
        name="budget_refinement_loop",
        description=(
            "Iteratively drafts an itinerary and verifies exact budget compliance until "
            "approved or max_iterations is reached using reasoning-tier models."
        ),
        sub_agents=[
            build_itinerary_planner_agent(model=planner_model),
            build_budget_auditor_agent(model=auditor_model),
        ],
        max_iterations=max_iterations,
    )
