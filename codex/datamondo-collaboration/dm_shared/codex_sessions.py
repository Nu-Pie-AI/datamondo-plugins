"""Local registry of Codex conversations observed by the prompt hook.

Only opaque Codex session IDs and a short project-folder label are stored.
Prompt text and transcript contents are never read or recorded here.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .selection import data_dir


_STATE_NAME = "codex-sessions.json"
_MAX_SESSIONS = 50


def _load() -> list[dict[str, str]]:
    try:
        value = json.loads((data_dir() / _STATE_NAME).read_text(encoding="utf-8"))
        if not isinstance(value, list):
            return []
        return [
            {
                "session_id": row["session_id"],
                "project": row.get("project", "Codex"),
                "seen_at": row.get("seen_at", ""),
            }
            for row in value
            if isinstance(row, dict)
            and isinstance(row.get("session_id"), str)
            and row["session_id"]
        ][: _MAX_SESSIONS]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, KeyError, RuntimeError):
        return []


def list_codex_sessions() -> list[dict[str, str]]:
    """Return recent conversation references without reading Codex history."""
    return sorted(_load(), key=lambda row: row.get("seen_at", ""), reverse=True)


def record_codex_session(session_id: Any, cwd: Any = None) -> None:
    """Remember a conversation seen by a Codex hook, never its prompt content."""
    if not isinstance(session_id, str) or not session_id or len(session_id) > 256:
        return
    project = "Codex"
    if isinstance(cwd, str) and cwd:
        project = Path(cwd.rstrip("\\/")).name[:80] or "Codex"

    rows = _load()
    rows = [row for row in rows if row["session_id"] != session_id]
    rows.insert(0, {
        "session_id": session_id,
        "project": project,
        "seen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    _write(rows[:_MAX_SESSIONS])


def _write(rows: list[dict[str, str]]) -> None:
    path = data_dir() / _STATE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    fd, temporary = tempfile.mkstemp(prefix="codex-sessions-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(rows, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
