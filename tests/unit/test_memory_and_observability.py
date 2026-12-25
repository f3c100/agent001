"""Unit tests for SQLite MemoryService, OpenTelemetry ObservabilityPlugin, and A2A Card."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from google.adk.events.event import Event
from google.adk.sessions.session import Session
from google.genai import types
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from travel_concierge.a2a_card import build_a2a_agent_card
from travel_concierge.config import Settings
from travel_concierge.memory.sqlite_memory_service import SqliteMemoryService
from travel_concierge.observability.logging_config import JsonLogFormatter
from travel_concierge.observability.telemetry import configure_telemetry


@pytest.mark.asyncio
async def test_sqlite_memory_service_persists_and_searches_across_sessions(tmp_path: Path) -> None:
    db_file = tmp_path / "memory.db"
    service = SqliteMemoryService(db_path=db_file)

    session = Session(
        id="sess_001",
        app_name="travel_concierge",
        user_id="traveler_42",
        state={
            "user:travel_preferences": {
                "home_airport": "SFO",
                "dietary_restriction": "vegetarian",
            }
        },
        events=[
            Event(
                author="user",
                content=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text="I love boutique ryokans in Kyoto and prefer vegetarian food."
                        )
                    ],
                ),
            )
        ],
    )
    await service.add_session_to_memory(session)
    # Re-adding identical session deduplicates cleanly via fingerprint.
    await service.add_session_to_memory(session)

    # Re-instantiate service from disk to verify real SQLite persistence.
    reloaded = SqliteMemoryService(db_path=db_file)
    result = await reloaded.search_memory(
        app_name="travel_concierge",
        user_id="traveler_42",
        query="Kyoto vegetarian hotel",
    )
    assert len(result.memories) >= 2
    texts = [
        " ".join(p.text or "" for p in (m.content.parts or []))
        for m in result.memories
        if m.content
    ]
    assert any("dietary_restriction=vegetarian" in t for t in texts)
    assert any("Kyoto" in t for t in texts)

    # User isolation: another user_id should receive zero memories.
    isolated = await reloaded.search_memory(
        app_name="travel_concierge",
        user_id="other_user",
        query="Kyoto vegetarian",
    )
    assert isolated.memories == []


def test_json_log_formatter_emits_valid_json() -> None:
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="travel_concierge.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Tool finished",
        args=(),
        exc_info=None,
    )
    record.structured = {
        "event_type": "tool.end",
        "tool_name": "search_flights",
        "duration_ms": 1.2,
    }
    formatted = formatter.format(record)
    parsed = json.loads(formatted)
    assert parsed["severity"] == "INFO"
    assert parsed["tool_name"] == "search_flights"
    assert parsed["duration_ms"] == 1.2


def test_configure_telemetry_records_spans() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_telemetry(
        settings=Settings(otel_exporter="none"),
        custom_exporter=exporter,
    )
    tracer = provider.get_tracer("unit_test")
    with tracer.start_as_current_span("synthetic.span") as span:
        span.set_attribute("test.ok", True)

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "synthetic.span"


def test_a2a_agent_card_structure() -> None:
    card = build_a2a_agent_card(base_url="https://example.invalid")
    assert card["name"] == "Smart Travel & Budget Concierge"
    assert card["url"] == "https://example.invalid/v1/chat"
    skill_ids = {s["id"] for s in card["skills"]}
    assert {"plan-budgeted-trip", "manage-traveler-memory", "hitl-synthetic-booking"} <= skill_ids
