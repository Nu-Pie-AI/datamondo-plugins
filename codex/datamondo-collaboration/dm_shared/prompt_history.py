"""Read an explicitly requested number of prompt/response exchanges from a local assistant transcript.

Only text the user typed and the assistant's final visible answer for that prompt
are read. Thinking, tool calls, tool output, injected context and other
conversations are never included.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


MAX_PROMPTS = 20
MAX_TRANSCRIPT_BYTES = 50 * 1024 * 1024
MAX_SHARED_CHARACTERS = 90_000
# One long answer should not crowd out the others or hit the total limit.
MAX_RESPONSE_CHARACTERS = 6_000


def requested_count(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d{1,3})\s*", value)
    if not match:
        return None
    count = int(match.group(1))
    return count if 1 <= count <= MAX_PROMPTS else None


def _text_content(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list):
        return ""
    parts = []
    for block in value:
        if not isinstance(block, dict):
            continue
        if block.get("type") not in {"text", "input_text", "output_text"}:
            continue
        text = block.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n".join(parts)


def _safe_file(value: Any) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        path = Path(value).expanduser().resolve(strict=True)
        if not path.is_file() or path.stat().st_size > MAX_TRANSCRIPT_BYTES:
            return None
        return path
    except (OSError, RuntimeError, ValueError):
        return None


def _under(path: Path, roots: list[Path]) -> bool:
    for root in roots:
        try:
            if path.is_relative_to(root.resolve()):
                return True
        except (OSError, RuntimeError, ValueError):
            continue
    return False


def _claude_transcript(event: dict[str, Any]) -> Path | None:
    session_id = event.get("session_id")
    if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session_id):
        return None
    roots = [Path.home() / ".claude" / "projects"]
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    if configured:
        roots.append(Path(configured) / "projects")
    candidate = _safe_file(event.get("transcript_path"))
    if candidate is not None and candidate.name == f"{session_id}.jsonl" and _under(candidate, roots):
        return candidate
    # Expansion hooks do not always include transcript_path. Resolve only the
    # file with this exact session ID under Claude's own projects directory.
    for root in roots:
        try:
            for match in root.resolve().glob(f"**/{session_id}.jsonl"):
                candidate = _safe_file(str(match))
                if candidate is not None and _under(candidate, roots):
                    return candidate
        except (OSError, RuntimeError, ValueError):
            continue
    return None


_CLAUDE_COMMAND = re.compile(r"<command-name>\s*(/?[^<\s]+)\s*</command-name>", re.DOTALL)
_CLAUDE_COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)


# Text the assistant app adds to the chat as if the user wrote it.
_ADDED_BY_ASSISTANT = (
    "This session is being continued from a previous conversation",
    "[Request interrupted by user",
    "<system-reminder>",
    "<task-notification>",
    "<turn_aborted>",
)


def added_by_assistant(text: str) -> bool:
    return text.lstrip().startswith(_ADDED_BY_ASSISTANT)


def _claude_row(row: dict[str, Any]) -> str:
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary"):
        return ""
    message = row.get("message")
    if not isinstance(message, dict) or message.get("role") not in {None, "user"}:
        return ""
    text = _text_content(message.get("content"))
    # Local command output and caveats are written by Claude Code, not the user.
    if text.startswith(("<local-command-stdout>", "<local-command-stderr>", "<local-command-caveat>")):
        return ""
    if added_by_assistant(text):
        return ""
    # Slash commands are stored as tags; keep only what the user typed.
    command = _CLAUDE_COMMAND.search(text)
    if command:
        args = _CLAUDE_COMMAND_ARGS.search(text)
        name = "/" + command.group(1).lstrip("/")
        return f"{name} {args.group(1).strip()}".strip() if args else name
    return text


def _codex_transcript(session_id: Any) -> Path | None:
    if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session_id):
        return None
    codex_home = os.environ.get("CODEX_HOME")
    root = (Path(codex_home).expanduser() if codex_home else Path.home() / ".codex") / "sessions"
    try:
        for match in root.resolve().glob(f"**/*{session_id}.jsonl"):
            candidate = _safe_file(str(match))
            if candidate is not None and _under(candidate, [root]):
                return candidate
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def _codex_event_prompt(row: dict[str, Any]) -> str:
    payload = row.get("payload")
    if not isinstance(payload, dict):
        return ""
    if row.get("type") == "event_msg" and payload.get("type") in {"user_message", "user_prompt"}:
        text = _text_content(payload.get("message") or payload.get("text"))
        return "" if added_by_assistant(text) else text
    return ""


# Codex records injected context as user-role items; none of it was typed by the user.
_CODEX_INJECTED_PREFIXES = (
    "<environment_context>",
    "<user_instructions>",
    "<user_shell_command>",
    "# AGENTS.md instructions",
)


def _codex_response_item_prompt(row: dict[str, Any]) -> str:
    payload = row.get("payload")
    if isinstance(payload, dict) and row.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
        text = _text_content(payload.get("content"))
        return "" if text.startswith(_CODEX_INJECTED_PREFIXES) or added_by_assistant(text) else text
    return ""


def _claude_steps(row: dict[str, Any]):
    prompt = _claude_row(row)
    if prompt:
        yield "prompt", prompt
        return
    if row.get("type") != "assistant" or row.get("isSidechain") or row.get("isMeta"):
        return
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str) and content.strip():
        yield "text", content.strip()
        return
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
            yield "text", block["text"].strip()
        elif block.get("type") == "tool_use":
            # Text before a tool call is working commentary, not the answer.
            yield "reset", ""


def _codex_event_steps(row: dict[str, Any]):
    prompt = _codex_event_prompt(row).strip()
    if prompt:
        yield "prompt", prompt
        return
    payload = row.get("payload")
    if row.get("type") == "event_msg" and isinstance(payload, dict) and payload.get("type") == "agent_message":
        text = _text_content(payload.get("message"))
        if text:
            yield "final", text  # the last agent message of a turn is its answer


def _codex_item_steps(row: dict[str, Any]):
    prompt = _codex_response_item_prompt(row).strip()
    if prompt:
        yield "prompt", prompt
        return
    payload = row.get("payload")
    if (
        row.get("type") == "response_item"
        and isinstance(payload, dict)
        and payload.get("type") == "message"
        and payload.get("role") == "assistant"
    ):
        text = _text_content(payload.get("content"))
        if text:
            yield "final", text


def _antigravity_steps(row: dict[str, Any]):
    prompt = _antigravity_row(row)
    if prompt:
        yield "prompt", prompt
        return
    if (
        row.get("type") == "PLANNER_RESPONSE"
        and row.get("source") == "MODEL"
        and row.get("status") == "DONE"
        and isinstance(row.get("content"), str)
        and row["content"].strip()
    ):
        truncated = row.get("truncated_fields")
        calls = row.get("tool_calls")
        if (isinstance(truncated, list) and "content" in truncated) or (isinstance(calls, list) and calls):
            yield "reset", ""  # a planning step or cut-off text, not the final answer
        else:
            yield "final", row["content"].strip()


def _rows(path: Path):
    if path.stat().st_size > MAX_TRANSCRIPT_BYTES:
        raise ValueError("The current conversation transcript is too large to read safely")
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(row, dict):
                yield row


def _exchanges(rows, step_reader) -> list[dict[str, str]]:
    """Group a transcript into user prompts, each with its final visible answer."""
    exchanges: list[dict[str, str]] = []
    current: dict[str, Any] | None = None

    def close() -> None:
        if current is not None:
            exchanges.append({"prompt": current["prompt"], "response": "\n\n".join(current["parts"]).strip()})

    for row in rows:
        for kind, text in step_reader(row):
            if kind == "prompt":
                close()
                current = {"prompt": text, "parts": []}
            elif current is None:
                continue
            elif kind == "text":
                current["parts"].append(text)
            elif kind == "final":
                current["parts"] = [text]
            elif kind == "reset":
                current["parts"] = []
    close()
    return exchanges


def _read_codex_exchanges(path: Path) -> list[dict[str, str]]:
    """Prefer canonical event messages; use response items as a fallback format."""
    rows = list(_rows(path))
    return _exchanges(rows, _codex_event_steps) or _exchanges(rows, _codex_item_steps)


def _antigravity_transcript(event: dict[str, Any]) -> Path | None:
    conversation_id = event.get("conversationId")
    if not isinstance(conversation_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", conversation_id):
        return None
    candidate = _safe_file(event.get("transcriptPath"))
    if candidate is None or candidate.name != "transcript.jsonl":
        return None
    root = Path.home() / ".gemini" / "antigravity" / "brain"
    if (
        not _under(candidate, [root])
        or ".system_generated" not in candidate.parts
        or "logs" not in candidate.parts
        or len(candidate.parents) < 4
        or candidate.parents[2].name != conversation_id
    ):
        return None
    return candidate


def _antigravity_row(row: dict[str, Any]) -> str:
    if row.get("type") != "USER_INPUT" or not isinstance(row.get("content"), str):
        return ""
    text = row["content"].strip()
    wrapped = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, re.DOTALL)
    return wrapped.group(1).strip() if wrapped else text


def read_exchanges(host: str, event: dict[str, Any]) -> list[dict[str, str]]:
    """Read user prompts and their final answers from the current host conversation."""
    if host == "codex":
        path = _codex_transcript(event.get("session_id"))
        return _read_codex_exchanges(path) if path is not None else []
    if host in {"claude", "claude-code", "claude-expansion"}:
        path, steps = _claude_transcript(event), _claude_steps
    elif host == "antigravity":
        path, steps = _antigravity_transcript(event), _antigravity_steps
    else:
        return []
    return _exchanges(_rows(path), steps) if path is not None else []


def read_prompts(host: str, event: dict[str, Any]) -> list[str]:
    """User-authored prompt text only, oldest first."""
    return [exchange["prompt"] for exchange in read_exchanges(host, event)]


_INVOCATION = re.compile(
    r"^\s*/(?:dm-last|(?:datamondo-collaboration:)?share-last-prompts)(?:\s+\d+)?\s*$",
    re.IGNORECASE,
)


def _shorten(text: str) -> str:
    if len(text) <= MAX_RESPONSE_CHARACTERS:
        return text
    return text[:MAX_RESPONSE_CHARACTERS].rstrip() + "\n\n_(response shortened)_"


def format_exchanges(
    host: str, exchanges: list[dict[str, str]], count: int, current_prompt: str = ""
) -> tuple[str, int]:
    """Format the last `count` exchanges as one Markdown chat message; returns (text, count)."""
    selected = [
        item for item in exchanges
        if isinstance(item, dict) and isinstance(item.get("prompt"), str) and item["prompt"].strip()
        and not _INVOCATION.fullmatch(item["prompt"])
    ]
    if selected and current_prompt.strip() and selected[-1]["prompt"].strip() == current_prompt.strip():
        selected.pop()
    selected = selected[-count:]
    if not selected:
        raise ValueError("No earlier user prompts were found in this conversation")
    host_label = {"codex": "Codex", "claude": "Claude Code", "antigravity": "Antigravity"}.get(host, host)
    # Blank lines between parts: the DataMondo chat renders Markdown, where a
    # single newline does not start a new line.
    parts = [f"**Recent {host_label} prompts and responses** (oldest to newest)"]
    for index, item in enumerate(selected, 1):
        response = (item.get("response") or "").strip()
        parts.append(f"---\n\n**Prompt {index}**\n\n{item['prompt'].strip()}")
        parts.append(f"**Response {index}**\n\n{_shorten(response) if response else '_(no response)_'}")
    result = "\n\n".join(parts)
    if len(result) > MAX_SHARED_CHARACTERS:
        raise ValueError("Those prompts and responses are too long to share together. Choose a smaller number.")
    return result, len(selected)
