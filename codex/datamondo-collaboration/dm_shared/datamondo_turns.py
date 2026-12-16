"""One-shot local markers for explicitly routed Codex turns.

Only opaque host identifiers and the selected DataMondo chat ID are stored.
Prompt and assistant response text are never written to disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from .selection import data_dir, load_selection


def _marker_path(session_id: str, turn_id: str) -> Path:
    digest = hashlib.sha256(f"{session_id}\0{turn_id}".encode("utf-8")).hexdigest()
    return data_dir() / "codex-datamondo-turns" / f"{digest}.json"


def begin_turn(session_id: str, turn_id: str, chat_id: str) -> None:
    """Record a one-shot route after validating the currently selected chat."""
    if not session_id or not turn_id or not chat_id:
        raise ValueError("Codex did not provide a session and turn identifier")
    selection = load_selection()
    if not selection or str(selection.get("chat_id") or "") != chat_id:
        raise ValueError("The selected DataMondo chat changed. Select it again and retry.")

    path = _marker_path(session_id, turn_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    fd, temporary = tempfile.mkstemp(prefix="datamondo-turn-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"chat_id": chat_id}, stream, separators=(",", ":"))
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


def claim_turn(session_id: str, turn_id: str) -> str | None:
    """Atomically consume a marker so repeated Stop hooks cannot double-post."""
    if not session_id or not turn_id:
        return None
    path = _marker_path(session_id, turn_id)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        chat_id = value.get("chat_id") if isinstance(value, dict) else None
        if not isinstance(chat_id, str) or not chat_id:
            path.unlink(missing_ok=True)
            return None
        # Rename before sending: the same turn can never be delivered twice if
        # Codex invokes Stop again after a continuation or a retry.
        claimed = path.with_suffix(".claimed")
        os.replace(path, claimed)
        try:
            return chat_id
        finally:
            claimed.unlink(missing_ok=True)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None

