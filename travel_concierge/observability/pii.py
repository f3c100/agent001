"""PII and secret redaction utilities for logging, OpenTelemetry spans, and memory storage."""

from __future__ import annotations

import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b"
)
_GROUPED_CARD_RE = re.compile(r"\b(?:\d{4}[-\s]){3}\d{4}\b")
_COMPACT_CARD_RE = re.compile(r"(?<!\w)\d{13,19}(?!\w)")
_PASSPORT_RE = re.compile(
    r"(?i)\b(passport(?:\s*(?:no|num|number|#))?\s*[:#]?\s*)([A-Z0-9]{6,12})\b"
)
_SECRET_TOKEN_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{20,}|ghp_[0-9A-Za-z]{20,}|"
    r"github_pat_[0-9A-Za-z_]{20,}|sk-[0-9A-Za-z]{20,})"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9\-._~+/]+=*)")

SENSITIVE_FIELD_KEYWORDS = (
    "email",
    "phone",
    "mobile",
    "ssn",
    "social_security",
    "passport",
    "credit_card",
    "card_number",
    "cvv",
    "password",
    "passwd",
    "secret",
    "api_key",
    "access_token",
    "auth_token",
    "home_address",
)


def _passes_luhn(digits: str) -> bool:
    """Validate candidate credit card numbers using the Luhn checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _redact_compact_card(match: re.Match[str]) -> str:
    candidate = match.group(0)
    return "[REDACTED_CARD]" if _passes_luhn(candidate) else candidate


def redact_pii_text(text: str) -> str:
    """Scrub common PII and secret patterns from arbitrary text."""
    if not text:
        return text
    cleaned = _SECRET_TOKEN_RE.sub("[REDACTED_SECRET]", text)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED_SECRET]", cleaned)
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
    cleaned = _SSN_RE.sub("[REDACTED_SSN]", cleaned)
    cleaned = _GROUPED_CARD_RE.sub("[REDACTED_CARD]", cleaned)
    cleaned = _COMPACT_CARD_RE.sub(_redact_compact_card, cleaned)
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    cleaned = _PASSPORT_RE.sub(r"\1[REDACTED_PASSPORT]", cleaned)
    return cleaned


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(token in lowered for token in SENSITIVE_FIELD_KEYWORDS)


def redact_pii_payload(payload: Any) -> Any:
    """Recursively redact PII from dictionaries, lists, tuples, and strings."""
    if isinstance(payload, str):
        return redact_pii_text(payload)
    if isinstance(payload, dict):
        redacted: dict[Any, Any] = {}
        for k, v in payload.items():
            if isinstance(k, str) and _is_sensitive_key(k):
                redacted[k] = "[REDACTED_PII]"
            else:
                redacted[k] = redact_pii_payload(v)
        return redacted
    if isinstance(payload, list):
        return [redact_pii_payload(item) for item in payload]
    if isinstance(payload, tuple):
        return tuple(redact_pii_payload(item) for item in payload)
    return payload


def contains_pii(text: str) -> bool:
    """Return True if redact_pii_text alters the input string."""
    return redact_pii_text(text) != text
