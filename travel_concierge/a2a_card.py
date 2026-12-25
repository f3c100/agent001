"""Agent-to-Agent (A2A) protocol discovery manifest (AgentCard)."""

from __future__ import annotations

from typing import Any


def build_a2a_agent_card(base_url: str = "http://localhost:8080") -> dict[str, Any]:
    """Return a standards-aligned A2A AgentCard describing capabilities and skills."""
    normalized_url = base_url.rstrip("/")
    return {
        "name": "Smart Travel & Budget Concierge",
        "description": (
            "Multi-agent travel concierge built on Google ADK providing parallel destination "
            "research, deterministic budget auditing with bounded maker-checker refinement, "
            "cross-session traveler memory, and HITL-protected synthetic booking."
        ),
        "version": "1.0.0",
        "url": f"{normalized_url}/v1/chat",
        "protocolVersion": "0.2.0",
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "stateTransitionHistory": True,
        },
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": [
            {
                "id": "plan-budgeted-trip",
                "name": "Plan Budget-Verified Trip",
                "description": (
                    "Concurrently researches flights, hotels, and activities, then iterates "
                    "between an itinerary planner and deterministic budget auditor."
                ),
                "tags": ["travel", "budget", "multi-agent", "itinerary"],
                "examples": [
                    "Plan a 4-night Kyoto trip for 2 from SFO under $3,200.",
                    "Build a kid-friendly 3-night Lisbon itinerary under $2,800.",
                ],
            },
            {
                "id": "manage-traveler-memory",
                "name": "Manage Traveler Preferences",
                "description": (
                    "Persists and recalls dietary restrictions, home airport, and travel "
                    "style preferences across sessions."
                ),
                "tags": ["memory", "personalization", "context"],
                "examples": [
                    "Remember my home airport is SFO and I prefer vegetarian-friendly food."
                ],
            },
            {
                "id": "hitl-synthetic-booking",
                "name": "HITL-Protected Synthetic Reservation",
                "description": (
                    "Creates idempotent synthetic reservations with mandatory human approval "
                    "for high-value itineraries."
                ),
                "tags": ["booking", "hitl", "safety"],
            },
        ],
    }
