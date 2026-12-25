"""Unit tests for strategic model routing, PII redaction, and before-action logging."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import pytest
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.events.event import Event
from google.adk.runners import Runner
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.adk.sessions.session import Session
from google.genai import types

from travel_concierge.agent import build_app, build_root_agent
from travel_concierge.config import Settings
from travel_concierge.memory.sqlite_memory_service import SqliteMemoryService
from travel_concierge.mock_llm import DeterministicTravelMockLlm
from travel_concierge.observability.logging_config import JsonLogFormatter
from travel_concierge.observability.pii import (
    contains_pii,
    redact_pii_payload,
    redact_pii_text,
)
from travel_concierge.observability.plugin import ObservabilityPlugin
from travel_concierge.routing import AgentRole, ModelRouter


def _collect_llm_agents(agent: BaseAgent) -> dict[str, LlmAgent]:
    found: dict[str, LlmAgent] = {}
    if isinstance(agent, LlmAgent):
        found[agent.name] = agent
    for sub in agent.sub_agents:
        found.update(_collect_llm_agents(sub))
    return found


def test_strategic_model_routing_assigns_models_by_task_complexity() -> None:
    settings = Settings(
        fast_model="gemini-2.5-flash-lite",
        balanced_model="gemini-2.5-flash",
        reasoning_model="gemini-2.5-pro",
    )
    root = build_root_agent(settings=settings)
    agents = _collect_llm_agents(root)

    assert agents[AgentRole.COORDINATOR.value].model == "gemini-2.5-flash"
    assert agents[AgentRole.FLIGHT_RESEARCH.value].model == "gemini-2.5-flash-lite"
    assert agents[AgentRole.STAY_ACTIVITY_RESEARCH.value].model == "gemini-2.5-flash-lite"
    assert agents[AgentRole.ITINERARY_PLANNER.value].model == "gemini-2.5-pro"
    assert agents[AgentRole.BUDGET_AUDITOR.value].model == "gemini-2.5-pro"

    table = ModelRouter(settings=settings).describe_routing_table()
    assert table[AgentRole.FLIGHT_RESEARCH.value]["tier"] == "fast"
    assert table[AgentRole.COORDINATOR.value]["tier"] == "balanced"
    assert table[AgentRole.ITINERARY_PLANNER.value]["tier"] == "reasoning"


def test_pii_redactor_scrubs_sensitive_data_without_corrupting_synthetic_ids() -> None:
    raw = (
        "Contact jane.doe@example.com or 415-555-0199, SSN 123-45-6789, "
        "card 4111-1111-1111-1111, passport #P9876543, token Bearer eyJhbGciOi.abc123 "
        "for flight SYN-KY-101 and hotel HTL-KY-01 ($2,675.20)."
    )
    assert contains_pii(raw) is True
    scrubbed = redact_pii_text(raw)

    assert "jane.doe@example.com" not in scrubbed
    assert "415-555-0199" not in scrubbed
    assert "123-45-6789" not in scrubbed
    assert "4111-1111-1111-1111" not in scrubbed
    assert "P9876543" not in scrubbed
    assert "eyJhbGciOi.abc123" not in scrubbed

    assert "[REDACTED_EMAIL]" in scrubbed
    assert "[REDACTED_PHONE]" in scrubbed
    assert "[REDACTED_SSN]" in scrubbed
    assert "[REDACTED_CARD]" in scrubbed
    assert "[REDACTED_PASSPORT]" in scrubbed
    assert "[REDACTED_SECRET]" in scrubbed

    # Synthetic travel identifiers and dollar amounts stay intact.
    assert "SYN-KY-101" in scrubbed
    assert "HTL-KY-01" in scrubbed
    assert "$2,675.20" in scrubbed


def test_pii_redaction_in_json_log_formatter_and_nested_payload() -> None:
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="travel_concierge.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Email alice@example.com called tool",
        args=(),
        exc_info=None,
    )
    record.structured = {
        "event_type": "tool.before_call",
        "tool_args": {
            "email": "alice@example.com",
            "notes": "Call 415-555-0142 about SYN-KY-101",
        },
    }
    output = formatter.format(record)
    assert "alice@example.com" not in output
    assert "415-555-0142" not in output
    parsed = json.loads(output)
    assert parsed["tool_args"]["email"] == "[REDACTED_PII]"
    assert "[REDACTED_PHONE]" in parsed["tool_args"]["notes"]
    assert "SYN-KY-101" in parsed["tool_args"]["notes"]

    nested = redact_pii_payload({"nested": [{"phone_number": "555-123-4567", "city": "Kyoto"}]})
    assert nested["nested"][0]["phone_number"] == "[REDACTED_PII]"
    assert nested["nested"][0]["city"] == "Kyoto"


@pytest.mark.asyncio
async def test_sqlite_memory_redacts_pii_before_writing_to_disk(tmp_path: Path) -> None:
    db_file = tmp_path / "redacted_memory.db"
    memory_service = SqliteMemoryService(db_path=db_file)

    session = Session(
        id="sess_pii",
        app_name="travel_concierge",
        user_id="traveler_pii",
        state={
            "user:travel_preferences": {
                "home_airport": "SFO",
                "interests": "Reach me at bob@example.com or 415-555-0188 for Kyoto food tours",
            }
        },
        events=[
            Event(
                author="user",
                content=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text=(
                                "My email is bob@example.com, SSN 123-45-6789, "
                                "and I love Kyoto matcha workshops."
                            )
                        )
                    ],
                ),
            )
        ],
    )
    await memory_service.add_session_to_memory(session)

    # Inspect raw SQLite rows directly to confirm zero PII reached disk.
    with sqlite3.connect(str(db_file)) as conn:
        rows = conn.execute("SELECT text_content, metadata_json FROM memories").fetchall()

    assert len(rows) >= 2
    blob = " ".join(f"{row[0]} {row[1]}" for row in rows)
    assert "bob@example.com" not in blob
    assert "415-555-0188" not in blob
    assert "123-45-6789" not in blob
    assert "[REDACTED_EMAIL]" in blob
    assert "[REDACTED_SSN]" in blob
    assert "Kyoto" in blob


@pytest.mark.asyncio
async def test_observability_plugin_logs_before_actions_and_redacts_pii() -> None:
    captured: list[dict[str, object]] = []
    formatter = JsonLogFormatter()

    class _CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(json.loads(formatter.format(record)))

    obs_logger = logging.getLogger("travel_concierge.observability")
    handler = _CaptureHandler()
    obs_logger.addHandler(handler)
    old_level = obs_logger.level
    obs_logger.setLevel(logging.INFO)

    try:
        obs = ObservabilityPlugin()
        adk_app = build_app(
            model=DeterministicTravelMockLlm(),
            settings=Settings(otel_exporter="none", log_level="INFO"),
            observability_plugin=obs,
        )
        runner = Runner(
            app=adk_app,
            session_service=InMemorySessionService(),
            auto_create_session=True,
        )
        async for _ in runner.run_async(
            user_id="u_obs",
            session_id="s_obs",
            new_message=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text="Convert 500 EUR to USD and email receipt to test@example.com."
                    )
                ],
            ),
        ):
            pass
        await runner.close()
    finally:
        obs_logger.removeHandler(handler)
        obs_logger.setLevel(old_level)

    event_types = [entry.get("event_type") for entry in captured]
    assert "user.message" in event_types
    assert "agent.start" in event_types
    assert "llm.before_call" in event_types
    assert "llm.end" in event_types
    assert "tool.before_call" in event_types
    assert "tool.end" in event_types

    # Verify strict pre-action ordering: before_call precedes end for both LLM and tools.
    assert event_types.index("llm.before_call") < event_types.index("llm.end")
    assert event_types.index("tool.before_call") < event_types.index("tool.end")

    # Verify intended_action field is present and raw email never appears in any log entry.
    serialized_all = json.dumps(captured)
    assert "test@example.com" not in serialized_all
    assert "[REDACTED_EMAIL]" in serialized_all
    tool_before = next(e for e in captured if e.get("event_type") == "tool.before_call")
    assert tool_before["intended_action"] == "execute_tool:convert_currency"
    assert obs.get_metrics_snapshot()["pii_redactions"] >= 1
