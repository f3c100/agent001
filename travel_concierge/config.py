"""Configuration management for the Smart Travel & Budget Concierge Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent
DEFAULT_CATALOG_PATH = PACKAGE_ROOT / "data" / "synthetic_catalog.json"


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _as_float(value: str | None, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Strongly-typed runtime settings sourced from environment variables."""

    app_name: str = "travel_concierge"
    gemini_model: str = "gemini-2.5-flash"
    fast_model: str = "gemini-2.5-flash-lite"
    balanced_model: str = "gemini-2.5-flash"
    reasoning_model: str = "gemini-2.5-pro"
    session_backend: str = "sqlite"
    session_db_path: str = "./data/runtime/sessions.db"
    memory_backend: str = "sqlite"
    memory_db_path: str = "./data/runtime/long_term_memory.db"
    catalog_path: Path = DEFAULT_CATALOG_PATH
    max_refinement_iterations: int = 3
    max_context_invocations: int = 12
    compaction_interval: int = 6
    compaction_overlap_size: int = 2
    high_value_booking_threshold_usd: float = 1500.0
    default_currency: str = "USD"
    log_level: str = "INFO"
    log_format: str = "json"
    otel_service_name: str = "smart-travel-budget-concierge"
    otel_exporter: str = "none"
    otel_otlp_endpoint: str | None = None
    enable_mcp_tools: bool = False

    @classmethod
    def from_env(cls) -> Settings:
        """Load configuration from environment variables with safe defaults."""
        balanced = os.getenv("GEMINI_BALANCED_MODEL") or os.getenv(
            "GEMINI_MODEL", "gemini-2.5-flash"
        )
        return cls(
            app_name=os.getenv("ADK_APP_NAME", "travel_concierge"),
            gemini_model=balanced,
            fast_model=os.getenv("GEMINI_FAST_MODEL", "gemini-2.5-flash-lite"),
            balanced_model=balanced,
            reasoning_model=os.getenv("GEMINI_REASONING_MODEL", "gemini-2.5-pro"),
            session_backend=os.getenv("SESSION_BACKEND", "sqlite").lower(),
            session_db_path=os.getenv("SESSION_DB_PATH", "./data/runtime/sessions.db"),
            memory_backend=os.getenv("MEMORY_BACKEND", "sqlite").lower(),
            memory_db_path=os.getenv("MEMORY_DB_PATH", "./data/runtime/long_term_memory.db"),
            catalog_path=Path(os.getenv("TRAVEL_CATALOG_PATH", str(DEFAULT_CATALOG_PATH))),
            max_refinement_iterations=max(1, _as_int(os.getenv("MAX_REFINEMENT_ITERATIONS"), 3)),
            max_context_invocations=max(2, _as_int(os.getenv("MAX_CONTEXT_INVOCATIONS"), 12)),
            compaction_interval=max(2, _as_int(os.getenv("COMPACTION_INTERVAL"), 6)),
            compaction_overlap_size=max(1, _as_int(os.getenv("COMPACTION_OVERLAP_SIZE"), 2)),
            high_value_booking_threshold_usd=_as_float(
                os.getenv("HIGH_VALUE_BOOKING_THRESHOLD_USD"), 1500.0
            ),
            default_currency=os.getenv("DEFAULT_CURRENCY", "USD").upper(),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            log_format=os.getenv("LOG_FORMAT", "json").lower(),
            otel_service_name=os.getenv("OTEL_SERVICE_NAME", "smart-travel-budget-concierge"),
            otel_exporter=os.getenv("OTEL_EXPORTER", "none").lower(),
            otel_otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
            enable_mcp_tools=_as_bool(os.getenv("ENABLE_MCP_TOOLS"), default=False),
        )


def get_settings() -> Settings:
    """Return a freshly loaded Settings object."""
    return Settings.from_env()
