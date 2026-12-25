"""ADK BasePlugin providing pre-action logs, PII redaction, OpenTelemetry spans, and metrics."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from travel_concierge.observability.pii import (
    contains_pii,
    redact_pii_payload,
    redact_pii_text,
)
from travel_concierge.observability.telemetry import get_tracer

logger = logging.getLogger("travel_concierge.observability")


@dataclass
class MetricsSnapshot:
    """Snapshot of runtime agent, LLM, tool, latency, token, and PII-redaction metrics."""

    agent_runs: int = 0
    model_calls: int = 0
    model_errors: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    pii_redactions: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tool_latency_ms: float = 0.0
    total_model_latency_ms: float = 0.0
    tool_call_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        avg_tool_ms = (
            round(self.total_tool_latency_ms / self.tool_calls, 2)
            if self.tool_calls
            else 0.0
        )
        avg_model_ms = (
            round(self.total_model_latency_ms / self.model_calls, 2)
            if self.model_calls
            else 0.0
        )
        return {
            "agent_runs": self.agent_runs,
            "model_calls": self.model_calls,
            "model_errors": self.model_errors,
            "tool_calls": self.tool_calls,
            "tool_errors": self.tool_errors,
            "pii_redactions": self.pii_redactions,
            "prompt_tokens": self.prompt_tokens,
            "output_tokens": self.output_tokens,
            "avg_tool_latency_ms": avg_tool_ms,
            "avg_model_latency_ms": avg_model_ms,
            "tool_call_counts": dict(self.tool_call_counts),
        }


class ObservabilityPlugin(BasePlugin):
    """Captures pre/post-action structured JSON logs, PII redaction, OTel spans, and metrics."""

    def __init__(
        self,
        name: str = "travel_observability_plugin",
        tracer: trace.Tracer | None = None,
    ) -> None:
        super().__init__(name=name)
        self._tracer = tracer
        self._metrics = MetricsSnapshot()
        self._agent_spans: dict[str, tuple[Span, float]] = {}
        self._model_spans: dict[str, tuple[Span, float]] = {}
        self._tool_spans: dict[str, tuple[Span, float]] = {}

    @property
    def tracer(self) -> trace.Tracer:
        return self._tracer or get_tracer("travel_concierge.plugin")

    def get_metrics_snapshot(self) -> dict[str, Any]:
        """Return a serializable dictionary of aggregated runtime metrics."""
        return self._metrics.to_dict()

    def reset_metrics(self) -> None:
        """Reset in-memory counters (useful between isolated evaluation runs)."""
        self._metrics = MetricsSnapshot()

    @staticmethod
    def _trace_id_hex(span: Span | None) -> str | None:
        if span is None:
            return None
        ctx = span.get_span_context()
        if not ctx or not ctx.trace_id:
            return None
        return format(ctx.trace_id, "032x")

    def _scrub_text(self, text: str, max_len: int = 240) -> str:
        snippet = text[:max_len]
        if contains_pii(snippet):
            self._metrics.pii_redactions += 1
        return redact_pii_text(snippet)

    def _scrub_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        scrubbed = redact_pii_payload(payload)
        if scrubbed != payload:
            self._metrics.pii_redactions += 1
        return scrubbed

    @staticmethod
    def _extract_prompt_preview(llm_request: LlmRequest) -> str:
        for content in reversed(llm_request.contents or []):
            texts = [p.text for p in (content.parts or []) if getattr(p, "text", None)]
            if texts:
                return " ".join(texts).strip()
        return ""

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        raw_text = " ".join(
            p.text for p in (user_message.parts or []) if getattr(p, "text", None)
        ).strip()
        logger.info(
            "User message received before agent execution",
            extra={
                "structured": {
                    "event_type": "user.message",
                    "intended_action": "handle_user_request",
                    "session_id": invocation_context.session.id,
                    "invocation_id": invocation_context.invocation_id,
                    "message_preview": self._scrub_text(raw_text),
                }
            },
        )
        return None

    async def before_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> types.Content | None:
        key = f"{callback_context.invocation_id}:{agent.name}"
        span = self.tracer.start_span(
            f"agent.{agent.name}",
            attributes={
                "adk.agent.name": agent.name,
                "adk.invocation_id": callback_context.invocation_id,
                "adk.session_id": callback_context.session.id,
                "adk.user_id": self._scrub_text(callback_context.session.user_id, max_len=128),
            },
        )
        self._agent_spans[key] = (span, time.perf_counter())
        self._metrics.agent_runs += 1
        logger.info(
            "Intended agent execution before run",
            extra={
                "structured": {
                    "event_type": "agent.start",
                    "intended_action": f"run_agent:{agent.name}",
                    "agent_name": agent.name,
                    "session_id": callback_context.session.id,
                    "invocation_id": callback_context.invocation_id,
                    "trace_id": self._trace_id_hex(span),
                }
            },
        )
        return None

    async def after_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> types.Content | None:
        key = f"{callback_context.invocation_id}:{agent.name}"
        entry = self._agent_spans.pop(key, None)
        duration_ms = 0.0
        trace_id = None
        if entry is not None:
            span, started = entry
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            span.set_attribute("adk.duration_ms", duration_ms)
            span.set_status(Status(StatusCode.OK))
            trace_id = self._trace_id_hex(span)
            span.end()

        logger.info(
            "Agent execution finished",
            extra={
                "structured": {
                    "event_type": "agent.end",
                    "agent_name": agent.name,
                    "session_id": callback_context.session.id,
                    "duration_ms": duration_ms,
                    "trace_id": trace_id,
                }
            },
        )
        return None

    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> LlmResponse | None:
        key = f"{callback_context.invocation_id}:{callback_context.agent_name}"
        content_turns = len(llm_request.contents or [])
        model_name = str(llm_request.model or "default")
        declared_tools = sorted(llm_request.tools_dict.keys())
        prompt_preview = self._scrub_text(self._extract_prompt_preview(llm_request))

        span = self.tracer.start_span(
            f"llm.{callback_context.agent_name}",
            attributes={
                "adk.agent.name": callback_context.agent_name,
                "gen_ai.request.model": model_name,
                "adk.context.turns": content_turns,
                "adk.tools.available_count": len(declared_tools),
            },
        )
        self._model_spans[key] = (span, time.perf_counter())
        self._metrics.model_calls += 1

        logger.info(
            "Intended model call before execution",
            extra={
                "structured": {
                    "event_type": "llm.before_call",
                    "intended_action": f"invoke_model:{model_name}",
                    "agent_name": callback_context.agent_name,
                    "model": model_name,
                    "session_id": callback_context.session.id,
                    "invocation_id": callback_context.invocation_id,
                    "context_turns": content_turns,
                    "declared_tools": declared_tools,
                    "prompt_preview": prompt_preview,
                    "trace_id": self._trace_id_hex(span),
                }
            },
        )
        return None

    async def after_model_callback(
        self, *, callback_context: CallbackContext, llm_response: LlmResponse
    ) -> LlmResponse | None:
        key = f"{callback_context.invocation_id}:{callback_context.agent_name}"
        entry = self._model_spans.pop(key, None)
        duration_ms = 0.0
        trace_id = None

        usage = llm_response.usage_metadata
        prompt_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        self._metrics.prompt_tokens += prompt_tok
        self._metrics.output_tokens += output_tok

        if entry is not None:
            span, started = entry
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            self._metrics.total_model_latency_ms += duration_ms
            span.set_attribute("adk.duration_ms", duration_ms)
            span.set_attribute("gen_ai.usage.input_tokens", prompt_tok)
            span.set_attribute("gen_ai.usage.output_tokens", output_tok)
            span.set_status(Status(StatusCode.OK))
            trace_id = self._trace_id_hex(span)
            span.end()

        logger.info(
            "Model call completed",
            extra={
                "structured": {
                    "event_type": "llm.end",
                    "agent_name": callback_context.agent_name,
                    "duration_ms": duration_ms,
                    "prompt_tokens": prompt_tok,
                    "output_tokens": output_tok,
                    "trace_id": trace_id,
                }
            },
        )
        return None

    async def on_model_error_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
        error: Exception,
    ) -> LlmResponse | None:
        del llm_request
        key = f"{callback_context.invocation_id}:{callback_context.agent_name}"
        self._metrics.model_errors += 1
        safe_error = self._scrub_text(str(error), max_len=400)
        entry = self._model_spans.pop(key, None)
        if entry is not None:
            span, _ = entry
            span.set_status(Status(StatusCode.ERROR, safe_error))
            span.end()
        logger.error(
            "Model call failed",
            extra={
                "structured": {
                    "event_type": "llm.error",
                    "agent_name": callback_context.agent_name,
                    "error": safe_error,
                }
            },
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        key = f"{tool_context.invocation_id}:{tool.name}:{tool_context.function_call_id}"
        redacted_args = self._scrub_payload(tool_args)
        span = self.tracer.start_span(
            f"tool.{tool.name}",
            attributes={
                "adk.tool.name": tool.name,
                "adk.agent.name": tool_context.agent_name,
                "adk.tool.arg_keys": ",".join(sorted(tool_args.keys())),
            },
        )
        self._tool_spans[key] = (span, time.perf_counter())
        self._metrics.tool_calls += 1
        self._metrics.tool_call_counts[tool.name] = (
            self._metrics.tool_call_counts.get(tool.name, 0) + 1
        )

        logger.info(
            "Intended tool call before execution",
            extra={
                "structured": {
                    "event_type": "tool.before_call",
                    "intended_action": f"execute_tool:{tool.name}",
                    "tool_name": tool.name,
                    "agent_name": tool_context.agent_name,
                    "session_id": tool_context.session.id,
                    "invocation_id": tool_context.invocation_id,
                    "tool_args": redacted_args,
                    "trace_id": self._trace_id_hex(span),
                }
            },
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        del tool_args
        key = f"{tool_context.invocation_id}:{tool.name}:{tool_context.function_call_id}"
        entry = self._tool_spans.pop(key, None)
        duration_ms = 0.0
        trace_id = None
        tool_status = result.get("status", "ok") if isinstance(result, dict) else "ok"
        if tool_status == "error":
            self._metrics.tool_errors += 1

        if entry is not None:
            span, started = entry
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            self._metrics.total_tool_latency_ms += duration_ms
            span.set_attribute("adk.duration_ms", duration_ms)
            span.set_attribute("adk.tool.status", str(tool_status))
            if tool_status == "error":
                span.set_status(Status(StatusCode.ERROR, str(result.get("error_code", "error"))))
            else:
                span.set_status(Status(StatusCode.OK))
            trace_id = self._trace_id_hex(span)
            span.end()

        logger.info(
            "Tool call finished",
            extra={
                "structured": {
                    "event_type": "tool.end",
                    "tool_name": tool.name,
                    "agent_name": tool_context.agent_name,
                    "tool_status": tool_status,
                    "duration_ms": duration_ms,
                    "trace_id": trace_id,
                }
            },
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        del tool_args
        key = f"{tool_context.invocation_id}:{tool.name}:{tool_context.function_call_id}"
        self._metrics.tool_errors += 1
        safe_error = self._scrub_text(str(error), max_len=400)
        entry = self._tool_spans.pop(key, None)
        if entry is not None:
            span, _ = entry
            span.set_status(Status(StatusCode.ERROR, safe_error))
            span.end()
        logger.error(
            "Tool execution raised exception",
            extra={
                "structured": {
                    "event_type": "tool.error",
                    "tool_name": tool.name,
                    "agent_name": tool_context.agent_name,
                    "error": safe_error,
                }
            },
        )
        return None
