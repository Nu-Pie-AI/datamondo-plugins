"""Metadata-only registry of local Claude Code and Antigravity sessions."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .selection import data_dir

_FILE = "assistant-sessions.json"
_HOSTS = {"claude-code", "antigravity"}


def list_sessions(host: str) -> list[dict[str, str]]:
    if host not in _HOSTS:
        return []
    try:
        value = json.loads((data_dir() / _FILE).read_text(encoding="utf-8"))
        rows = value.get(host, []) if isinstance(value, dict) else []
        return sorted(
            [row for row in rows if isinstance(row, dict) and isinstance(row.get("session_id"), str)],
            key=lambda row: str(row.get("seen_at") or ""), reverse=True,
        )[:50]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError):
        return []


def record_session(host: str, session_id: Any, workspace: Any = None, title: Any = None) -> None:
    """Persist only host/session identifiers and safe workspace/title metadata."""
    if host not in _HOSTS or not isinstance(session_id, str) or not session_id or len(session_id) > 256:
        return
    label = Path(workspace.rstrip("\\/")).name[:80] if isinstance(workspace, str) and workspace else host
    safe_title = title[:120] if isinstance(title, str) else ""
    path = data_dir() / _FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            value = {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        value = {}
    rows = value.get(host, [])
    if not isinstance(rows, list):
        rows = []
    rows = [row for row in rows if isinstance(row, dict) and row.get("session_id") != session_id]
    rows.insert(0, {
        "session_id": session_id,
        "workspace": label or host,
        "title": safe_title,
        "seen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    value[host] = rows[:50]
    fd, temporary = tempfile.mkstemp(prefix="assistant-sessions-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, separators=(",", ":"))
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
