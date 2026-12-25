"""Cloud-Logging-friendly structured JSON logging setup."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any


from travel_concierge.observability.pii import redact_pii_payload, redact_pii_text


class JsonLogFormatter(logging.Formatter):
    """Formats log records as PII-redacted single-line JSON for Cloud Logging."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redact_pii_text(record.getMessage()),
        }
        structured = getattr(record, "structured", None)
        if isinstance(structured, dict):
            payload.update(redact_pii_payload(structured))
        if record.exc_info:
            payload["exception"] = redact_pii_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", log_format: str = "json") -> None:
    """Configure root logging for the travel_concierge namespace."""
    logger = logging.getLogger("travel_concierge")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        if log_format.lower() == "json":
            handler.setFormatter(JsonLogFormatter())
        else:
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
            )
        logger.addHandler(handler)
    logger.propagate = False
