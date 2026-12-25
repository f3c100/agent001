"""Interactive and single-shot CLI entrypoint for the Smart Travel & Budget Concierge."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any

from google.adk.runners import Runner
from google.genai import types

from travel_concierge.agent import build_app
from travel_concierge.config import get_settings
from travel_concierge.memory.sqlite_memory_service import (
    create_memory_service,
    create_session_service,
)
from travel_concierge.mock_llm import DeterministicTravelMockLlm
from travel_concierge.observability.plugin import ObservabilityPlugin


async def run_single_turn(
    *,
    prompt: str,
    user_id: str = "demo_traveler",
    session_id: str = "demo_session_01",
    demo_offline: bool = False,
) -> dict[str, Any]:
    """Execute one user turn through the full ADK App, Runner, Session, Memory, and Telemetry."""
    settings = get_settings()
    obs_plugin = ObservabilityPlugin()
    model = DeterministicTravelMockLlm() if demo_offline else None
    adk_app = build_app(model=model, settings=settings, observability_plugin=obs_plugin)
    session_service = create_session_service(settings)
    memory_service = create_memory_service(settings)

    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
        auto_create_session=True,
    )

    user_message = types.Content(role="user", parts=[types.Part.from_text(text=prompt)])
    text_chunks: list[str] = []
    event_count = 0

    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        new_message=user_message,
    ):
        event_count += 1
        if event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "text", None):
                    text_chunks.append(part.text)

    await runner.close()

    return {
        "user_id": user_id,
        "session_id": session_id,
        "reply": text_chunks[-1] if text_chunks else "",
        "events_count": event_count,
        "metrics": obs_plugin.get_metrics_snapshot(),
    }


def main() -> None:
    """Parse CLI arguments and run a prompt or offline demo."""
    parser = argparse.ArgumentParser(
        description="Smart Travel & Budget Concierge Agent CLI"
    )
    parser.add_argument(
        "--prompt",
        default="Plan a 4-night Kyoto trip for 2 from SFO under $3,200.",
        help="User prompt to send to the concierge agent.",
    )
    parser.add_argument("--user-id", default="demo_traveler")
    parser.add_argument("--session-id", default="demo_session_01")
    parser.add_argument(
        "--demo-offline",
        action="store_true",
        help="Run with the deterministic offline mock LLM (no GOOGLE_API_KEY required).",
    )
    args = parser.parse_args()

    offline = args.demo_offline or (
        not os.getenv("GOOGLE_API_KEY") and os.getenv("GOOGLE_GENAI_USE_VERTEXAI") != "TRUE"
    )
    result = asyncio.run(
        run_single_turn(
            prompt=args.prompt,
            user_id=args.user_id,
            session_id=args.session_id,
            demo_offline=offline,
        )
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
