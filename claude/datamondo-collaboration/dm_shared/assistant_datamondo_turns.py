"""One-shot opaque markers for explicitly routed assistant turns."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time
from pathlib import Path

from .selection import data_dir

_HOSTS = {"antigravity", "claude-code"}


def _path(host: str, conversation_id: str) -> Path:
    if host not in _HOSTS or not conversation_id or len(conversation_id) > 256:
        raise ValueError("Unsupported assistant conversation")
    key = hashlib.sha256(f"{host}\0{conversation_id}".encode("utf-8")).hexdigest()
    return data_dir() / "assistant-datamondo-turns" / f"{key}.json"


def watcher_path(host: str, conversation_id: str) -> Path:
    """Return the opaque local lease path used to deduplicate detached watchers."""
    return _path(host, conversation_id).with_suffix(".watch")


def acquire_watcher(host: str, conversation_id: str, *, stale_after: float = 90) -> bool:
    """Acquire one short-lived watcher lease without storing prompt or response text."""
    path = watcher_path(host, conversation_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        try:
            if time.time() - path.stat().st_mtime <= stale_after:
                return False
            path.unlink()
        except OSError:
            return False
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError:
            return False
    except OSError:
        return False
    try:
        os.write(descriptor, str(os.getpid()).encode("ascii"))
        return True
    finally:
        os.close(descriptor)


def release_watcher(host: str, conversation_id: str) -> None:
    try:
        watcher_path(host, conversation_id).unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def prepare(
    host: str,
    conversation_id: str,
    prompt: str,
    chat_id: str,
    *,
    invocation_prompt: str | None = None,
) -> None:
    """Persist only an opaque chat ID and request digests; never prompt text.

    Some assistant command handlers remove the skill/command prefix before
    writing the transcript. Keep a digest for both that transcript request and
    the original explicit invocation so Stop can safely bind either form.
    """
    if not chat_id or not prompt:
        raise ValueError("Missing selected chat or prompt")
    path = _path(host, conversation_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    value = {
        "chat_id": chat_id,
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "created_at": time.time(),
    }
    if invocation_prompt:
        value["invocation_sha256"] = hashlib.sha256(invocation_prompt.encode("utf-8")).hexdigest()
    fd, temporary = tempfile.mkstemp(prefix="assistant-datamondo-", suffix=".tmp", dir=path.parent)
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


def claim_pending(
    host: str,
    conversation_id: str,
    prompt: str,
    *,
    invocation_prompt: str | None = None,
) -> str | None:
    """Atomically consume a fresh, conversation-scoped explicit-share marker.

    New markers are created only after PreInvocation recognizes ``/datamondo``
    and verifies the selected DataMondo chat. Antigravity may rewrite both the
    Stop input and transcript request while applying a skill, so the one-shot
    marker is bound by conversation ID and a short expiry instead of a fragile
    text digest. Legacy markers without the explicit-invocation digest retain
    their stricter exact-match behavior.
    """
    path = _path(host, conversation_id)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            path.unlink(missing_ok=True)
            return None
        transcript_expected = value.get("prompt_sha256")
        invocation_expected = value.get("invocation_sha256")
        transcript_digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        invocation_digest = (
            hashlib.sha256(invocation_prompt.encode("utf-8")).hexdigest()
            if invocation_prompt
            else None
        )
        if isinstance(invocation_expected, str):
            # Antigravity wraps transcript prompts in USER_REQUEST and appends
            # local metadata. Compare normalized request forms against either
            # recorded digest. The time limit and one-shot marker provide extra
            # bounds; they do not replace binding this share to this turn.
            if not (
                hmac.compare_digest(transcript_digest, invocation_expected)
                or (
                    isinstance(transcript_expected, str)
                    and hmac.compare_digest(transcript_digest, transcript_expected)
                )
            ):
                return None
            created_at = value.get("created_at")
            if (
                not isinstance(created_at, (int, float))
                or created_at > time.time() + 60
                or time.time() - created_at > 6 * 60 * 60
            ):
                path.unlink(missing_ok=True)
                return None
        else:
            # Older markers and Stop events without lastUserInput can only be
            # accepted when transcript input matches the digest prepared for it.
            if not isinstance(transcript_expected, str) or not hmac.compare_digest(
                transcript_expected, transcript_digest
            ):
                return None
            if invocation_digest and not hmac.compare_digest(transcript_expected, invocation_digest):
                return None
        chat_id = value.get("chat_id")
        if not isinstance(chat_id, str) or not chat_id:
            path.unlink(missing_ok=True)
            return None
        claimed = path.with_suffix(".claimed")
        os.replace(path, claimed)
        try:
            return chat_id
        finally:
            claimed.unlink(missing_ok=True)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def claim_explicit_session(host: str, conversation_id: str, *, max_age: float = 20 * 60) -> str | None:
    """Consume a fresh explicit Claude route bound to a session and expiry."""
    path = _path(host, conversation_id)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        created_at = value.get("created_at") if isinstance(value, dict) else None
        if not isinstance(created_at, (int, float)) or created_at > time.time() + 60 or time.time() - created_at > max_age:
            path.unlink(missing_ok=True)
            return None
        chat_id = value.get("chat_id")
        if not isinstance(chat_id, str) or not chat_id:
            path.unlink(missing_ok=True)
            return None
        claimed = path.with_suffix(".claimed")
        os.replace(path, claimed)
        try:
            return chat_id
        finally:
            claimed.unlink(missing_ok=True)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def has_pending(host: str, conversation_id: str) -> bool:
    """Check for an explicit one-shot share marker without opening a transcript."""
    try:
        return _path(host, conversation_id).is_file()
    except (OSError, ValueError):
        return False


def pending_created_at(host: str, conversation_id: str) -> float | None:
    """Read the opaque marker age so transcript rows from an earlier turn cannot be reused."""
    try:
        value = json.loads(_path(host, conversation_id).read_text(encoding="utf-8"))
        created_at = value.get("created_at") if isinstance(value, dict) else None
        return float(created_at) if isinstance(created_at, (int, float)) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def clear_unless_invocation_matches(host: str, conversation_id: object, prompt: str) -> None:
    """Discard an old marker only when a different user prompt starts.

    Antigravity can fire PreInvocation more than once for a single explicit
    ``/datamondo`` request. Keep that one-shot marker while the original user
    invocation is still current; clear it as soon as a different prompt arrives.
    """
    if not isinstance(conversation_id, str) or not conversation_id:
        return
    try:
        path = _path(host, conversation_id)
        value = json.loads(path.read_text(encoding="utf-8"))
        expected = value.get("invocation_sha256") if isinstance(value, dict) else None
        actual = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        if isinstance(expected, str) and hmac.compare_digest(expected, actual):
            return
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        pass
    clear_pending(host, conversation_id)


def clear_pending(host: str, conversation_id: object) -> None:
    if not isinstance(conversation_id, str) or not conversation_id:
        return
    try:
        _path(host, conversation_id).unlink(missing_ok=True)
    except (OSError, ValueError):
        pass
