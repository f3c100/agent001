"""SQLite-backed cross-session MemoryService and SessionService factories."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from google.adk.memory.base_memory_service import BaseMemoryService, SearchMemoryResponse
from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.memory.memory_entry import MemoryEntry
from google.adk.sessions.base_session_service import BaseSessionService
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.adk.sessions.session import Session
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from travel_concierge.config import Settings
from travel_concierge.observability.pii import redact_pii_payload, redact_pii_text

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 2}


class SqliteMemoryService(BaseMemoryService):
    """Persistent SQLite implementation of ADK's BaseMemoryService.

    Stores deduplicated conversation insights and explicit user travel preferences
    across sessions, and retrieves top-k relevant MemoryEntry objects by token overlap.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    app_name TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    author TEXT NOT NULL,
                    text_content TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_memories_app_user
                ON memories (app_name, user_id)
                """
            )

    def _upsert_entry(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str,
        author: str,
        text: str,
        metadata: dict[str, object],
        timestamp: str,
    ) -> None:
        cleaned = redact_pii_text(" ".join(text.split()).strip())
        if not cleaned:
            return
        safe_metadata = redact_pii_payload(metadata)
        fingerprint = hashlib.sha256(
            f"{app_name}|{user_id}|{author}|{cleaned}".encode()
        ).hexdigest()[:24]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO memories (
                    memory_id, app_name, user_id, session_id,
                    author, text_content, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fingerprint,
                    app_name,
                    user_id,
                    session_id,
                    author,
                    cleaned,
                    json.dumps(safe_metadata, sort_keys=True),
                    timestamp,
                ),
            )

    async def add_session_to_memory(self, session: Session) -> None:
        """Consolidate session events and structured user preferences into SQLite."""
        now_iso = datetime.now(UTC).isoformat()

        # 1. Persist explicit user-scoped travel preferences as high-signal memory entries.
        prefs = session.state.get("user:travel_preferences", {})
        if isinstance(prefs, dict) and prefs:
            pref_summary = "Saved traveler preferences: " + ", ".join(
                f"{k}={v}" for k, v in sorted(prefs.items())
            )
            self._upsert_entry(
                app_name=session.app_name,
                user_id=session.user_id,
                session_id=session.id,
                author="preference_profile",
                text=pref_summary,
                metadata={"kind": "travel_preferences", "preferences": prefs},
                timestamp=now_iso,
            )

        # 2. Persist meaningful user and final assistant text events.
        for event in session.events:
            if not event.content or not event.content.parts:
                continue
            text_parts = [p.text for p in event.content.parts if getattr(p, "text", None)]
            if not text_parts:
                continue
            combined = " ".join(text_parts).strip()
            if len(combined) < 8:
                continue
            self._upsert_entry(
                app_name=session.app_name,
                user_id=session.user_id,
                session_id=session.id,
                author=event.author or "user",
                text=combined[:1500],
                metadata={"kind": "event", "event_id": event.id},
                timestamp=now_iso,
            )

    async def search_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
    ) -> SearchMemoryResponse:
        """Retrieve relevant long-term memory entries ranked by lexical overlap + priority."""
        query_tokens = _tokenize(query)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT memory_id, author, text_content, metadata_json, created_at
                FROM memories
                WHERE app_name = ? AND user_id = ?
                ORDER BY created_at DESC
                LIMIT 200
                """,
                (app_name, user_id),
            ).fetchall()

        scored: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            doc_tokens = _tokenize(row["text_content"])
            overlap = len(query_tokens & doc_tokens) if query_tokens else 1
            is_profile = row["author"] == "preference_profile"
            # Always surface saved preference profiles alongside lexically relevant memories.
            if overlap > 0 or is_profile:
                score = float(overlap) + (2.5 if is_profile else 0.0)
                scored.append((score, row))

        scored.sort(key=lambda item: (-item[0], item[1]["created_at"]), reverse=False)
        top_rows = [row for _, row in scored[:8]]

        entries = [
            MemoryEntry(
                id=row["memory_id"],
                author=row["author"],
                timestamp=row["created_at"],
                custom_metadata=json.loads(row["metadata_json"]),
                content=types.Content(
                    role="user" if row["author"] == "user" else "model",
                    parts=[types.Part.from_text(text=row["text_content"])],
                ),
            )
            for row in top_rows
        ]
        return SearchMemoryResponse(memories=entries)


def create_session_service(settings: Settings) -> BaseSessionService:
    """Create the configured ADK SessionService (SQLite or in-memory)."""
    if settings.session_backend == "memory":
        return InMemorySessionService()
    db_path = Path(settings.session_db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSessionService(db_path=str(db_path))


def create_memory_service(settings: Settings) -> BaseMemoryService:
    """Create the configured ADK MemoryService (SQLite or in-memory)."""
    if settings.memory_backend == "memory":
        return InMemoryMemoryService()
    return SqliteMemoryService(db_path=settings.memory_db_path)
