"""Small DataMondo first-party API client. Prompts are sent only by explicit chat actions."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

from .credentials import read_bearer
from .settings import load_api_url, validate_api_url


class DataMondoError(RuntimeError):
    pass


class DataMondoApi:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        token_getter=read_bearer,
        opener=urllib.request.urlopen,
        timeout: float = 20,
        clear_on_unauthorized: bool = True,
    ):
        configured_url = base_url or load_api_url()
        if not configured_url:
            raise DataMondoError("DataMondo is not configured. Contact your administrator.")
        try:
            self.base_url = validate_api_url(configured_url)
        except ValueError as exc:
            raise DataMondoError(str(exc)) from None
        self._token_getter = token_getter
        self._opener = opener
        self._timeout = timeout
        self._clear_on_unauthorized = clear_on_unauthorized

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        body: Mapping[str, Any] | None = None,
        authenticated: bool = True,
    ) -> Any:
        url = f"{self.base_url}/api/v1/{path.lstrip('/')}"
        if query:
            query_values = {k: v for k, v in query.items() if v is not None}
            if query_values:
                url += "?" + urllib.parse.urlencode(query_values)
        request_headers = {"Accept": "application/json", "Cache-Control": "no-store"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if authenticated:
            token = self._token_getter()
            if not token:
                raise DataMondoError("Sign in to DataMondo first")
            request_headers["Authorization"] = f"Bearer {token}"
        if headers:
            request_headers.update(headers)
        data = json.dumps(body, separators=(",", ":")).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=request_headers, method=method)
        try:
            with self._opener(req, timeout=self._timeout) as response:
                status = getattr(response, "status", 200)
                content_type = getattr(response, "headers", {}).get("Content-Type", "")
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            if status == 401:
                if self._clear_on_unauthorized:
                    try:
                        from .credentials import delete_bearer

                        delete_bearer()
                    except Exception:
                        pass
                    try:
                        from .selection import clear_selection

                        clear_selection()
                    except Exception:
                        pass
                raise DataMondoError("Your DataMondo session expired. Sign in again.") from None
            if status in {403, 404}:
                raise DataMondoError(
                    "You do not have access to this workspace or chat. Refresh your access and try again."
                ) from None
            if status == 409:
                raise DataMondoError("This chat action conflicts with a recent update. Refresh and retry.") from None
            raise DataMondoError(f"DataMondo request failed (HTTP {status}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise DataMondoError("DataMondo is unavailable. Check your connection and try again.") from None
        if status == 204 or not raw:
            return None
        if "text/event-stream" in content_type.lower():
            # Return only to the immediate caller in memory; never log or expose the
            # stream. The human-message method checks for the backend save receipt.
            return raw
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise DataMondoError("DataMondo returned an unreadable response.") from None

    def session(self) -> dict[str, Any]:
        return self.request("GET", "auth/session")

    def workspaces(self) -> list[dict[str, Any]]:
        result = self.request("GET", "workspaces")
        return result.get("data", [])

    def projects(self, workspace: dict[str, Any]) -> list[dict[str, Any]]:
        headers = _workspace_headers(workspace)
        result = self.request("GET", "projects", headers=headers)
        return result.get("data", [])

    def chats(
        self,
        workspace: dict[str, Any],
        *,
        project_id: str | None = None,
        team_id: str | None = None,
    ) -> list[dict[str, Any]]:
        result = self.request(
            "GET",
            "chat/conversations",
            query={
                "organization_id": _organization_id(workspace),
                "team_id": team_id,
                "project_id": project_id,
                "limit": 100,
                "offset": 0,
            },
        )
        return result.get("items", [])

    def create_chat(
        self,
        workspace: dict[str, Any],
        title: str,
        *,
        project_id: str | None = None,
        team_id: str | None = None,
    ) -> dict[str, Any]:
        if workspace.get("scope") != "organization":
            raise DataMondoError("Shared chats require an organization workspace")
        return self.request(
            "POST",
            "chat/conversations",
            body={
                "organization_id": _organization_id(workspace),
                "team_id": team_id,
                "project_id": project_id,
                "title": title,
            },
        )

    def messages(self, workspace: dict[str, Any], conversation_id: str, team_id=None):
        result = self.request(
            "GET",
            f"chat/conversations/{conversation_id}/messages",
            query={"organization_id": _organization_id(workspace), "team_id": team_id, "limit": 100},
        )
        return result.get("items", [])

    def participants(self, workspace: dict[str, Any], conversation_id: str, team_id=None):
        result = self.request(
            "GET",
            f"chat/conversations/{conversation_id}/participants",
            query={"organization_id": _organization_id(workspace), "team_id": team_id},
        )
        return result.get("items", [])

    def teammates(self, workspace: dict[str, Any], team_id=None, query=""):
        if workspace.get("scope") != "organization":
            return []
        result = self.request(
            "GET",
            "chat/teammates",
            query={"organization_id": _organization_id(workspace), "team_id": team_id, "query": query},
        )
        return result.get("items", [])

    def add_participant(
        self,
        workspace: dict[str, Any],
        conversation_id: str,
        user_id: str,
        *,
        team_id=None,
        share_history=False,
    ):
        return self.request(
            "POST",
            f"chat/conversations/{conversation_id}/participants",
            query={"organization_id": _organization_id(workspace), "team_id": team_id},
            body={"user_id": user_id, "role": "editor", "share_history": share_history},
        )

    def send_human_message(
        self,
        workspace: dict[str, Any],
        conversation_id: str,
        content: str,
        *,
        team_id=None,
        mentioned_user_ids: list[str] | None = None,
    ):
        # This route mode persists an explicitly shared user message without inference or credits.
        import secrets

        result = self.request(
            "POST",
            f"chat/conversations/{conversation_id}/messages",
            query={"organization_id": _organization_id(workspace), "team_id": team_id},
            headers={"Idempotency-Key": secrets.token_urlsafe(24)},
            body={
                "content": content,
                "response_mode": "human",
                "mentioned_user_ids": mentioned_user_ids or [],
            },
        )
        if not isinstance(result, bytes) or b'"delivery_status":"human_message_saved"' not in result:
            raise DataMondoError(
                "DataMondo did not confirm saving this message. Check the shared chat before retrying."
            )


def _organization_id(workspace: dict[str, Any]) -> str | None:
    if workspace.get("scope") != "organization":
        return None
    # Chat routes take the local organization UUID. The historical workspace
    # header uses a Clerk ID for legacy identities and a local ID for native ones.
    return str(workspace.get("workspace_id"))


def _workspace_headers(workspace: dict[str, Any]) -> dict[str, str]:
    if workspace.get("scope") == "organization":
        return {
            "X-DataMondo-Organization-Id": str(
                workspace.get("clerk_organization_id") or workspace.get("workspace_id", "")
            )
        }
    return {"X-DataMondo-Personal-Workspace-Id": str(workspace.get("workspace_id", ""))}
