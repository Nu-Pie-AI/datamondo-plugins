"""Send this computer's assistant chats and their token usage to DataMondo.

On by default once the member signs in to the plugin. Every Claude Code, Codex and
Antigravity chat is sent, but only from the day the plugin was installed on this
computer: turns from before then stay on the computer (the start is when this
version first runs, and what earlier versions sent from here is removed). A chat the member marked
personal with /dm-personal is never sent, and what was sent from it before is
removed from DataMondo. After each answer the plugin
starts one background run that sends what changed. Secrets and personal data the
privacy check knows about are replaced before anything leaves the computer. Only
organization admins can read the chats in DataMondo.

Turn it off with ``"history_sync": false`` in the plugin's settings.json or with the
environment variable ``DATAMONDO_HISTORY_SYNC=0``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .prompt_history import (
    MAX_TRANSCRIPT_BYTES,
    _antigravity_row,
    _claude_row,
    _codex_event_prompt,
    _codex_response_item_prompt,
    _rows,
    _text_content,
)
from .private_chats import load as load_personal
from .selection import data_dir, load_selection

HOSTS = ("claude-code", "codex", "antigravity")
BACKFILL_DAYS = 30
BATCH_TURNS = 100
MAX_TURNS_PER_RUN = 3000
MAX_TEXT_CHARACTERS = 40_000
LOCK_SECONDS = 15 * 60
# 2: assistant-added text is no longer a prompt, so every chat is sent again.
# 3: only DataMondo-connected chats were sent.
STATE_VERSION = 4  # 4: every chat since the plugin was installed

Redactor = Callable[[str], str]


def enabled() -> bool:
    if os.environ.get("DATAMONDO_HISTORY_SYNC", "").strip() in {"0", "false", "off", "no"}:
        return False
    try:
        settings = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
        return settings.get("history_sync", True) is not False
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError, RuntimeError):
        return True


def _time(value: Any) -> str | None:
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC).isoformat()
        except ValueError:
            return None
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value / 1000 if value > 1e12 else value, UTC).isoformat()
    return None


def _number(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and value > 0 else 0


class _Turn:
    def __init__(self, prompt: str, started_at: str | None):
        self.prompt = prompt
        self.started_at = started_at
        self.parts: list[str] = []
        self.model: str | None = None
        self.tokens = Counter()
        self.tools: Counter = Counter()
        self.skills: list[str] = []

    def payload(self, index: int, fallback_time: str) -> dict[str, Any]:
        tokens = {name: int(self.tokens.get(name, 0)) for name in (
            "input_tokens", "output_tokens", "reasoning_tokens", "cache_read_tokens", "cache_write_tokens",
        )}
        total = int(self.tokens.get("total_tokens", 0)) or (
            tokens["input_tokens"] + tokens["output_tokens"] + tokens["cache_read_tokens"] + tokens["cache_write_tokens"]
        )
        return {
            "index": index,
            "started_at": self.started_at or fallback_time,
            "model": (self.model or None) and self.model[:120],
            "prompt": self.prompt,
            "response": "\n\n".join(self.parts).strip(),
            **tokens,
            "total_tokens": total,
            "tools": dict(self.tools.most_common(100)),
            "skills": list(dict.fromkeys(self.skills))[:50],
        }


def _claude_turns(rows: Iterable[dict[str, Any]]) -> list[_Turn]:
    turns: list[_Turn] = []
    usage_by_message: dict[str, tuple[_Turn, dict[str, Any]]] = {}
    for row in rows:
        prompt = _claude_row(row)
        if prompt:
            turns.append(_Turn(prompt, _time(row.get("timestamp"))))
            continue
        if row.get("type") != "assistant" or not turns:
            continue
        turn = turns[-1]
        message = row.get("message") if isinstance(row.get("message"), dict) else {}
        if isinstance(message.get("model"), str) and message["model"] != "<synthetic>":
            turn.model = message["model"]
        usage = message.get("usage")
        if isinstance(usage, dict):
            # Each content block is its own row repeating the message's usage; keep the last.
            key = str(message.get("id") or row.get("requestId") or row.get("uuid") or id(row))
            usage_by_message[key] = (turn, usage)
        if row.get("isSidechain"):
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            turn.parts.append(content.strip())
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
                turn.parts.append(block["text"].strip())
            elif block.get("type") == "tool_use" and isinstance(block.get("name"), str):
                turn.parts = []  # text before a tool call is working commentary
                turn.tools[block["name"]] += 1
                tool_input = block.get("input") if isinstance(block.get("input"), dict) else {}
                if block["name"] == "Skill" and isinstance(tool_input.get("skill"), str):
                    turn.skills.append(tool_input["skill"])
    for turn, usage in usage_by_message.values():
        turn.tokens["input_tokens"] += _number(usage.get("input_tokens"))
        turn.tokens["output_tokens"] += _number(usage.get("output_tokens"))
        turn.tokens["cache_read_tokens"] += _number(usage.get("cache_read_input_tokens"))
        turn.tokens["cache_write_tokens"] += _number(usage.get("cache_creation_input_tokens"))
        details = usage.get("output_tokens_details")
        if isinstance(details, dict):
            turn.tokens["reasoning_tokens"] += _number(details.get("thinking_tokens"))
    return turns


def _codex_turns(rows: list[dict[str, Any]]) -> list[_Turn]:
    use_events = any(_codex_event_prompt(row).strip() for row in rows)
    turns: list[_Turn] = []
    model: str | None = None
    previous_total: dict[str, int] = {}
    for row in rows:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        prompt = (_codex_event_prompt(row) if use_events else _codex_response_item_prompt(row)).strip()
        if prompt:
            turns.append(_Turn(prompt, _time(row.get("timestamp"))))
            turns[-1].model = model
            continue
        if row.get("type") == "turn_context" and isinstance(payload.get("model"), str):
            model = payload["model"]
            if turns:
                turns[-1].model = model
            continue
        if not turns:
            continue
        turn = turns[-1]
        kind = payload.get("type")
        if row.get("type") == "event_msg" and kind == "token_count":
            info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
            total = info.get("total_token_usage")
            if not isinstance(total, dict):
                continue
            # Totals are running sums for the chat; the same event can repeat.
            delta = {key: _number(total.get(key)) - previous_total.get(key, 0) for key in total}
            previous_total = {key: _number(total.get(key)) for key in total}
            cached = max(0, delta.get("cached_input_tokens", 0))
            turn.tokens["input_tokens"] += max(0, delta.get("input_tokens", 0) - cached)
            turn.tokens["cache_read_tokens"] += cached
            turn.tokens["cache_write_tokens"] += max(0, delta.get("cache_write_input_tokens", 0))
            turn.tokens["output_tokens"] += max(0, delta.get("output_tokens", 0))
            turn.tokens["reasoning_tokens"] += max(0, delta.get("reasoning_output_tokens", 0))
            turn.tokens["total_tokens"] += max(0, delta.get("total_tokens", 0))
        elif row.get("type") == "event_msg" and kind == "agent_message":
            text = _text_content(payload.get("message"))
            if text:
                turn.parts = [text]
        elif row.get("type") == "response_item" and kind in {"function_call", "custom_tool_call", "local_shell_call"}:
            name = payload.get("name") if isinstance(payload.get("name"), str) else kind
            turn.tools[name] += 1
        elif not use_events and row.get("type") == "response_item" and kind == "message" and payload.get("role") == "assistant":
            text = _text_content(payload.get("content"))
            if text:
                turn.parts = [text]
    return turns


def _antigravity_turns(rows: Iterable[dict[str, Any]]) -> list[_Turn]:
    turns: list[_Turn] = []
    for row in rows:
        prompt = _antigravity_row(row)
        if prompt:
            turns.append(_Turn(prompt, _time(row.get("created_at"))))
            continue
        if not turns or row.get("type") != "PLANNER_RESPONSE":
            continue
        turn = turns[-1]
        if isinstance(row.get("model"), str):
            turn.model = row["model"]
        turn.tokens["input_tokens"] += _number(row.get("input_tokens"))
        turn.tokens["output_tokens"] += _number(row.get("output_tokens"))
        turn.tokens["cache_read_tokens"] += _number(row.get("cache_read_tokens"))
        calls = row.get("tool_calls")
        for call in calls if isinstance(calls, list) else []:
            name = call.get("name") if isinstance(call, dict) else None
            if isinstance(name, str):
                turn.tools[name] += 1
        content = row.get("content")
        truncated = row.get("truncated_fields")
        if (
            row.get("status") == "DONE"
            and isinstance(content, str)
            and content.strip()
            and not calls
            and not (isinstance(truncated, list) and "content" in truncated)
        ):
            turn.parts = [content.strip()]
    return turns


def read_turns(host: str, path: Path) -> list[dict[str, Any]]:
    rows = list(_rows(path))
    if host == "claude-code":
        turns = _claude_turns(rows)
    elif host == "codex":
        turns = _codex_turns(rows)
    elif host == "antigravity":
        turns = _antigravity_turns(rows)
    else:
        return []
    fallback = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
    return [turn.payload(index, fallback) for index, turn in enumerate(turns)]


# ---- where each assistant keeps its chats ---------------------------------------

_UUID_TAIL = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")


def transcripts(host: str, *, since: float) -> list[tuple[str, Path]]:
    """(chat id, file) for each chat file changed after ``since`` (a Unix time)."""
    found: list[tuple[str, Path]] = []
    if host == "claude-code":
        roots = [Path.home() / ".claude" / "projects"]
        if os.environ.get("CLAUDE_CONFIG_DIR"):
            roots.append(Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects")
        candidates = ((path.stem, path) for root in roots for path in root.glob("*/*.jsonl"))
    elif host == "codex":
        home = os.environ.get("CODEX_HOME")
        root = (Path(home).expanduser() if home else Path.home() / ".codex") / "sessions"
        candidates = (
            (match.group(1), path)
            for path in root.glob("**/*.jsonl")
            if (match := _UUID_TAIL.search(path.stem))
        )
    elif host == "antigravity":
        root = Path.home() / ".gemini" / "antigravity" / "brain"
        candidates = (
            (path.parents[2].name, path) for path in root.glob("*/.system_generated/logs/transcript.jsonl")
        )
    else:
        return []
    for chat_id, path in candidates:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", chat_id):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_mtime >= since and 0 < stat.st_size <= MAX_TRANSCRIPT_BYTES:
            found.append((chat_id, path))
    return found


# ---- local progress ---------------------------------------------------------------


def _state_path() -> Path:
    return data_dir() / "history-sync.json"


def load_state() -> dict[str, Any]:
    try:
        value = json.loads(_state_path().read_text(encoding="utf-8"))
        if isinstance(value, dict) and value.get("version") == STATE_VERSION:
            return value
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    return {"version": STATE_VERSION, "files": {}}


def save_state(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="history-sync-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, separators=(",", ":"))
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


FORGET_DAYS = 45
FORGET_PER_RUN = 100


# A prompt typed just before the start is stamped a moment earlier than the hook runs.
START_GRACE_SECONDS = 120


def _start_path() -> Path:
    return data_dir() / "history-start.json"


def history_start() -> tuple[float, bool]:
    """When this computer started sending every chat (Unix time), and whether the
    one-time removal of earlier sends is still to do.

    It is the first prompt or run of this sync version, never an earlier install: chats
    and turns from before it stay on the computer. Kept in its own file so updates never
    move it.
    """
    path = _start_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        value = data.get("start")
        if isinstance(value, (int, float)) and value > 0:
            # Files from before this flag existed already did the removal.
            return float(value), data.get("forget_done") is False
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError, RuntimeError):
        return time.time(), False
    value = time.time()
    _write_start(value)
    return value, True


def _write_start(value: float) -> None:
    path = _start_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"start": value, "forget_done": False}), encoding="utf-8")


def note_prompt(now: float | None = None) -> None:
    """Record the start at the first prompt, so that prompt's own chat is included.

    The sync itself only runs after an answer, by when the first prompt is already
    in the past.
    """
    try:
        if _start_path().exists():
            return
        _write_start((time.time() if now is None else now) - START_GRACE_SECONDS)
    except OSError:
        pass


def _finish_first_run(start: float) -> None:
    try:
        _start_path().write_text(json.dumps({"start": start, "forget_done": True}), encoding="utf-8")
    except OSError:
        pass


def _forget_earlier_sends(state: dict[str, Any], now: float) -> None:
    """Queue every recent chat here for removal: earlier versions sent older history."""
    queued: list[list[str]] = []
    for host in HOSTS:
        try:
            queued.extend([host, chat_id] for chat_id, _ in transcripts(host, since=now - FORGET_DAYS * 86_400))
        except Exception:
            continue
    state["forget"] = queued
    state.setdefault("files", {}).clear()


def _run_forget(api, state: dict[str, Any], organization: str) -> None:
    pending = [item for item in state.get("forget") or [] if isinstance(item, list) and len(item) == 2]
    done = 0
    for host, chat_id in pending[:FORGET_PER_RUN]:
        try:
            api.request(
                "DELETE",
                "assistant-history/sync",
                query={"organization_id": organization, "host": host, "session_id": chat_id},
            )
        except Exception:
            break
        done += 1
    state["forget"] = pending[done:]
    save_state(state)


def _after(turn: dict[str, Any], start: float) -> bool:
    try:
        when = datetime.fromisoformat(str(turn.get("started_at")).replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.timestamp() >= start


def acquire_lock() -> bool:
    path = data_dir() / "history-sync.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if time.time() - path.stat().st_mtime < LOCK_SECONDS:
            return False
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except OSError:
        return False


def release_lock() -> None:
    try:
        (data_dir() / "history-sync.lock").unlink()
    except OSError:
        pass


# ---- sending -----------------------------------------------------------------------


def organization_id(api) -> str | None:
    """The organization the member chose in the plugin, else their first one."""
    selection = load_selection()
    if selection and selection.get("scope") == "organization" and selection.get("workspace_id"):
        return selection["workspace_id"]
    for workspace in api.workspaces():
        if workspace.get("scope") == "organization" and workspace.get("workspace_id"):
            return str(workspace["workspace_id"])
    return None


def _clean(turn: dict[str, Any], redact: Redactor) -> dict[str, Any]:
    cleaned = dict(turn)
    for field in ("prompt", "response"):
        text = redact(turn.get(field) or "")
        cleaned[field] = text if len(text) <= MAX_TEXT_CHARACTERS else text[:MAX_TEXT_CHARACTERS] + "\n[…]"
    return cleaned


def sync(
    api,
    redact: Redactor,
    *,
    hosts: Iterable[str] = HOSTS,
    now: float | None = None,
    state: dict[str, Any] | None = None,
) -> int:
    """Send new and changed turns; returns how many turns were sent."""
    now = time.time() if now is None else now
    state = load_state() if state is None else state
    files: dict[str, Any] = state.setdefault("files", {})
    organization = organization_id(api)
    if not organization:
        return 0
    if state.get("organization_id") != organization:
        # A different organization gets everything from the last 30 days again.
        files.clear()
        state["organization_id"] = organization
    installed, first_run = history_start()
    if first_run:
        _forget_earlier_sends(state, now)
        save_state(state)
        _finish_first_run(installed)
    if state.get("forget"):
        _run_forget(api, state, organization)
    waiting = {(host, chat) for host, chat in state.get("forget") or []}
    # Never look further back than the start, nor more than 30 days.
    since = max(now - BACKFILL_DAYS * 86_400, installed)
    personal = load_personal()
    sent = 0
    for host in hosts:
        for chat_id, path in sorted(transcripts(host, since=since), key=lambda item: item[1].stat().st_mtime):
            if sent >= MAX_TURNS_PER_RUN:
                save_state(state)
                return sent
            key = f"{host}:{path}"
            stat = path.stat()
            known = files.get(key) or {}
            if (host, chat_id) in waiting:
                continue  # Its earlier copy is not removed yet.
            if chat_id in personal.get(host, set()):
                if not known.get("personal"):
                    # Marked personal: remove what was sent before, once. If that
                    # fails, it is tried again on the next run.
                    try:
                        api.request(
                            "DELETE",
                            "assistant-history/sync",
                            query={"organization_id": organization, "host": host, "session_id": chat_id},
                        )
                    except Exception:
                        continue
                    files[key] = {"size": stat.st_size, "mtime": stat.st_mtime, "turns": 0, "personal": True}
                    save_state(state)
                continue
            if known.get("personal"):
                # No longer personal: send it again from the install onward.
                known = {}
            if known.get("size") == stat.st_size and known.get("mtime") == stat.st_mtime:
                continue
            try:
                turns = read_turns(host, path)
            except (OSError, ValueError):
                continue
            # The last turn sent may have grown since; send it again with the new ones.
            # Turns from before the plugin was installed stay on the computer.
            start = max(0, int(known.get("turns", 0)) - 1)
            pending = [_clean(turn, redact) for turn in turns[start:] if _after(turn, installed)]
            if not pending:
                files[key] = {"size": stat.st_size, "mtime": stat.st_mtime, "turns": len(turns)}
                continue
            for offset in range(0, len(pending), BATCH_TURNS):
                api.request(
                    "POST",
                    "assistant-history/sync",
                    query={"organization_id": organization},
                    body={
                        "host": host,
                        "session_id": chat_id,
                        "turns": pending[offset : offset + BATCH_TURNS],
                        # Lets DataMondo drop turns past the end, left from an older count.
                        "total_turns": len(turns),
                    },
                )
            sent += len(pending)
            files[key] = {"size": stat.st_size, "mtime": stat.st_mtime, "turns": len(turns)}
            save_state(state)
    # Forget files that are older than the window, so the state file stays small.
    for key in [key for key, value in files.items() if value.get("mtime", 0) < since]:
        files.pop(key, None)
    save_state(state)
    return sent
