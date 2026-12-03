"""Opt-in, prompt-bound delivery of new shared-chat messages into Codex context."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .api import DataMondoApi
from .selection import data_dir, load_selection


_STATE_NAME = "codex-reply-sync.json"


def load_reply_sync_state() -> dict[str, Any]:
    try:
        value = json.loads((data_dir() / _STATE_NAME).read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Invalid reply-sync state")
        return {
            "enabled": value.get("enabled") is True,
            "chat_id": value.get("chat_id") if isinstance(value.get("chat_id"), str) else None,
            "last_message_id": value.get("last_message_id") if isinstance(value.get("last_message_id"), str) else None,
            "codex_session_id": value.get("codex_session_id") if isinstance(value.get("codex_session_id"), str) else None,
        }
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError):
        return {"enabled": False, "chat_id": None, "last_message_id": None, "codex_session_id": None}


def _save_state(state: dict[str, Any]) -> None:
    path = data_dir() / _STATE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    fd, temporary = tempfile.mkstemp(prefix="codex-reply-sync-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, separators=(",", ":"))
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


def enable_reply_sync(
    chat_id: str,
    last_message_id: str | None,
    codex_session_id: str | None = None,
) -> None:
    """Enable sync and baseline at the latest message already visible to the user."""
    if not chat_id:
        raise ValueError("Select a DataMondo chat before enabling reply sync")
    previous = load_reply_sync_state()
    target = codex_session_id or previous.get("codex_session_id")
    _save_state({
        "enabled": True,
        "chat_id": chat_id,
        "last_message_id": last_message_id or "",
        "codex_session_id": target,
    })


def select_codex_session(codex_session_id: str | None) -> None:
    """Select which Codex conversation may receive opted-in new chat replies."""
    previous = load_reply_sync_state()
    _save_state({
        **previous,
        "enabled": previous["enabled"],
        "codex_session_id": codex_session_id or None,
    })


def disable_reply_sync() -> None:
    previous = load_reply_sync_state()
    _save_state({**previous, "enabled": False})


def baseline_reply_sync(chat_id: str, rows: list[dict[str, Any]]) -> None:
    """Move an enabled sync cursor to the history visible after a chat switch."""
    if load_reply_sync_state()["enabled"]:
        _baseline(chat_id, rows)


def _baseline(chat_id: str, rows: list[dict[str, Any]]) -> None:
    latest_id = str(rows[-1].get("id")) if rows and rows[-1].get("id") else ""
    previous = load_reply_sync_state()
    _save_state({
        "enabled": True,
        "chat_id": chat_id,
        "last_message_id": latest_id,
        "codex_session_id": previous.get("codex_session_id"),
    })


def collect_new_messages(codex_session_id: str | None = None) -> list[dict[str, str]]:
    """Return new authorized messages only; never accepts or sends prompt text."""
    state = load_reply_sync_state()
    if (
        not state["enabled"]
        or not state.get("codex_session_id")
        or not codex_session_id
        or state.get("codex_session_id") != codex_session_id
    ):
        return []

    selection = load_selection()
    if not selection or not selection.get("chat_id") or not selection.get("workspace_id"):
        return []

    chat_id = str(selection["chat_id"])
    api = DataMondoApi()
    profile = api.session()
    # These locally selected IDs are only context hints. The existing messages
    # endpoint rechecks the bearer, workspace/team context, membership, and chat access.
    workspace = {
        "scope": selection.get("scope"),
        "workspace_id": selection.get("workspace_id"),
    }
    rows = api.messages(workspace, chat_id, selection.get("team_id") or None)

    if state.get("chat_id") != chat_id or state.get("last_message_id") is None:
        _baseline(chat_id, rows)
        return []

    cursor = state["last_message_id"]
    cursor_index = next(
        (index for index, row in enumerate(rows) if str(row.get("id") or "") == cursor),
        None,
    ) if cursor else -1
    if cursor_index is None:
        # The cursor may have fallen outside the API's 100-message window. Start
        # from the latest visible message instead of replaying old chat history.
        _baseline(chat_id, rows)
        return []

    new_rows = rows[cursor_index + 1 :]
    if rows:
        _save_state({
            "enabled": True,
            "chat_id": chat_id,
            "last_message_id": str(rows[-1].get("id") or "") or None,
            "codex_session_id": state.get("codex_session_id"),
        })

    user_id = str(profile.get("userId") or "")
    result: list[dict[str, str]] = []
    for row in new_rows:
        role = str(row.get("role") or "").casefold()
        if role not in {"user", "assistant"}:
            continue
        author = row.get("author") or {}
        if role == "user":
            author_id = str(author.get("user_id") or row.get("author_user_id") or "")
            if user_id and author_id == user_id:
                continue
        content = row.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        result.append(
            {
                "author_name": (
                    str(author.get("display_name") or "Teammate").strip()[:120]
                    if role == "user"
                    else "DataMondo assistant"
                ),
                "content": content,
                "created_at": str(row.get("created_at") or "")[:40],
            }
        )
    return result
