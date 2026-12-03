"""Read saved Codex conversation labels from the local Codex app-server.

The request uses ``thread/list`` with ``useStateDbOnly`` so Codex returns only
indexed metadata and does not scan transcript files to repair the listing.
No thread content is requested or sent to DataMondo.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any


_TIMEOUT_SECONDS = 12
_MAX_THREADS = 100


def _codex_command() -> list[str] | None:
    direct = shutil.which("codex.exe") or shutil.which("codex")
    if direct and not direct.lower().endswith((".cmd", ".bat", ".ps1")):
        return [direct, "app-server", "--listen", "stdio://"]

    if os.name == "nt":
        command_script = shutil.which("codex.cmd")
        command_shell = os.environ.get("COMSPEC") or shutil.which("cmd.exe")
        if command_script and command_shell:
            # The executable path comes from PATH and all arguments are fixed.
            command_line = subprocess.list2cmdline(
                [command_script, "app-server", "--listen", "stdio://"]
            )
            return [command_shell, "/d", "/s", "/c", command_line]
    return None


def _safe_environment() -> dict[str, str]:
    allowed = {
        "PATH", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR",
        "HOMEDRIVE", "HOMEPATH", "HOME", "CODEX_HOME", "TEMP", "TMP", "TMPDIR",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def _read_lines(stream, messages: queue.Queue) -> None:
    try:
        for line in stream:
            try:
                messages.put(json.loads(line))
            except (json.JSONDecodeError, TypeError):
                continue
    finally:
        messages.put(None)


def _request(proc: subprocess.Popen, messages: queue.Queue, request_id: int, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
    if proc.stdin is None:
        return None
    proc.stdin.write(json.dumps({"id": request_id, "method": method, "params": params}, separators=(",", ":")) + "\n")
    proc.stdin.flush()
    while True:
        try:
            message = messages.get(timeout=_TIMEOUT_SECONDS)
        except queue.Empty:
            return None
        if message is None:
            return None
        if isinstance(message, dict) and message.get("id") == request_id:
            return message


def _thread_rows(result: Any) -> list[dict[str, str]]:
    if not isinstance(result, dict):
        return []
    rows = result.get("data")
    if not isinstance(rows, list):
        rows = result.get("threads")
    if not isinstance(rows, list):
        return []

    cleaned = []
    for row in rows[:_MAX_THREADS]:
        if not isinstance(row, dict):
            continue
        thread_id = row.get("id")
        if not isinstance(thread_id, str) or not thread_id:
            continue
        cwd = row.get("cwd")
        project = Path(cwd).name if isinstance(cwd, str) and cwd else "Codex"
        title = row.get("name") or row.get("title") or "Untitled Codex chat"
        if not isinstance(title, str):
            title = "Untitled Codex chat"
        updated_at = row.get("updatedAt") or row.get("recencyAt") or row.get("createdAt") or ""
        cleaned.append({
            "session_id": thread_id,
            "title": title.strip()[:160] or "Untitled Codex chat",
            "project": project[:80] or "Codex",
            "updated_at": str(updated_at)[:40],
        })
    return cleaned


def list_codex_threads() -> list[dict[str, str]] | None:
    """Return local saved-thread metadata, or None when app-server is unavailable."""
    command = _codex_command()
    if not command:
        return None

    proc = None
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=_safe_environment(),
            cwd=str(Path.home()),
        )
        if proc.stdout is None:
            return None
        messages: queue.Queue = queue.Queue()
        threading.Thread(target=_read_lines, args=(proc.stdout, messages), daemon=True).start()

        initialized = _request(
            proc,
            messages,
            1,
            "initialize",
            {"clientInfo": {"name": "datamondo_shared_chat", "title": "DataMondo Shared Chat", "version": "1"}},
        )
        if not initialized or "error" in initialized or "result" not in initialized:
            return None
        if proc.stdin is None:
            return None
        proc.stdin.write('{"method":"initialized"}\n')
        proc.stdin.flush()

        response = _request(
            proc,
            messages,
            2,
            "thread/list",
            {
                "limit": _MAX_THREADS,
                "sortKey": "recency_at",
                "sortDirection": "desc",
                "archived": False,
                "currentAccountOnly": True,
                "useStateDbOnly": True,
            },
        )
        if not response or "error" in response or "result" not in response:
            return None
        return _thread_rows(response["result"])
    except (OSError, subprocess.SubprocessError, queue.Empty, ValueError):
        return None
    finally:
        if proc is not None:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.terminate()
                    proc.wait(timeout=1)
                except (OSError, subprocess.TimeoutExpired):
                    proc.kill()
