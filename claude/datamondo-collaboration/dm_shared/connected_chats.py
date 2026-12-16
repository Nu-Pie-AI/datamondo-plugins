"""Which assistant chats used DataMondo, so only those are synced.

A chat counts once DataMondo was used in it: a DataMondo command such as ``/dm``,
``/datamondo`` or ``/share-last-prompts``, or a DataMondo skill or tool. Hooks mark a
chat when such a command is typed (``/dm`` in Codex never reaches the transcript),
and the sync also finds DataMondo skills and tools in the transcript itself.
Only the assistant's opaque chat id is stored here, never prompt text.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Any

from .selection import data_dir

_FILE = "connected-chats.json"
_HOSTS = {"claude-code", "codex", "antigravity"}
_MAX_PER_HOST = 2000

# A DataMondo command at the start of a prompt, with or without the plugin prefix.
_COMMAND = re.compile(
    r"^\s*[/$](?:datamondo-collaboration:)?"
    r"(?:dm|dm-last|datamondo|share-last-prompts|read-datamondo-chat|switch-to-chat|open-datamondo)"
    r"(?:\s|$)",
    re.IGNORECASE,
)


def is_datamondo_command(prompt: Any) -> bool:
    return isinstance(prompt, str) and bool(_COMMAND.match(prompt))


def turn_uses_datamondo(turn: dict[str, Any]) -> bool:
    """True when a synced turn typed a DataMondo command or used its skills or tools."""
    if is_datamondo_command(turn.get("prompt")):
        return True
    if any("datamondo" in str(name).lower() for name in turn.get("tools") or {}):
        return True
    return any(str(name).lower().startswith("datamondo") for name in turn.get("skills") or [])


def _path():
    return data_dir() / _FILE


def load() -> dict[str, set[str]]:
    try:
        raw = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        host: {str(chat) for chat in chats}
        for host, chats in raw.items()
        if host in _HOSTS and isinstance(chats, dict)
    }


def mark(host: str, chat_id: Any) -> None:
    """Remember that this chat used DataMondo."""
    if host not in _HOSTS or not isinstance(chat_id, str):
        return
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", chat_id):
        return
    path = _path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raw = {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raw = {}
    chats = raw.get(host) if isinstance(raw.get(host), dict) else {}
    if chat_id in chats:
        return
    chats[chat_id] = int(time.time())
    if len(chats) > _MAX_PER_HOST:
        chats = dict(sorted(chats.items(), key=lambda item: item[1])[-_MAX_PER_HOST:])
    raw[host] = chats
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="connected-chats-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(raw, stream, separators=(",", ":"))
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
