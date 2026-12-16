"""First-party desktop sign-in: Google/Microsoft OAuth with a loopback callback, or an
emailed six-digit code."""

from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from .api import DataMondoApi, DataMondoError
from .credentials import delete_bearer, store_bearer
from .settings import load_api_url, validate_api_url


class _LoopbackServer(HTTPServer):
    import socket

    address_family = socket.AF_INET
    allow_reuse_address = False


def _api_base(base_url: str | None = None) -> str:
    base = base_url or load_api_url()
    if not base:
        raise DataMondoError("DataMondo is not configured. Contact your administrator.")
    try:
        return validate_api_url(base)
    except ValueError as exc:
        raise DataMondoError(str(exc)) from None


def sign_in(provider: str, *, base_url: str | None = None, timeout: float = 300) -> dict:
    if provider not in {"google", "microsoft"}:
        raise DataMondoError("Choose Google or Microsoft sign-in")
    base = _api_base(base_url)
    state = secrets.token_urlsafe(32)
    received: dict[str, str] = {}
    event = threading.Event()

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            return

        def do_GET(self):
            parsed = urllib.parse.urlsplit(self.path)
            params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            supplied_state = params.get("state", [""])[0]
            if parsed.path != "/callback" or not hmac.compare_digest(supplied_state, state):
                self.send_response(400)
                body = b"Sign-in callback not accepted. Return to the assistant and try again."
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            code = params.get("code", [""])[0]
            error = params.get("error", [""])[0]
            if code:
                received["code"] = code
            elif error:
                received["error"] = "Sign-in was not completed by the identity provider"
            else:
                received["error"] = "DataMondo did not return a sign-in code"
            event.set()
            self.send_response(200)
            body = b"DataMondo sign-in finished. You can close this browser tab."
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = _LoopbackServer(("127.0.0.1", 0), CallbackHandler)
    server.timeout = 0.5
    port = int(server.server_address[1])
    start_url = f"{base}/api/v1/auth/oauth/{provider}/start?" + urllib.parse.urlencode(
        {"client": "desktop", "loopback_port": port, "state": state, "mode": "sign-in"}
    )
    thread = threading.Thread(target=_serve_until_callback, args=(server, event, timeout), daemon=True)
    thread.start()
    try:
        if not webbrowser.open(start_url):
            raise DataMondoError("Could not open a browser. Open the sign-in URL from the assistant setup.")
        deadline = time.monotonic() + timeout
        while not event.is_set() and time.monotonic() < deadline:
            event.wait(min(0.25, max(0, deadline - time.monotonic())))
        if not event.is_set():
            raise DataMondoError("Sign-in timed out. Start again from the assistant.")
        if "error" in received:
            raise DataMondoError(received["error"])
        token_result = _exchange_code(base, received["code"], state)
        token = token_result.get("access_token")
        if not isinstance(token, str) or not token.startswith("dm_desk_"):
            raise DataMondoError("DataMondo returned an invalid desktop session")
        DataMondoApi(base, token_getter=lambda: token, clear_on_unauthorized=False).session()
        store_bearer(token)
        return {key: value for key, value in token_result.get("user", {}).items() if key in {"email", "displayName"}}
    finally:
        server.server_close()
        thread.join(timeout=1)


def _serve_until_callback(server: _LoopbackServer, event: threading.Event, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not event.is_set() and time.monotonic() < deadline:
        server.handle_request()


def _exchange_code(base: str, code: str, state: str) -> dict:
    url = f"{base}/api/v1/auth/desktop/exchange"
    data = json.dumps({"code": code, "state": state}, separators=(",", ":")).encode()
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        # Never expose raw provider or API errors, response bodies, codes, or tokens.
        raise DataMondoError("DataMondo could not complete desktop sign-in. Try again.") from None


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE = re.compile(r"^[0-9]{6}$")
_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")


def _post_json(base: str, path: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"{base}/api/v1/auth/{path}",
        data=json.dumps(payload, separators=(",", ":")).encode(),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # The API's own short messages ("The verification code is incorrect") are safe
        # to show; anything else gets a generic message.
        detail = ""
        try:
            body = json.loads(exc.read(4096).decode("utf-8", errors="ignore"))
            detail = body.get("detail") if isinstance(body, dict) else ""
        except Exception:
            detail = ""
        if isinstance(detail, str) and 0 < len(detail) <= 200 and 400 <= exc.code < 600:
            raise DataMondoError(detail) from None
        if exc.code == 429:
            raise DataMondoError("Too many attempts. Wait a few minutes and try again.") from None
        raise DataMondoError("DataMondo could not complete email sign-in. Try again.") from None
    except Exception:
        raise DataMondoError("DataMondo could not complete email sign-in. Try again.") from None


def send_email_code(email: str, *, base_url: str | None = None) -> str:
    """Email a six-digit sign-in code. Returns the challenge id needed to verify it."""
    email = (email or "").strip()
    if not _EMAIL.fullmatch(email) or len(email) > 320:
        raise DataMondoError("Enter a valid email address")
    result = _post_json(
        _api_base(base_url),
        "email-otp/send",
        {"email": email, "purpose": "sign-in", "client": "desktop"},
    )
    challenge = result.get("challengeId")
    if not isinstance(challenge, str) or not _UUID.fullmatch(challenge):
        raise DataMondoError("DataMondo could not send the sign-in code. Try again.")
    return challenge


def sign_in_with_email_code(
    email: str, challenge_id: str, code: str, *, base_url: str | None = None
) -> dict:
    """Verify an emailed code and store the desktop session like OAuth sign-in does."""
    email = (email or "").strip()
    code = (code or "").strip().replace(" ", "")
    if not _CODE.fullmatch(code):
        raise DataMondoError("Enter the 6-digit code from the email")
    if not _UUID.fullmatch(challenge_id or ""):
        raise DataMondoError("Request a new code and try again")
    base = _api_base(base_url)
    result = _post_json(
        base,
        "email-otp/verify",
        {
            "email": email,
            "purpose": "sign-in",
            "client": "desktop",
            "challenge_id": challenge_id,
            "code": code,
        },
    )
    token = result.get("access_token")
    if not isinstance(token, str) or not token.startswith("dm_desk_"):
        raise DataMondoError("DataMondo returned an invalid desktop session")
    DataMondoApi(base, token_getter=lambda: token, clear_on_unauthorized=False).session()
    store_bearer(token)
    user = result.get("user") if isinstance(result.get("user"), dict) else {}
    return {key: value for key, value in user.items() if key in {"email", "displayName"}}


def sign_out(api: DataMondoApi | None = None) -> None:
    api = api or DataMondoApi()
    try:
        api.request("POST", "auth/sign-out")
    finally:
        delete_bearer()
