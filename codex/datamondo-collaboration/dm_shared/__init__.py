"""Local DataMondo shared-chat bridge for coding assistants."""

from __future__ import annotations

import os
import site
import sys
from pathlib import Path


# Written last by install_dependencies.py; a folder without it is incomplete.
COMPLETE_MARKER = ".datamondo-complete"


def packages_dir() -> Path | None:
    """Per-user folder the DataMondo installer fills with this plugin's Python packages.

    It is keyed by the Python minor version, so a later Python upgrade never loads
    packages built for another interpreter. Returns None where it cannot exist.
    """
    tag = f"py{sys.version_info[0]}{sys.version_info[1]}"
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA")
        return Path(root) / "DataMondo" / "python-packages" / tag if root else None
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "DataMondo" / "python-packages" / tag
    return None


def activate_packages(folder: Path | None = None) -> bool:
    """Prefer the installer's private package folder over the user's global site-packages."""
    folder = folder if folder is not None else packages_dir()
    if folder is None or not (folder / COMPLETE_MARKER).is_file():
        return False
    resolved = str(folder)
    if resolved in sys.path:
        return True
    before = set(sys.path)
    site.addsitedir(resolved)  # also processes .pth files that binary packages rely on
    added = [entry for entry in sys.path if entry not in before]
    for entry in added:
        sys.path.remove(entry)
    # Keep sys.path[0] (the plugin folder) first, then the private packages,
    # then the user's global site-packages.
    sys.path[1:1] = added
    return True


activate_packages()
