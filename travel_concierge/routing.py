"""Strategic task-complexity model routing (Flash-Lite / Flash / Pro) across agents."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from google.adk.models.base_llm import BaseLlm

from travel_concierge.config import Settings


class ModelTier(StrEnum):
    """Latency/cost vs. reasoning-depth model tiers."""

    FAST = "fast"
    BALANCED = "balanced"
    REASONING = "reasoning"


class AgentRole(StrEnum):
    """Logical roles within the Smart Travel & Budget Concierge hierarchy."""

    COORDINATOR = "travel_concierge_coordinator"
    FLIGHT_RESEARCH = "flight_research_agent"
    STAY_ACTIVITY_RESEARCH = "stay_activity_research_agent"
    ITINERARY_PLANNER = "itinerary_planner_agent"
    BUDGET_AUDITOR = "budget_auditor_agent"


@dataclass(frozen=True)
class RoutePolicy:
    """Documents why a specific agent role maps to a given model tier."""

    role: AgentRole
    tier: ModelTier
    rationale: str


DEFAULT_ROUTE_POLICIES: dict[AgentRole, RoutePolicy] = {
    AgentRole.COORDINATOR: RoutePolicy(
        role=AgentRole.COORDINATOR,
        tier=ModelTier.BALANCED,
        rationale=(
            "Fast conversational triage, preference updates, quick FX/destination queries, "
            "and pipeline delegation benefit from balanced latency and tool accuracy."
        ),
    ),
    AgentRole.FLIGHT_RESEARCH: RoutePolicy(
        role=AgentRole.FLIGHT_RESEARCH,
        tier=ModelTier.FAST,
        rationale=(
            "Parallel structured catalog filtering (flights & FX) is low-complexity and "
            "latency-sensitive; routed to lightweight Flash-Lite tier."
        ),
    ),
    AgentRole.STAY_ACTIVITY_RESEARCH: RoutePolicy(
        role=AgentRole.STAY_ACTIVITY_RESEARCH,
        tier=ModelTier.FAST,
        rationale=(
            "Parallel hotel and activity lookup is structured tool dispatch; routed to "
            "lightweight Flash-Lite tier for minimal cost and concurrency overhead."
        ),
    ),
    AgentRole.ITINERARY_PLANNER: RoutePolicy(
        role=AgentRole.ITINERARY_PLANNER,
        tier=ModelTier.REASONING,
        rationale=(
            "Multi-day itinerary synthesis and budget-constrained trade-off revisions require "
            "strong multi-constraint reasoning; routed to Pro tier."
        ),
    ),
    AgentRole.BUDGET_AUDITOR: RoutePolicy(
        role=AgentRole.BUDGET_AUDITOR,
        tier=ModelTier.REASONING,
        rationale=(
            "Policy compliance auditing, itemized financial verification, and savings-plan "
            "recommendations require high-precision reasoning; routed to Pro tier."
        ),
    ),
}


class ModelRouter:
    """Assigns the right model tier to each agent based on task complexity.

    Supports injecting a deterministic BaseLlm override for offline tests and demos
    while preserving full strategic routing metadata for production Gemini runs.
    """

    def __init__(
        self,
        settings: Settings,
        model_override: str | BaseLlm | None = None,
    ) -> None:
        self._settings = settings
        self._model_override = model_override
        self._tier_models: dict[ModelTier, str] = {
            ModelTier.FAST: settings.fast_model,
            ModelTier.BALANCED: settings.balanced_model,
            ModelTier.REASONING: settings.reasoning_model,
        }

    def model_name_for_tier(self, tier: ModelTier) -> str:
        """Return the configured Gemini model identifier for a tier."""
        return self._tier_models[tier]

    def resolve(self, role: AgentRole) -> str | BaseLlm:
        """Resolve the model instance or identifier assigned to a given agent role."""
        if self._model_override is not None:
            return self._model_override
        policy = DEFAULT_ROUTE_POLICIES[role]
        return self._tier_models[policy.tier]

    def describe_routing_table(self) -> dict[str, dict[str, Any]]:
        """Return a serializable routing manifest for diagnostics, logs, and /readyz."""
        table: dict[str, dict[str, Any]] = {}
        for role, policy in DEFAULT_ROUTE_POLICIES.items():
            resolved = self.resolve(role)
            model_label = resolved if isinstance(resolved, str) else resolved.model
            table[role.value] = {
                "tier": policy.tier.value,
                "configured_model": self._tier_models[policy.tier],
                "active_model": model_label,
                "rationale": policy.rationale,
            }
        return table
