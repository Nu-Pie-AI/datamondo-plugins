"""Install the Python packages this DataMondo plugin needs into a private folder.

Packages go to %LOCALAPPDATA%\\DataMondo\\python-packages\\py3XY (one folder per
Python minor version) instead of the user's global site-packages, so they cannot
clash with other projects. dm_shared loads that folder automatically.

    py -3 install_dependencies.py              # install or update
    py -3 install_dependencies.py --check      # only verify
    py -3 install_dependencies.py --uninstall  # remove the private folder

In the Codex package it also registers the DataMondo hooks in the user's Codex
hooks file, because Codex does not run hooks bundled inside plugins. Pass
--no-codex-hooks to skip that.
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / "requirements-shared.txt"
MIN_PYTHON = (3, 10)
WINDOWS_KEYRING = "keyring.backends.Windows.WinVaultKeyring"
MAC_KEYRING = "keyring.backends.macOS.Keyring"

# Runs in a fresh interpreter so it sees exactly what the hooks and MCP server will see.
_VERIFY = (
    "import dm_shared\n"
    "import keyring, mcp, tkinter\n"
    "from PySide6 import QtCore, QtGui, QtSvg, QtWidgets\n"
    "backend = type(keyring.get_keyring())\n"
    "print(backend.__module__ + '.' + backend.__name__)\n"
)


def say(message: str) -> None:
    print(f"[DataMondo] {message}", flush=True)


def target_dir() -> Path:
    sys.path.insert(0, str(ROOT))
    import dm_shared

    folder = dm_shared.packages_dir()
    if folder is None:
        raise SystemExit("This installer supports Windows and macOS only.")
    return folder


def verify() -> tuple[bool, str]:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    result = subprocess.run(
        [sys.executable, "-B", "-c", _VERIFY],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return False, detail[-1] if detail else "Python could not load the DataMondo packages."
    lines = result.stdout.strip().splitlines()
    backend = lines[0] if lines else ""
    expected = WINDOWS_KEYRING if os.name == "nt" else MAC_KEYRING
    if backend != expected:
        return False, f"The OS credential store is not active (found {backend or 'none'}, expected {expected})."
    return True, backend


def _remove_tree(path: Path, attempts: int = 6) -> bool:
    """Delete a folder, retrying the transient Windows errors seen on large trees.

    Antivirus and the search indexer briefly hold files PySide6 just wrote, which
    makes rmtree fail with WinError 145/5. Read-only files are made writable.
    """
    def make_writable_and_retry(function, target, _error):
        try:
            os.chmod(target, stat.S_IWRITE)
            function(target)
        except OSError:
            pass  # the outer retry loop handles what is still there

    # PySide6 nests files ~120 characters deep. Under a long user profile path that
    # passes Windows' 260-character limit unless long paths are enabled, so delete
    # through the extended-length \\?\ form, which has no such limit.
    target = str(path.resolve())
    if os.name == "nt" and not target.startswith("\\\\?\\"):
        target = "\\\\?\\" + target
    for attempt in range(attempts):
        if not path.exists():
            return True
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(target, onexc=make_writable_and_retry)
            else:
                shutil.rmtree(target, onerror=make_writable_and_retry)
        except OSError:
            pass
        if not path.exists():
            return True
        time.sleep(0.5 * (attempt + 1))
    return not path.exists()


def _retire(folder: Path) -> Path:
    """Rename a package folder out of the load path in one atomic step."""
    retired = folder.with_name(f"{folder.name}-old-{os.getpid()}-{int(time.time())}")
    try:
        folder.rename(retired)
    except OSError as exc:
        raise SystemExit(
            f"Could not move {folder} aside ({exc.strerror or exc}). Close Claude Code, Codex, Antigravity and "
            "the DataMondo chat window so they release these files, then run this again. Nothing was changed."
        ) from None
    return retired


def sweep_leftovers(folder: Path) -> None:
    """Remove folders an interrupted earlier run left behind. None of them is ever loaded."""
    if not folder.parent.is_dir():
        return
    for pattern in (f"{folder.name}-old-*", f"{folder.name}-new-*", f"{folder.name}-previous"):
        for leftover in folder.parent.glob(pattern):
            if leftover.is_dir():
                _remove_tree(leftover)


def install(folder: Path) -> None:
    folder.parent.mkdir(parents=True, exist_ok=True)
    sweep_leftovers(folder)
    staging = Path(tempfile.mkdtemp(prefix=f"{folder.name}-new-", dir=folder.parent))
    try:
        say(f"Installing packages from {REQUIREMENTS.name} for Python {sys.version.split()[0]}.")
        result = subprocess.run(
            [
                sys.executable, "-m", "pip", "install",
                "--disable-pip-version-check", "--no-warn-script-location", "--no-input",
                "--target", str(staging), "-r", str(REQUIREMENTS),
            ],
            check=False,
        )
        if result.returncode != 0:
            raise SystemExit(
                "pip could not install the packages. Check the messages above; if pip is missing, run "
                "'py -3 -m ensurepip --upgrade' and try again. Your previous DataMondo packages were not changed."
            )
        # Only a folder with this marker is ever loaded, so a half-written or
        # half-deleted folder can never shadow working packages.
        import dm_shared

        (staging / dm_shared.COMPLETE_MARKER).write_text(sys.version.split()[0], encoding="utf-8")
        retired = _retire(folder) if folder.exists() else None
        staging.rename(folder)
        if retired is not None and not _remove_tree(retired):
            say(f"The previous packages could not be deleted yet; they are no longer used and will be "
                f"removed next time this runs: {retired}")
    finally:
        if staging.exists():
            _remove_tree(staging)


def uninstall(folder: Path) -> None:
    sweep_leftovers(folder)
    if not folder.exists():
        say("Nothing to remove.")
        return
    retired = _retire(folder)  # stops the plugin loading it immediately
    if _remove_tree(retired):
        say(f"Removed {folder}.")
    else:
        say(f"The packages are no longer used, but Windows kept some files busy. "
            f"Delete this folder later, or run --uninstall again: {retired}")


def codex_hooks_module():
    """The Codex hook registrar, present only in the Codex package and the source folder."""
    if not (ROOT / "codex_hooks.py").is_file():
        return None
    sys.path.insert(0, str(ROOT))
    import codex_hooks

    return codex_hooks


def codex_hooks_step(mode: str) -> None:
    module = codex_hooks_module()
    if module is None:
        return
    if mode == "uninstall":
        say(module.uninstall())
        return
    if not module.codex_home().is_dir():
        say(f"Codex was not found ({module.codex_home()}), so no Codex hooks were registered.")
        return
    if mode == "check":
        state = "set up" if module.is_installed() else "not set up (run this installer without --check)"
        say(f"Codex hooks: {state}.")
        return
    say(module.install())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="only verify the installed packages")
    mode.add_argument("--uninstall", action="store_true", help="remove DataMondo's private package folder")
    parser.add_argument("--no-codex-hooks", action="store_true",
                        help="do not add or remove the DataMondo hooks in the Codex hooks file")
    args = parser.parse_args(argv)

    if sys.version_info[:2] < MIN_PYTHON:
        say(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer is required; 'py -3' started {sys.version.split()[0]}.")
        return 2
    folder = target_dir()

    if args.uninstall:
        uninstall(folder)
        if not args.no_codex_hooks:
            codex_hooks_step("uninstall")
        return 0

    if not args.check:
        try:
            import tkinter  # noqa: F401
        except ImportError:
            say("Python's tkinter is missing, so the privacy confirmation dialog cannot open. "
                "Reinstall Python from python.org with 'tcl/tk and IDLE' selected, then run this again.")
            return 2
        install(folder)

    ok, detail = verify()
    if not ok:
        say(f"Check failed: {detail}")
        return 1
    import dm_shared

    loaded = (folder / dm_shared.COMPLETE_MARKER).is_file()
    where = str(folder) if loaded else "your global Python (run without --check to use a private folder)"
    say(f"Ready. Packages load from {where}; credential store: {detail}.")
    if not args.no_codex_hooks:
        codex_hooks_step("check" if args.check else "install")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
