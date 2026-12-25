"""Automated trajectory & invariant evaluation runner for CI and local verification."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from google.adk.evaluation.eval_config import EvalConfig
from google.adk.evaluation.eval_set import EvalSet
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from travel_concierge.agent import build_app
from travel_concierge.config import Settings
from travel_concierge.memory.sqlite_memory_service import SqliteMemoryService
from travel_concierge.mock_llm import DeterministicTravelMockLlm
from travel_concierge.observability.plugin import ObservabilityPlugin
from travel_concierge.observability.telemetry import configure_telemetry

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_EVALSET = EVAL_DIR / "travel_concierge.evalset.json"
DEFAULT_CONFIG = EVAL_DIR / "eval_config.json"


async def evaluate_evalset(
    evalset_path: Path = DEFAULT_EVALSET,
    config_path: Path = DEFAULT_CONFIG,
) -> dict[str, Any]:
    """Validate ADK EvalSet/EvalConfig schemas and run offline trajectory evaluations."""
    raw_evalset = json.loads(evalset_path.read_text(encoding="utf-8"))
    raw_config = json.loads(config_path.read_text(encoding="utf-8"))

    # Schema-validate both artifacts directly against Google ADK Pydantic models.
    eval_set = EvalSet.model_validate(raw_evalset)
    eval_config = EvalConfig.model_validate(raw_config)
    min_traj_score = float(eval_config.criteria.get("tool_trajectory_avg_score", 0.9))

    span_exporter = InMemorySpanExporter()
    provider = configure_telemetry(
        settings=Settings(otel_exporter="none"),
        custom_exporter=span_exporter,
    )
    tracer = provider.get_tracer("travel_concierge.eval")

    case_results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        session_service = SqliteSessionService(db_path=str(Path(tmpdir) / "eval_sessions.db"))
        memory_service = SqliteMemoryService(db_path=str(Path(tmpdir) / "eval_memory.db"))

        for case in eval_set.eval_cases:
            obs_plugin = ObservabilityPlugin(tracer=tracer)
            adk_app = build_app(
                model=DeterministicTravelMockLlm(),
                settings=Settings(otel_exporter="none", log_level="WARNING"),
                observability_plugin=obs_plugin,
            )
            runner = Runner(
                app=adk_app,
                session_service=session_service,
                memory_service=memory_service,
                auto_create_session=True,
            )

            expected_tools: list[str] = []
            observed_tools: list[str] = []
            final_reply = ""
            user_id = (case.session_input.user_id if case.session_input else None) or case.eval_id
            session_id = f"session_{case.eval_id}"

            for turn in case.conversation or []:
                if turn.intermediate_data and turn.intermediate_data.tool_uses:
                    expected_tools.extend(
                        fc.name for fc in turn.intermediate_data.tool_uses if fc.name
                    )

                prompt_text = ""
                if turn.user_content and turn.user_content.parts:
                    prompt_text = " ".join(
                        p.text for p in turn.user_content.parts if getattr(p, "text", None)
                    )

                async for event in runner.run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=prompt_text)],
                    ),
                ):
                    if event.content and event.content.parts:
                        for part in event.content.parts:
                            if getattr(part, "function_call", None) and part.function_call.name:
                                observed_tools.append(part.function_call.name)
                            if getattr(part, "text", None):
                                final_reply = part.text

            await runner.close()

            expected_set = set(expected_tools)
            matched = expected_set & set(observed_tools)
            trajectory_score = len(matched) / len(expected_set) if expected_set else 1.0

            session = await session_service.get_session(
                app_name=adk_app.name,
                user_id=user_id,
                session_id=session_id,
            )
            budget_ok = True
            if "budget" in case.eval_id or "trip" in case.eval_id:
                latest_budget = session.state.get("latest_budget", {}) if session else {}
                budget_ok = bool(
                    session
                    and session.state.get("budget_approved") is True
                    and latest_budget.get("within_budget") is True
                )

            passed = trajectory_score >= min_traj_score and budget_ok
            case_results.append(
                {
                    "eval_id": case.eval_id,
                    "passed": passed,
                    "trajectory_score": round(trajectory_score, 3),
                    "budget_invariant_ok": budget_ok,
                    "expected_tools": sorted(expected_set),
                    "observed_tools": observed_tools,
                    "final_reply": final_reply,
                    "metrics": obs_plugin.get_metrics_snapshot(),
                }
            )

    finished_spans = span_exporter.get_finished_spans()
    total = len(case_results)
    passed_count = sum(1 for item in case_results if item["passed"])
    avg_trajectory = (
        round(sum(item["trajectory_score"] for item in case_results) / total, 3)
        if total
        else 0.0
    )

    return {
        "eval_set_id": eval_set.eval_set_id,
        "cases_total": total,
        "cases_passed": passed_count,
        "pass_rate": round(passed_count / total, 3) if total else 0.0,
        "avg_trajectory_score": avg_trajectory,
        "otel_spans_recorded": len(finished_spans),
        "all_passed": passed_count == total and len(finished_spans) > 0,
        "results": case_results,
    }


def main() -> None:
    """CLI entrypoint for CI evaluation gating."""
    report = asyncio.run(evaluate_evalset())
    print(json.dumps(report, indent=2))
    if not report["all_passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
