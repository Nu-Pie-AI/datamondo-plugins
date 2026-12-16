"""Strict OS credential-store wrapper for the DataMondo desktop bearer."""

from __future__ import annotations

import sys
from typing import Protocol


SERVICE_NAME = "datamondo-coding-assistants"
ACCOUNT_NAME = "desktop-session"


class PasswordStore(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> None: ...


def require_os_keyring(keyring_module=None) -> PasswordStore:
    if keyring_module is None:
        try:
            import keyring as keyring_module
        except ImportError as exc:
            raise RuntimeError("Install the keyring package before signing in") from exc

    backend = keyring_module.get_keyring()
    backend_type = type(backend)
    backend_name = f"{backend_type.__module__}.{backend_type.__name__}"
    allowed = {
        "win32": {"keyring.backends.Windows.WinVaultKeyring"},
        "darwin": {"keyring.backends.macOS.Keyring"},
    }
    if backend_name not in allowed.get(sys.platform, set()):
        raise RuntimeError(
            "No supported OS-protected credential store is available. "
            "Configure Windows Credential Manager or macOS Keychain; sign-in was not saved."
        )
    return keyring_module


def store_bearer(token: str, keyring_module=None) -> None:
    if not token.startswith("dm_desk_"):
        raise ValueError("DataMondo returned an unexpected desktop credential")
    require_os_keyring(keyring_module).set_password(SERVICE_NAME, ACCOUNT_NAME, token)


def read_bearer(keyring_module=None) -> str | None:
    token = require_os_keyring(keyring_module).get_password(SERVICE_NAME, ACCOUNT_NAME)
    if token is not None and not token.startswith("dm_desk_"):
        return None
    return token


def delete_bearer(keyring_module=None) -> None:
    store = require_os_keyring(keyring_module)
    if store.get_password(SERVICE_NAME, ACCOUNT_NAME) is None:
        return
    try:
        store.delete_password(SERVICE_NAME, ACCOUNT_NAME)
    except Exception as exc:
        # keyring backends raise different exception types when no item exists.
        if "password was not found" not in str(exc).lower():
            raise RuntimeError("Could not remove the saved DataMondo credential") from None
