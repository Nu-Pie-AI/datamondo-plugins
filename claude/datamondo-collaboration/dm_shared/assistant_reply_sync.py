"""Opt-in reply sync for local Claude Code and Antigravity conversations."""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .api import DataMondoApi
from .selection import data_dir, load_selection

_FILE = "assistant-reply-sync.json"
_HOSTS = {"claude-code", "antigravity"}


def _state() -> dict[str, Any]:
    try:
        value = json.loads((data_dir() / _FILE).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError):
        return {}


def load_host_state(host: str) -> dict[str, Any]:
    value = _state().get(host, {}) if host in _HOSTS else {}
    if not isinstance(value, dict):
        value = {}
    return {
        "enabled": value.get("enabled") is True,
        "chat_id": value.get("chat_id") if isinstance(value.get("chat_id"), str) else None,
        "last_message_id": value.get("last_message_id") if isinstance(value.get("last_message_id"), str) else None,
        "session_id": value.get("session_id") if isinstance(value.get("session_id"), str) else None,
    }


def _save_host(host: str, state: dict[str, Any]) -> None:
    if host not in _HOSTS:
        raise ValueError("Unsupported assistant host")
    path = data_dir() / _FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    value = _state()
    value[host] = state
    fd, temporary = tempfile.mkstemp(prefix="assistant-reply-sync-", suffix=".tmp", dir=path.parent)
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


def configure(host: str, chat_id: str, last_message_id: str | None, session_id: str, enabled: bool = True) -> None:
    if not chat_id or not session_id:
        raise ValueError("Choose a DataMondo chat and an assistant conversation first")
    _save_host(host, {
        "enabled": enabled,
        "chat_id": chat_id,
        "last_message_id": last_message_id or "",
        "session_id": session_id,
    })


def select_session(host: str, session_id: str | None) -> None:
    state = load_host_state(host)
    state["session_id"] = session_id or None
    if not session_id:
        state["enabled"] = False
    _save_host(host, state)


def set_enabled(host: str, enabled: bool) -> None:
    state = load_host_state(host)
    state["enabled"] = bool(enabled)
    _save_host(host, state)


def baseline(host: str, chat_id: str, rows: list[dict[str, Any]]) -> None:
    state = load_host_state(host)
    if state["enabled"]:
        state.update(chat_id=chat_id, last_message_id=str(rows[-1].get("id") or "") if rows else "")
        _save_host(host, state)


@contextmanager
def sync_lock(host: str):
    """Serialize each host's pre-invocation read/confirm/cursor commit across processes."""
    if host not in _HOSTS:
        raise ValueError("Unsupported assistant host")
    path = data_dir() / f"{host}-reply-sync.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            if stream.read(1) == b"":
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()


def collect_new_messages(host: str, session_id: str | None) -> tuple[list[dict[str, str]], str | None, str | None]:
    state = load_host_state(host)
    if not state["enabled"] or not session_id or state["session_id"] != session_id:
        return [], None, None
    selection = load_selection()
    if not selection or not selection.get("chat_id") or not selection.get("workspace_id"):
        return [], None, None
    chat_id = str(selection["chat_id"])
    api = DataMondoApi()
    profile = api.session()
    workspace = {"scope": selection.get("scope"), "workspace_id": selection.get("workspace_id")}
    rows = api.messages(workspace, chat_id, selection.get("team_id") or None)
    if state["chat_id"] != chat_id or state["last_message_id"] is None:
        return [], str(rows[-1].get("id") or "") if rows else "", chat_id
    cursor = state["last_message_id"]
    cursor_index = next((i for i, row in enumerate(rows) if str(row.get("id") or "") == cursor), None) if cursor else -1
    if cursor_index is None:
        return [], str(rows[-1].get("id") or "") if rows else ""
    user_id = str(profile.get("userId") or "")
    result: list[dict[str, str]] = []
    for row in rows[cursor_index + 1:]:
        role = str(row.get("role") or "").casefold()
        if role not in {"user", "assistant"}:
            continue
        author = row.get("author") or {}
        author_id = str(author.get("user_id") or row.get("author_user_id") or "")
        if role == "user" and user_id and author_id == user_id:
            continue
        content = row.get("content")
        if isinstance(content, str) and content.strip():
            result.append({
                "author_name": str(author.get("display_name") or "Teammate").strip()[:120] if role == "user" else "DataMondo assistant",
                "content": content,
                "created_at": str(row.get("created_at") or "")[:40],
            })
    return result, str(rows[-1].get("id") or "") if rows else cursor, chat_id


def commit_cursor(host: str, chat_id: str, cursor: str | None) -> None:
    state = load_host_state(host)
    if state["enabled"] and state["chat_id"] == chat_id and cursor is not None:
        state["last_message_id"] = cursor
        _save_host(host, state)
