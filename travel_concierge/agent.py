"""Root ADK coordinator agent, App wiring, plugins, and automatic memory consolidation."""

from __future__ import annotations

import logging
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps.app import App, EventsCompactionConfig, ResumabilityConfig
from google.adk.models.base_llm import BaseLlm
from google.adk.plugins.context_filter_plugin import ContextFilterPlugin
from google.adk.plugins.reflect_retry_tool_plugin import ReflectAndRetryToolPlugin
from google.adk.tools.load_memory_tool import load_memory_tool
from google.adk.tools.preload_memory_tool import preload_memory_tool
from google.genai import types

from travel_concierge.config import Settings, get_settings
from travel_concierge.observability.logging_config import configure_logging
from travel_concierge.observability.plugin import ObservabilityPlugin
from travel_concierge.observability.telemetry import configure_telemetry
from travel_concierge.routing import AgentRole, ModelRouter
from travel_concierge.sub_agents.pipeline import build_trip_planning_pipeline
from travel_concierge.tools.booking_tools import reserve_synthetic_trip_tool
from travel_concierge.tools.catalog_tools import (
    convert_currency,
    list_supported_destinations,
)
from travel_concierge.tools.mcp_integration import build_travel_mcp_toolset
from travel_concierge.tools.memory_tools import (
    get_traveler_preferences,
    save_traveler_preference,
)

logger = logging.getLogger("travel_concierge.agent")


async def consolidate_session_memory_callback(
    callback_context: CallbackContext,
) -> types.Content | None:
    """Automatically persist session insights and user preferences to MemoryService."""
    try:
        await callback_context.add_session_to_memory()
    except ValueError:
        # Gracefully skip when running in a Runner without a configured MemoryService.
        logger.debug("MemoryService is not configured; skipping auto-consolidation.")
    except Exception as exc:  # pragma: no cover - defensive safeguard
        logger.warning("Auto memory consolidation skipped due to error: %s", exc)
    return None


def build_root_agent(
    model: str | BaseLlm | None = None,
    settings: Settings | None = None,
    enable_mcp: bool | None = None,
    router: ModelRouter | None = None,
) -> LlmAgent:
    """Construct the root Smart Travel & Budget Concierge Coordinator with model routing."""
    cfg = settings or get_settings()
    active_router = router or ModelRouter(settings=cfg, model_override=model)
    use_mcp = cfg.enable_mcp_tools if enable_mcp is None else enable_mcp

    extra_research_tools: list[Any] = []
    if use_mcp:
        extra_research_tools.append(build_travel_mcp_toolset())

    planning_pipeline = build_trip_planning_pipeline(
        router=active_router,
        max_refinement_iterations=cfg.max_refinement_iterations,
        extra_research_tools=extra_research_tools,
    )

    coordinator_tools: list[Any] = [
        preload_memory_tool,
        load_memory_tool,
        list_supported_destinations,
        convert_currency,
        save_traveler_preference,
        get_traveler_preferences,
        reserve_synthetic_trip_tool,
    ]

    return LlmAgent(
        name=AgentRole.COORDINATOR.value,
        model=active_router.resolve(AgentRole.COORDINATOR),
        description=(
            "Smart Travel & Budget Concierge that plans budget-verified trips, remembers "
            "traveler preferences across sessions, and protects high-value bookings with HITL."
        ),
        instruction=(
            "You are the Smart Travel & Budget Concierge Coordinator (100% synthetic demo).\n\n"
            "Your responsibilities:\n"
            "1. PREFERENCES & MEMORY: When a user shares personal travel preferences "
            "(home airport, dietary restriction, budget style, traveling with kids, interests), "
            "call `save_traveler_preference` immediately so it persists across sessions. "
            "Use `load_memory` or `get_traveler_preferences` whenever prior context may help.\n"
            "2. QUICK QUERIES: Handle destination lookups (`list_supported_destinations`) "
            "and FX questions (`convert_currency`) directly.\n"
            "3. FULL TRIP PLANNING: When the user asks to plan a trip or build a budgeted "
            "itinerary, delegate to `trip_planning_pipeline` (which executes parallel discovery "
            "followed by deterministic budget auditing and iterative refinement).\n"
            "4. BOOKING WITH HITL SAFETY: Only call `reserve_synthetic_trip` when the user "
            "explicitly asks to reserve/book a verified itinerary. High-value bookings "
            f"(>= ${cfg.high_value_booking_threshold_usd:.0f} USD) automatically require "
            "human confirmation.\n"
            "5. TRANSPARENCY: Always present exact itemized USD figures from tool results and "
            "clearly note when a requested destination is unsupported."
        ),
        tools=coordinator_tools,
        sub_agents=[planning_pipeline],
        after_agent_callback=consolidate_session_memory_callback,
    )


def build_app(
    model: str | BaseLlm | None = None,
    settings: Settings | None = None,
    observability_plugin: ObservabilityPlugin | None = None,
    enable_mcp: bool | None = None,
) -> App:
    """Create the production ADK App with Context Engineering, Retry, and Observability plugins."""
    cfg = settings or get_settings()
    configure_logging(level=cfg.log_level, log_format=cfg.log_format)
    configure_telemetry(settings=cfg)

    obs_plugin = observability_plugin or ObservabilityPlugin()
    context_plugin = ContextFilterPlugin(
        num_invocations_to_keep=cfg.max_context_invocations,
    )
    retry_plugin = ReflectAndRetryToolPlugin(
        max_retries=2,
        throw_exception_if_retry_exceeded=False,
    )

    agent = build_root_agent(model=model, settings=cfg, enable_mcp=enable_mcp)
    return App(
        name=cfg.app_name,
        root_agent=agent,
        plugins=[obs_plugin, context_plugin, retry_plugin],
        context_cache_config=ContextCacheConfig(
            min_tokens=1024,
            ttl_seconds=600,
            cache_intervals=10,
        ),
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap_size,
        ),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )


# Standard ADK discovery exports (`adk web` / `adk run` / `adk eval`).
root_agent = build_root_agent()
app = build_app()
