"""Production FastAPI service exposing chat, health, metrics, and A2A AgentCard endpoints."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from google.adk.runners import Runner
from google.genai import types

from travel_concierge.a2a_card import build_a2a_agent_card
from travel_concierge.agent import build_app
from travel_concierge.config import Settings, get_settings
from travel_concierge.memory.sqlite_memory_service import (
    create_memory_service,
    create_session_service,
)
from travel_concierge.mock_llm import DeterministicTravelMockLlm
from travel_concierge.observability.plugin import ObservabilityPlugin
from travel_concierge.routing import ModelRouter
from travel_concierge.schemas import ChatRequest, ChatResponse


def create_http_app(
    *,
    settings: Settings | None = None,
    use_mock_llm: bool | None = None,
) -> FastAPI:
    """Create a FastAPI service wrapping the ADK Runner and ObservabilityPlugin."""
    cfg = settings or get_settings()
    offline = (
        use_mock_llm
        if use_mock_llm is not None
        else (not os.getenv("GOOGLE_API_KEY") and os.getenv("GOOGLE_GENAI_USE_VERTEXAI") != "TRUE")
    )

    obs_plugin = ObservabilityPlugin()
    model = DeterministicTravelMockLlm() if offline else None
    router = ModelRouter(settings=cfg, model_override=model)
    adk_app = build_app(model=model, settings=cfg, observability_plugin=obs_plugin)
    session_service = create_session_service(cfg)
    memory_service = create_memory_service(cfg)
    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
        auto_create_session=True,
    )

    api = FastAPI(
        title="Smart Travel & Budget Concierge API",
        version="1.0.0",
        description="Google ADK multi-agent travel planning service (synthetic toy demo).",
    )
    api.state.observability_plugin = obs_plugin
    api.state.runner = runner
    api.state.offline_mode = offline

    @api.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"status": "ok", "service": cfg.otel_service_name, "offline_mode": offline}

    @api.get("/readyz")
    async def readyz() -> dict[str, Any]:
        return {
            "status": "ready",
            "session_backend": cfg.session_backend,
            "memory_backend": cfg.memory_backend,
            "model_routing": router.describe_routing_table(),
        }

    @api.get("/metrics")
    async def metrics() -> dict[str, Any]:
        return obs_plugin.get_metrics_snapshot()

    @api.get("/.well-known/agent.json")
    async def a2a_agent_card(request: Request) -> dict[str, Any]:
        return build_a2a_agent_card(base_url=str(request.base_url))

    @api.post("/v1/chat", response_model=ChatResponse)
    async def chat(payload: ChatRequest) -> ChatResponse:
        try:
            content = types.Content(
                role="user",
                parts=[types.Part.from_text(text=payload.message)],
            )
            replies: list[str] = []
            events_count = 0
            async for event in runner.run_async(
                user_id=payload.user_id,
                session_id=payload.session_id,
                new_message=content,
            ):
                events_count += 1
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        if getattr(part, "text", None):
                            replies.append(part.text)
            return ChatResponse(
                session_id=payload.session_id,
                user_id=payload.user_id,
                reply=replies[-1] if replies else "",
                events_count=events_count,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Agent execution error: {exc}") from exc

    return api


app = create_http_app()
