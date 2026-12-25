"""End-to-end offline integration tests for ADK multi-agent orchestration, API, and evals."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from eval.run_eval import evaluate_evalset
from travel_concierge.agent import build_app
from travel_concierge.config import Settings
from travel_concierge.memory.sqlite_memory_service import SqliteMemoryService
from travel_concierge.mock_llm import DeterministicTravelMockLlm
from travel_concierge.observability.plugin import ObservabilityPlugin
from travel_concierge.observability.telemetry import configure_telemetry
from travel_concierge.server import create_http_app


@pytest.mark.asyncio
async def test_multi_agent_pipeline_refines_over_budget_itinerary(tmp_path: Path) -> None:
    """Verify ParallelAgent -> LoopAgent rejects over-budget draft on iter 1 & approves iter 2."""
    exporter = InMemorySpanExporter()
    provider = configure_telemetry(
        settings=Settings(otel_exporter="none"),
        custom_exporter=exporter,
    )
    obs = ObservabilityPlugin(tracer=provider.get_tracer("integration_test"))
    adk_app = build_app(
        model=DeterministicTravelMockLlm(),
        settings=Settings(otel_exporter="none", log_level="WARNING"),
        observability_plugin=obs,
    )
    session_service = SqliteSessionService(db_path=str(tmp_path / "sessions.db"))
    memory_service = SqliteMemoryService(db_path=str(tmp_path / "memory.db"))

    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
        auto_create_session=True,
    )

    replies: list[str] = []
    async for event in runner.run_async(
        user_id="u_pipeline",
        session_id="s_kyoto",
        new_message=types.Content(
            role="user",
            parts=[
                types.Part.from_text(
                    text="Plan a 4-night Kyoto trip for 2 from SFO under $3,200."
                )
            ],
        ),
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "text", None):
                    replies.append(part.text)

    await runner.close()

    session = await session_service.get_session(
        app_name=adk_app.name,
        user_id="u_pipeline",
        session_id="s_kyoto",
    )
    assert session is not None
    assert session.state["budget_approved"] is True
    assert session.state["latest_budget"]["within_budget"] is True
    assert session.state["latest_budget"]["grand_total_usd"] <= 3200.0
    assert "APPROVED BUDGET LEDGER" in replies[-1]

    metrics = obs.get_metrics_snapshot()
    # Iteration 1 rejected + iteration 2 approved => calculate_trip_budget ran twice!
    assert metrics["tool_call_counts"]["calculate_trip_budget"] == 2
    assert metrics["tool_call_counts"]["validate_and_finalize_budget"] == 2
    assert metrics["tool_call_counts"]["search_flights"] == 1
    assert metrics["tool_call_counts"]["search_hotels"] == 1
    assert metrics["tool_call_counts"]["search_activities"] == 1
    assert metrics["prompt_tokens"] > 0
    assert len(exporter.get_finished_spans()) >= 10


@pytest.mark.asyncio
async def test_cross_session_memory_consolidation(tmp_path: Path) -> None:
    """Verify Session 1 saves user preferences and auto-consolidates them into SQLite Memory."""
    adk_app = build_app(
        model=DeterministicTravelMockLlm(),
        settings=Settings(otel_exporter="none", log_level="WARNING"),
    )
    session_service = SqliteSessionService(db_path=str(tmp_path / "sessions.db"))
    memory_service = SqliteMemoryService(db_path=str(tmp_path / "memory.db"))

    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
        auto_create_session=True,
    )

    async for _ in runner.run_async(
        user_id="u_mem",
        session_id="session_one",
        new_message=types.Content(
            role="user",
            parts=[types.Part.from_text(text="Remember my home airport is SFO.")],
        ),
    ):
        pass

    await runner.close()

    recalled = await memory_service.search_memory(
        app_name=adk_app.name,
        user_id="u_mem",
        query="home airport SFO",
    )
    combined = " ".join(
        part.text or ""
        for entry in recalled.memories
        if entry.content
        for part in (entry.content.parts or [])
    )
    assert "home_airport=SFO" in combined


@pytest.mark.asyncio
async def test_fastapi_server_endpoints(tmp_path: Path) -> None:
    """Verify health, readiness, A2A discovery, chat, and live metrics HTTP endpoints."""
    cfg = Settings(
        session_backend="sqlite",
        session_db_path=str(tmp_path / "http_sessions.db"),
        memory_backend="sqlite",
        memory_db_path=str(tmp_path / "http_memory.db"),
        otel_exporter="none",
        log_level="WARNING",
    )
    api = create_http_app(settings=cfg, use_mock_llm=True)

    transport = httpx.ASGITransport(app=api)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        health = await client.get("/healthz")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        ready = await client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"

        card = await client.get("/.well-known/agent.json")
        assert card.status_code == 200
        assert card.json()["name"] == "Smart Travel & Budget Concierge"

        chat = await client.post(
            "/v1/chat",
            json={
                "user_id": "http_user",
                "session_id": "http_sess_1",
                "message": "Convert 500 EUR to USD.",
            },
        )
        assert chat.status_code == 200
        body = chat.json()
        assert "540" in body["reply"]
        assert body["events_count"] >= 1

        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        assert metrics.json()["tool_calls"] >= 1


@pytest.mark.asyncio
async def test_offline_golden_evalset_passes() -> None:
    """Verify golden ADK EvalSet passes schema validation and 100% trajectory assertions."""
    report = await evaluate_evalset()
    assert report["all_passed"] is True
    assert report["cases_total"] == 5
    assert report["cases_passed"] == 5
    assert report["avg_trajectory_score"] == 1.0
    assert report["otel_spans_recorded"] > 0
