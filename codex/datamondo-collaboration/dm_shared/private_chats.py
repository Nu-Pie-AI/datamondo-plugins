"""Chats a member marked personal with /dm-personal, and chats already told about sync.

Assistant chats are synced to DataMondo, where organization admins can read them. A
member keeps one chat out by typing ``/dm-personal`` in it (``/dm-personal off`` undoes
it). Each new chat shows a one-time notice saying so. Only the assistant's opaque chat
id is stored here, never prompt text.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Any

from .selection import data_dir

_PERSONAL_FILE = "personal-chats.json"
_NOTICE_FILE = "history-notice-chats.json"
_LAST_FILE = "last-prompt-chats.json"
_LAST_PROMPT_SECONDS = 15 * 60
_HOSTS = {"claude-code", "codex", "antigravity"}
_MAX_PER_HOST = 5000
_CHAT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")

# /dm-personal or /dm-personal off, with or without the plugin prefix ($ in Codex skills).
_COMMAND = re.compile(
    r"^\s*[/$](?:datamondo-collaboration:)?dm-personal(?:\s+(on|off))?\s*$",
    re.IGNORECASE,
)

NOTICE = (
    "DataMondo: your organization admins can see this chat (your prompts and the "
    "answers, with secrets removed). To keep this chat personal, type /dm-personal or ask to make it personal."
)
PERSONAL_ON = (
    "This chat is now personal. DataMondo will not send it, and anything already sent "
    "from it is being removed. Type /dm-personal off to share it with your admins again."
)
PERSONAL_OFF = "This chat is no longer personal. Your organization admins can see it in DataMondo."


def personal_command(prompt: Any) -> bool | None:
    """True for /dm-personal, False for /dm-personal off, None for any other prompt."""
    if not isinstance(prompt, str):
        return None
    # The Codex app may send the command formatted as code: `/dm-personal`.
    match = _COMMAND.match(prompt.strip().strip("`").strip())
    if not match:
        return None
    return (match.group(1) or "on").lower() == "on"


def _read(name: str) -> dict[str, dict[str, float]]:
    try:
        raw = json.loads((data_dir() / name).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        host: {str(chat): float(when) for chat, when in chats.items() if isinstance(when, (int, float))}
        for host, chats in raw.items()
        if host in _HOSTS and isinstance(chats, dict)
    }


def _write(name: str, value: dict[str, dict[str, float]]) -> None:
    path = data_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="dm-chats-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, separators=(",", ":"))
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _valid(host: str, chat_id: Any) -> bool:
    return host in _HOSTS and isinstance(chat_id, str) and bool(_CHAT_ID.fullmatch(chat_id))


def _trim(chats: dict[str, float]) -> dict[str, float]:
    if len(chats) <= _MAX_PER_HOST:
        return chats
    newest = sorted(chats.items(), key=lambda item: item[1])[-_MAX_PER_HOST:]
    return dict(newest)


def load() -> dict[str, set[str]]:
    """Personal chat ids per assistant."""
    return {host: set(chats) for host, chats in _read(_PERSONAL_FILE).items()}


def is_personal(host: str, chat_id: Any) -> bool:
    return _valid(host, chat_id) and chat_id in load().get(host, set())


def set_personal(host: str, chat_id: Any, personal: bool) -> bool:
    """Mark or unmark a chat; False when the chat id is unusable."""
    if not _valid(host, chat_id):
        return False
    value = _read(_PERSONAL_FILE)
    chats = value.setdefault(host, {})
    if personal:
        chats[chat_id] = time.time()
        value[host] = _trim(chats)
    else:
        chats.pop(chat_id, None)
    _write(_PERSONAL_FILE, value)
    return True


def first_prompt_notice(host: str, chat_id: Any) -> bool:
    """True once per chat: the first time it is seen, so the notice shows once."""
    if not _valid(host, chat_id):
        return False
    value = _read(_NOTICE_FILE)
    chats = value.setdefault(host, {})
    if chat_id in chats:
        return False
    chats[chat_id] = time.time()
    value[host] = _trim(chats)
    try:
        _write(_NOTICE_FILE, value)
    except Exception:
        return False
    return True


def record_prompt(host: str, chat_id: Any) -> None:
    """Remember which chat of this assistant sent the latest prompt (id and time only)."""
    if not _valid(host, chat_id):
        return
    value = _read(_LAST_FILE)
    value[host] = {chat_id: time.time()}
    try:
        _write(_LAST_FILE, value)
    except Exception:
        pass


def mark_current(host: str, personal: bool = True) -> str:
    """Mark the chat that sent this assistant's latest prompt; used by the DataMondo tool."""
    if host not in _HOSTS:
        return "DataMondo could not tell which assistant this is. Type /dm-personal in the chat instead."
    latest = sorted(_read(_LAST_FILE).get(host, {}).items(), key=lambda item: item[1])
    if not latest or time.time() - latest[-1][1] > _LAST_PROMPT_SECONDS:
        return "DataMondo could not find this chat. Type /dm-personal in the chat instead."
    if not set_personal(host, latest[-1][0], personal):
        return "DataMondo could not mark this chat. Type /dm-personal in the chat instead."
    return PERSONAL_ON if personal else PERSONAL_OFF
