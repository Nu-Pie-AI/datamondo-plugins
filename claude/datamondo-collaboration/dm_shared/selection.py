"""Non-secret active chat selection shared by the local assistant integrations."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def data_dir() -> Path:
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA")
        if not root:
            raise RuntimeError("Windows LOCALAPPDATA is unavailable")
        return Path(root) / "DataMondo" / "coding-assistants"
    if sys_platform() == "darwin":
        return Path.home() / "Library" / "Application Support" / "DataMondo" / "coding-assistants"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "datamondo-coding-assistants"


def sys_platform() -> str:
    import sys

    return sys.platform


def load_selection() -> dict[str, Any] | None:
    path = data_dir() / "active-chat.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict) and all(
            isinstance(value.get(key), str) for key in ("workspace_id", "chat_id", "title")
        ):
            return value
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return None


def save_selection(workspace: dict[str, Any], chat: dict[str, Any]) -> None:
    path = data_dir() / "active-chat.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys_platform() != "win32":
        path.parent.chmod(0o700)
    value = {
        "workspace_id": str(workspace.get("workspace_id", "")),
        "scope": str(workspace.get("scope", "")),
        "organization_id": str(workspace.get("clerk_organization_id") or ""),
        "chat_id": str(chat.get("id", "")),
        "title": str(chat.get("title", ""))[:200],
        "team_id": str(chat.get("team_id") or ""),
        "project_id": str(chat.get("project_id") or ""),
    }
    fd, temporary = tempfile.mkstemp(prefix="active-chat-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        if sys_platform() != "win32":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def clear_selection() -> None:
    try:
        (data_dir() / "active-chat.json").unlink()
    except FileNotFoundError:
        pass


def workspace_from_selection(value: dict[str, Any], workspaces: list[dict[str, Any]]):
    for workspace in workspaces:
        if str(workspace.get("workspace_id")) == value.get("workspace_id"):
            return workspace
    return None
