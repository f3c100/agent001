"""OpenTelemetry tracing configuration for local dev, CI tests, and OTLP collectors."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)

from travel_concierge.config import Settings

_ACTIVE_PROVIDER: TracerProvider | None = None


def configure_telemetry(
    settings: Settings | None = None,
    custom_exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Initialize an OpenTelemetry TracerProvider with the requested exporter."""
    global _ACTIVE_PROVIDER
    cfg = settings or Settings.from_env()

    resource = Resource.create(
        {
            "service.name": cfg.otel_service_name,
            "service.version": "1.0.0",
            "deployment.environment": "synthetic-demo",
        }
    )
    provider = TracerProvider(resource=resource)

    if custom_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(custom_exporter))
    elif cfg.otel_exporter == "console":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif cfg.otel_exporter == "otlp" and cfg.otel_otlp_endpoint:
        exporter = OTLPSpanExporter(endpoint=cfg.otel_otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(exporter))

    _ACTIVE_PROVIDER = provider
    return provider


def get_tracer(name: str = "travel_concierge") -> trace.Tracer:
    """Return a tracer from the active provider (or global default provider)."""
    provider = _ACTIVE_PROVIDER or trace.get_tracer_provider()
    return provider.get_tracer(name)
