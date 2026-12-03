"""Explicit MCP actions for shared DataMondo chats."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import time
import unicodedata
from typing import Any

from .api import DataMondoApi, DataMondoError
from .selection import load_selection, save_selection, workspace_from_selection


def _api() -> DataMondoApi:
    return DataMondoApi()


def _selected(api: DataMondoApi):
    selection = load_selection()
    if selection is None:
        raise DataMondoError("Open DataMondo and select a chat first")
    workspace = workspace_from_selection(selection, api.workspaces())
    if workspace is None:
        raise DataMondoError("The saved workspace is no longer available. Select a chat again.")
    chats = api.chats(
        workspace,
        project_id=selection.get("project_id") or None,
        team_id=selection.get("team_id") or None,
    )
    chat = next((item for item in chats if item.get("id") == selection["chat_id"]), None)
    if chat is None:
        raise DataMondoError("The selected chat is no longer available. Choose another chat.")
    return selection, workspace, chat


def open_window() -> str:
    script = os.path.join(os.path.dirname(os.path.dirname(__file__)), "desktop_chat.py")
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    inherited = os.environ
    safe_env = {
        key: inherited[key]
        for key in ("PATH", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "SYSTEMROOT", "WINDIR", "HOME", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP", "TMPDIR", "XDG_STATE_HOME", "DATAMONDO_API_URL")
        if key in inherited
    }
    process = subprocess.Popen(
        [sys.executable, "-B", script],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        env=safe_env,
        creationflags=flags,
        start_new_session=os.name != "nt",
    )
    time.sleep(0.15)
    if process.poll() is not None:
        raise DataMondoError("The DataMondo window could not start. Check Python 3 and PySide6 installation.")
    return "Opened the DataMondo shared-chat window."


def list_active_workspace_chats() -> list[dict[str, str]]:
    api = _api()
    selection = load_selection()
    if selection is None:
        raise DataMondoError("Open DataMondo and select a workspace first")
    workspace = workspace_from_selection(selection, api.workspaces())
    if workspace is None:
        raise DataMondoError("The saved workspace is no longer available")
    return [
        {"id": str(item["id"]), "title": str(item.get("title") or "Untitled chat")}
        for item in api.chats(
            workspace,
            project_id=selection.get("project_id") or None,
            team_id=selection.get("team_id") or None,
        )
    ]


def _mention_handle_base(display_name: str) -> str:
    normalized = unicodedata.normalize("NFKD", display_name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii").casefold()
    handle = re.sub(r"[^a-z0-9._-]+", "-", ascii_name).strip("._-")
    return handle[:48].rstrip("._-") or "teammate"


def _participants_with_handles(participants: list[dict[str, Any]]):
    rows = []
    for person in participants:
        user_id = str(person.get("user_id") or "")
        if not user_id:
            continue
        display_name = re.sub(r"\s+", " ", str(person.get("display_name") or "Teammate")).strip()
        rows.append((person, user_id, display_name, _mention_handle_base(display_name)))
    counts: dict[str, int] = {}
    for _person, _user_id, _display_name, base in rows:
        counts[base] = counts.get(base, 0) + 1
    result = []
    for person, user_id, display_name, base in rows:
        handle = base
        if counts[base] > 1:
            # Same display names need distinct, stable suggestions without exposing IDs.
            suffix = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:6]
            handle = f"{base}-{suffix}"
        result.append((person, user_id, display_name, handle))
    return result


def list_active_chat_participants(handle_prefix: str = "") -> list[dict[str, str]]:
    """Return display names, emails, and local @handles for the selected chat only."""
    prefix = handle_prefix.strip().lstrip("@").casefold()
    if len(prefix) > 64 or (prefix and not re.fullmatch(r"[A-Za-z0-9._-]+", prefix)):
        raise DataMondoError("Use letters, numbers, dots, underscores, or hyphens for a member prefix")
    api = _api()
    selection, workspace, chat = _selected(api)
    participants = api.participants(workspace, chat["id"], selection.get("team_id") or None)
    return [
        {
            "display_name": display_name[:80],
            "email": str(person.get("email") or "").strip()[:254],
            "handle": handle,
        }
        for person, _user_id, display_name, handle in _participants_with_handles(participants)
        if not prefix or handle.casefold().startswith(prefix)
    ]


def switch_chat(name: str) -> str:
    api = _api()
    selection = load_selection()
    if selection is None:
        raise DataMondoError("Open DataMondo and select a workspace first")
    workspace = workspace_from_selection(selection, api.workspaces())
    if workspace is None:
        raise DataMondoError("The saved workspace is no longer available")
    chats = api.chats(
        workspace,
        project_id=selection.get("project_id") or None,
        team_id=selection.get("team_id") or None,
    )
    matches = [chat for chat in chats if str(chat.get("title", "")).casefold() == name.strip().casefold()]
    if len(matches) != 1:
        raise DataMondoError("No unique chat has that exact name. Open the chat window and choose one.")
    save_selection(workspace, matches[0])
    try:
        # If Codex reply sync is enabled, don't replay the new chat's old
        # history. Start watching from the latest message at switch time.
        from .reply_sync import baseline_reply_sync, load_reply_sync_state

        if load_reply_sync_state()["enabled"]:
            rows = api.messages(workspace, matches[0]["id"], matches[0].get("team_id") or None)
            baseline_reply_sync(str(matches[0]["id"]), rows)
    except Exception:
        # A failed optional baseline never prevents the explicit chat switch.
        pass
    return f"Switched to shared chat: {matches[0].get('title', 'Untitled chat')}"


def read_active_chat(limit: int = 40) -> list[dict[str, Any]]:
    if not 1 <= limit <= 100:
        raise DataMondoError("Choose between 1 and 100 recent messages")
    api = _api()
    selection, workspace, chat = _selected(api)
    messages = api.messages(workspace, chat["id"], selection.get("team_id") or None)
    return [
        {
            "role": row.get("role"),
            "author_name": str((row.get("author") or {}).get("display_name") or "").strip()[:120],
            "content": row.get("content"),
            "created_at": row.get("created_at"),
        }
        for row in messages[-limit:]
    ]


def _resolve_mentions(api: DataMondoApi, workspace, chat, selection, handles: list[str], content: str) -> tuple[list[str], str]:
    if not handles:
        return [], content
    participants = api.participants(workspace, chat["id"], selection.get("team_id") or None)
    resolved: list[str] = []
    canonical_content = content
    participants_with_handles = _participants_with_handles(participants)
    for raw_handle in handles:
        handle = raw_handle.strip().lstrip("@").casefold()
        if not handle:
            continue
        matches = []
        for person, user_id, display, generated_handle in participants_with_handles:
            email = str(person.get("email") or "").strip()
            local_part = email.split("@", 1)[0]
            aliases = {
                display.casefold(),
                email.casefold(),
                local_part.casefold(),
                generated_handle.casefold(),
            }
            if handle in aliases:
                matches.append((person, user_id))
        if len(matches) != 1:
            raise DataMondoError(f"Mention @{raw_handle.lstrip('@')} does not uniquely match an active chat participant")
        person, user_id = matches[0]
        if user_id not in resolved:
            resolved.append(user_id)
        display = re.sub(r"\s+", " ", str(person.get("display_name") or "Teammate")).strip()
        email = str(person.get("email") or "").strip()
        accepted_text_mentions = {display.casefold(), email.casefold()}
        if email and "@" in email:
            accepted_text_mentions.add(email.split("@", 1)[0].casefold())
        # Generated collision-safe local handles are not backend identities.
        # Translate only those handles to the API-recognized display name and
        # retain the resolved participant ID for the notification.
        if handle not in accepted_text_mentions:
            pattern = re.compile(rf"(?<![\w.+-])@{re.escape(raw_handle)}(?![\w.+-])", re.IGNORECASE)
            canonical_content, substitutions = pattern.subn(
                lambda _match: f"@{display}", canonical_content, count=1
            )
            if substitutions != 1:
                raise DataMondoError("Include the selected @mentions in the message text")
    # The backend independently verifies that the text contains every @mention.
    if resolved and not all(f"@{handle.lstrip('@')}".casefold() in content.casefold() for handle in handles):
        raise DataMondoError("Include the selected @mentions in the message text")
    return resolved, canonical_content


def share_message(content: str, mention_handles: list[str] | None = None) -> str:
    if not content.strip():
        raise DataMondoError("Type a message to share")
    if len(content) > 100_000:
        raise DataMondoError("This message is too long for DataMondo chat")
    api = _api()
    selection, workspace, chat = _selected(api)
    mentions, message_content = _resolve_mentions(
        api, workspace, chat, selection, mention_handles or [], content
    )
    api.send_human_message(
        workspace,
        chat["id"],
        message_content,
        team_id=selection.get("team_id") or None,
        mentioned_user_ids=mentions,
    )
    return "Shared your message in the selected DataMondo chat. No model was called by DataMondo."


def prepare_datamondo_turn(session_id: str, turn_id: str) -> str:
    """Validate the selected chat before a /datamondo model turn begins."""
    from .datamondo_turns import begin_turn

    api = _api()
    _selection, _workspace, chat = _selected(api)
    chat_id = str(chat.get("id") or "")
    if not chat_id:
        raise DataMondoError("Select a DataMondo shared chat first")
    begin_turn(session_id, turn_id, chat_id)
    return chat_id


def prepare_assistant_datamondo_turn(
    host: str,
    conversation_id: str,
    invocation_prompt: str,
    transcript_prompt: str | None = None,
) -> str:
    """Validate the selected chat and save only an opaque one-shot marker."""
    from .assistant_datamondo_turns import prepare

    if host not in {"antigravity", "claude-code"}:
        raise DataMondoError("Unsupported assistant")
    api = _api()
    _selection, _workspace, chat = _selected(api)
    chat_id = str(chat.get("id") or "")
    if not chat_id:
        raise DataMondoError("Select a DataMondo shared chat first")
    prepare(
        host,
        conversation_id,
        transcript_prompt or invocation_prompt,
        chat_id,
        invocation_prompt=invocation_prompt,
    )
    return chat_id


def share_datamondo_response(chat_id: str, content: str) -> str:
    """Post an explicitly requested Codex answer as a human-only chat message."""
    return share_assistant_response(chat_id, content, host_name="Codex")


def share_assistant_response(chat_id: str, content: str, *, host_name: str = "assistant") -> str:
    """Post an explicitly requested assistant answer as a human-only message."""
    if not content.strip():
        raise DataMondoError(f"{host_name} did not provide a shareable text response")
    if len(content) > 100_000:
        raise DataMondoError(f"The {host_name} response is too long to share in one DataMondo message")
    api = _api()
    selection, workspace, chat = _selected(api)
    if str(chat.get("id") or "") != chat_id:
        raise DataMondoError("The selected DataMondo chat changed before the response could be shared")
    api.send_human_message(
        workspace,
        chat_id,
        content,
        team_id=selection.get("team_id") or None,
    )
    return f"The {host_name} response was shared in the selected DataMondo chat. No DataMondo model was called."
