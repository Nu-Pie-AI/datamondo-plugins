"""Non-secret per-user DataMondo API origin setting."""

from __future__ import annotations

import json
import os
import tempfile
import urllib.parse
from pathlib import Path

from .selection import data_dir


# The packager writes the API origin for each release into build_config.json, so
# a dev build and a production build differ only by that file. Running from a
# source checkout has no build config; set DATAMONDO_API_URL instead.
BUILD_CONFIG_PATH = Path(__file__).resolve().parent / "build_config.json"


def load_build_config() -> dict:
    try:
        value = json.loads(BUILD_CONFIG_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def validate_api_url(value: str) -> str:
    url = value.strip().rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("Enter only the DataMondo API origin, for example https://api.example.com")
    if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("DataMondo API URLs must use HTTPS")
    return url


def settings_path() -> Path:
    return data_dir() / "settings.json"


def load_api_url() -> str:
    try:
        value = json.loads(settings_path().read_text(encoding="utf-8"))
        return validate_api_url(value.get("api_url", ""))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError, ValueError):
        pass
    env_url = os.environ.get("DATAMONDO_API_URL", "")
    if env_url:
        try:
            return validate_api_url(env_url)
        except ValueError:
            return ""
    try:
        return validate_api_url(str(load_build_config().get("api_url", "")))
    except ValueError:
        return ""


def save_api_url(value: str) -> None:
    url = validate_api_url(value)
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    fd, temporary = tempfile.mkstemp(prefix="settings-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"api_url": url}, stream, separators=(",", ":"))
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
