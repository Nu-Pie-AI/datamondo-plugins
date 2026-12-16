"""Register the DataMondo hooks in the user's Codex hooks file.

Current Codex releases do not run hooks bundled inside a plugin (the
``plugin_hooks`` feature is removed), so the plugin's ``hooks/hooks.json`` is
only a template. This module writes those hooks into ``~/.codex/hooks.json``
(or ``$CODEX_HOME/hooks.json``) with ``PLUGIN_ROOT`` replaced by this plugin
folder. Other hooks in the file are kept. Earlier DataMondo entries are
replaced, so running it again, or from a newer version, never duplicates them.
Codex asks the user to review and trust changed hooks before running them.
"""

from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "hooks" / "hooks.json"
# Text that identifies a DataMondo hook command, from this or an earlier install.
_OURS = ("privacy_guard.py", "datamondo-privacy-guard", "pii_guard.py")


def codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME", "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".codex"


def hooks_file() -> Path:
    return codex_home() / "hooks.json"


def _fill(value: str, plugin_root: Path) -> str:
    posix = plugin_root.as_posix()
    return (
        value.replace("${PLUGIN_ROOT}", posix)
        .replace("%PLUGIN_ROOT%", str(plugin_root))
    )


def desired_hooks(plugin_root: Path = ROOT) -> dict[str, list[dict]]:
    """The plugin's hook groups with PLUGIN_ROOT filled in, keyed by event."""
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))["hooks"]
    filled: dict[str, list[dict]] = {}
    for event, groups in template.items():
        filled[event] = []
        for group in groups:
            group = copy.deepcopy(group)
            for hook in group.get("hooks", []):
                for key in ("command", "commandWindows"):
                    if isinstance(hook.get(key), str):
                        hook[key] = _fill(hook[key], plugin_root)
            filled[event].append(group)
    return filled


def _is_ours(hook: dict) -> bool:
    text = " ".join(str(hook.get(key, "")) for key in ("command", "commandWindows"))
    return any(marker in text for marker in _OURS)


def _without_ours(hooks: dict) -> dict:
    cleaned: dict[str, list] = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            cleaned[event] = groups
            continue
        kept_groups = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept_groups.append(group)
                continue
            kept = [hook for hook in group["hooks"] if not (isinstance(hook, dict) and _is_ours(hook))]
            if kept:
                kept_groups.append({**group, "hooks": kept})
        if kept_groups:
            cleaned[event] = kept_groups
    return cleaned


def _read(path: Path) -> dict:
    if not path.exists():
        return {"hooks": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"{path} could not be read as JSON ({exc}). Fix or move that file, then run this again. "
            "Nothing was changed."
        ) from None
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise SystemExit(f"{path} does not look like a Codex hooks file. Nothing was changed.")
    data.setdefault("hooks", {})
    return data


def _write(path: Path, data: dict) -> Path | None:
    """Write the file, keeping a timestamped copy of the previous one. Returns the backup."""
    backup = None
    if path.exists():
        backup = path.with_name(f"{path.name}.datamondo-backup-{time.strftime('%Y%m%d-%H%M%S')}")
        backup.write_bytes(path.read_bytes())
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return backup


def plan(plugin_root: Path = ROOT, path: Path | None = None) -> tuple[dict, dict]:
    """Return (current file contents, contents with the DataMondo hooks in place)."""
    path = path or hooks_file()
    current = _read(path)
    updated = copy.deepcopy(current)
    updated["hooks"] = _without_ours(current["hooks"])
    for event, groups in desired_hooks(plugin_root).items():
        updated["hooks"].setdefault(event, []).extend(groups)
    return current, updated


def is_installed(plugin_root: Path = ROOT, path: Path | None = None) -> bool:
    current, updated = plan(plugin_root, path)
    return current == updated


def install(plugin_root: Path = ROOT, path: Path | None = None) -> str:
    path = path or hooks_file()
    current, updated = plan(plugin_root, path)
    if current == updated:
        return f"Codex hooks are already set up in {path}."
    backup = _write(path, updated)
    note = f" Previous file saved as {backup.name}." if backup else ""
    return (
        f"Codex hooks set up in {path}.{note} Restart Codex and approve the DataMondo hooks when it asks "
        "you to review them."
    )


def uninstall(path: Path | None = None) -> str:
    path = path or hooks_file()
    if not path.exists():
        return "No Codex hooks file to change."
    current = _read(path)
    cleaned = {**current, "hooks": _without_ours(current["hooks"])}
    if cleaned == current:
        return "No DataMondo hooks were registered in Codex."
    backup = _write(path, cleaned)
    return f"Removed the DataMondo hooks from {path}. Previous file saved as {backup.name}."
