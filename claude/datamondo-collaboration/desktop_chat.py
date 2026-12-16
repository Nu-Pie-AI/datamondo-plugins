"""Authenticated PySide6 desktop window for DataMondo shared chats."""

from __future__ import annotations

import os
import queue
import re
import sys
import threading
from pathlib import Path
from datetime import datetime

import dm_shared  # noqa: F401  (loads the installer's private Python packages first)
from PySide6.QtCore import QSettings, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout

from datamondo_panel_adapter import ChatWindow, QSS
from dm_shared.api import DataMondoApi, DataMondoError
from dm_shared.auth import send_email_code, sign_in, sign_in_with_email_code, sign_out
from dm_shared.codex_threads import list_codex_threads
from dm_shared.credentials import delete_bearer, read_bearer
from dm_shared.codex_sessions import list_codex_sessions
from dm_shared.assistant_sessions import list_sessions as list_assistant_sessions
from dm_shared.assistant_reply_sync import (
    baseline as baseline_assistant_sync,
    configure as configure_assistant_sync,
    load_host_state,
    select_session as select_assistant_session,
    set_enabled as set_assistant_sync_enabled,
)
from dm_shared.reply_sync import (
    disable_reply_sync,
    enable_reply_sync,
    load_reply_sync_state,
    select_codex_session,
)
from dm_shared.selection import clear_selection, load_selection, save_selection
from dm_shared.bridge import (
    MAX_SHARED_FILES,
    PERSONAL_CHAT_CONVERT,
    PERSONAL_CHAT_NO_PROJECT,
    PERSONAL_CHAT_PRIVATE,
    default_download_folder,
    read_shared_file,
)


def visible_workspaces(workspaces: list[dict]) -> list[dict]:
    """Organization members see only their organization workspaces.

    Shared chats live in organization workspaces, so a personal workspace is
    only listed for people who belong to no organization.
    """
    organizations = [item for item in workspaces if item.get("scope") == "organization"]
    return organizations or list(workspaces)


class SharedChatWindow(ChatWindow):
    """Qt presentation connected to DataMondo's existing first-party chat API."""

    def __init__(self):
        self.api: DataMondoApi | None = None
        self.current_user_id: str | None = None
        self.current_user_name = "You"
        self.workspaces: list[dict] = []
        self.projects: list[dict] = []
        self.chats_data: list[dict] = []
        self.current_workspace: dict | None = None
        self.current_chat: dict | None = None
        self.current_team_id: str | None = None
        self.project_by_title: dict[str, dict | None] = {}
        self.workspace_by_title: dict[str, dict] = {}
        self.chat_by_title: dict[str, dict] = {}
        self.member_by_title: dict[str, dict] = {}
        self.latest_message_id: str | None = None
        self._known_message_ids: set[str] = set()
        self.messages_loaded_chat_id: str | None = None
        self._queue: queue.Queue = queue.Queue()
        self._active_tasks: set[str] = set()
        self._reply_sync_state = load_reply_sync_state()
        self._theme_settings = QSettings("DataMondo", "SharedChat")
        saved_theme = str(self._theme_settings.value("theme", "dark"))

        asset = os.path.join(os.path.dirname(__file__), "assets", "datamondo-logo-favicon.png")
        super().__init__(me="You", logo_path=asset)
        if os.path.isfile(asset):
            self.setWindowIcon(QIcon(asset))

        self.google_sign_in_requested.connect(lambda: self._start_login("google"))
        self.microsoft_sign_in_requested.connect(lambda: self._start_login("microsoft"))
        self.email_code_requested.connect(self._send_email_code)
        self.email_code_submitted.connect(self._verify_email_code)
        self._email_challenge: tuple[str, str] | None = None
        self.sign_out_requested.connect(self._sign_out)
        self.quit_requested.connect(self._quit_panel)
        self.workspace_changed.connect(self._workspace_changed)
        self.project_changed.connect(self._project_changed)
        self.chat_selected.connect(self._chat_selected)
        self.refresh_requested.connect(self._load_chats)
        self.new_chat_requested.connect(self._create_chat)
        self.invite_requested.connect(self._invite)
        self.send_requested.connect(self._send_message)
        self._shared_files: dict[str, str] = {}
        self.attach_requested.connect(self._choose_files)
        self.file_requested.connect(self._save_shared_file)
        self.reply_sync_toggled.connect(self._reply_sync_toggled)
        self.codex_session_changed.connect(self._codex_session_changed)
        self.codex_sessions_refresh_requested.connect(self._refresh_codex_sessions)
        self.assistant_session_changed.connect(self._assistant_session_changed)
        self.assistant_sessions_refresh_requested.connect(self._refresh_assistant_sessions)
        self.assistant_sync_toggled.connect(self._assistant_sync_toggled)
        self.theme_toggle_requested.connect(self._toggle_theme)
        self.set_theme(saved_theme)

        self._queue_timer = QTimer(self)
        self._queue_timer.timeout.connect(self._poll_queue)
        self._queue_timer.start(100)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_selected_chat)
        # Keep teammate messages reasonably fresh without repeatedly rebuilding
        # the transcript or flashing the syncing status.
        self._refresh_timer.start(15000)
        self._refresh_codex_sessions()
        self._refresh_assistant_sessions("claude-code")
        self._refresh_assistant_sessions("antigravity")
        self._load_local_session()

    def _refresh_assistant_sessions(self, host: str):
        key = f"assistant-sessions:{host}"
        if key in self._active_tasks:
            return
        self._run_async(
            lambda: list_assistant_sessions(host),
            "",
            lambda rows: self._apply_assistant_sessions(host, rows),
            key=key,
            show_status=False,
        )

    def _apply_assistant_sessions(self, host: str, rows):
        state = load_host_state(host)
        prepared = []
        for row in rows or []:
            session_id = str(row.get("session_id") or "")
            if not session_id:
                continue
            label = str(row.get("title") or "Untitled conversation").strip()
            workspace = str(row.get("workspace") or host).strip()
            stamp = self._format_stamp(row.get("seen_at"))
            suffix = session_id[-8:]
            details = " · ".join(part for part in (workspace, stamp, suffix) if part)
            prepared.append((session_id, f"{label} — {details}"))
        selected = state.get("session_id")
        if selected and selected not in {session_id for session_id, _label in prepared}:
            prepared.append((selected, f"Previously selected conversation — {selected[-8:]}"))
        available = bool(self.api and self.current_user_id and self.messages_loaded_chat_id)
        self.set_assistant_sessions(host, prepared, selected, enabled=state["enabled"], available=available)

    def _assistant_session_changed(self, host: str, session_id: str):
        try:
            select_assistant_session(host, session_id or None)
            state = load_host_state(host)
            title = "Antigravity" if host == "antigravity" else "Claude Code"
            if state["enabled"] and session_id and self.current_chat and self.messages_loaded_chat_id == str(self.current_chat.get("id")):
                configure_assistant_sync(host, str(self.current_chat["id"]), self.latest_message_id, session_id)
            self._refresh_assistant_sessions(host)
            if not session_id:
                self.set_status(f"Choose a {title} conversation to enable reply sync")
            elif not self.current_chat or self.messages_loaded_chat_id != str(self.current_chat.get("id")):
                self.set_status("Select a DataMondo chat and wait for messages to load before enabling reply sync")
            elif state["enabled"]:
                self.set_status(f"New replies will appear in {title} after its next prompt")
            else:
                self.set_status(f"{title} conversation selected for reply sync")
        except Exception:
            self.set_status("Could not save the selected assistant conversation")

    def _assistant_sync_toggled(self, host: str, enabled: bool):
        try:
            if not enabled:
                set_assistant_sync_enabled(host, False)
                self.set_status("Assistant reply sync is off")
                return
            session_id = load_host_state(host).get("session_id")
            if not session_id:
                self.set_status("Select an assistant conversation first")
                self._apply_assistant_sessions(host, list_assistant_sessions(host))
                self._refresh_assistant_sessions(host)
                return
            if not self.current_chat or self.messages_loaded_chat_id != str(self.current_chat.get("id")):
                self.set_status("Select a DataMondo chat and wait for messages to load first")
                self._apply_assistant_sessions(host, list_assistant_sessions(host))
                return
            configure_assistant_sync(host, str(self.current_chat["id"]), self.latest_message_id, session_id)
            self.set_status(f"New replies will appear in {host} after its next prompt")
        except Exception:
            self.set_status("Could not save assistant reply-sync preference")

    def _refresh_codex_sessions(self):
        if "codex-sessions" in self._active_tasks:
            return
        self.refresh_codex_sessions.setEnabled(False)
        self._run_async(
            lambda: {
                "threads": list_codex_threads(),
                "observed": list_codex_sessions(),
            },
            "",
            self._apply_codex_sessions,
            key="codex-sessions",
            show_status=False,
        )

    def _apply_codex_sessions(self, result):
        self.refresh_codex_sessions.setEnabled(True)
        state = load_reply_sync_state()
        selected = state.get("codex_session_id") or self.selected_codex_session()
        threads = result.get("threads")
        from_app_server = isinstance(threads, list)
        rows = threads if from_app_server else []
        known_ids = {row.get("session_id") for row in rows}

        # Use hook-observed IDs only as a fallback when Codex app-server is
        # unavailable; the app-server list is the authoritative titled list.
        if not from_app_server:
            for row in result.get("observed") or []:
                if row.get("session_id") in known_ids:
                    continue
                rows.append({
                    "session_id": row["session_id"],
                    "title": "Recent Codex conversation",
                    "project": row.get("project") or "Codex",
                    "updated_at": row.get("seen_at") or "",
                })
                known_ids.add(row["session_id"])

        if selected and selected not in known_ids:
            rows.append({
                "session_id": selected,
                "title": "Previously selected Codex conversation",
                "project": "Codex",
                "updated_at": "",
            })

        prepared = []
        for row in rows:
            session_id = str(row.get("session_id") or "")
            if not session_id:
                continue
            title = str(row.get("title") or "Untitled Codex chat").strip()
            project = str(row.get("project") or "Codex").strip()
            stamp = self._format_stamp(row.get("updated_at"))
            context = " · ".join(value for value in (project, stamp) if value)
            label = f"{title} — {context}" if context else title
            prepared.append((session_id, label, session_id[-8:]))

        label_counts = {}
        for _session_id, label, _suffix in prepared:
            label_counts[label] = label_counts.get(label, 0) + 1
        display_rows = [
            (session_id, f"{label} · {suffix}" if label_counts[label] > 1 else label)
            for session_id, label, suffix in prepared
        ]
        tooltip = (
            "Codex chat titles, project folders, and recent activity are read from the local Codex app-server. "
            "No conversation messages are requested."
            if from_app_server
            else "Codex app-server is unavailable. Showing conversations observed by the local hook; project and short ID help distinguish them."
        )
        self.set_codex_sessions(display_rows, selected, tooltip=tooltip)

    def _codex_session_changed(self, session_id: str):
        try:
            select_codex_session(session_id or None)
            state = load_reply_sync_state()
            if not session_id:
                if state["enabled"]:
                    disable_reply_sync()
                self.set_reply_sync(False, bool(self.api and self.messages_loaded_chat_id))
                self.set_status("Choose a Codex conversation before enabling reply sync")
                return
            if state["enabled"] and self.current_chat and self.messages_loaded_chat_id == str(self.current_chat.get("id")):
                enable_reply_sync(str(self.current_chat["id"]), self.latest_message_id, session_id)
            state = load_reply_sync_state()
            available = bool(
                self.api
                and self.current_user_id
                and self.current_chat
                and self.messages_loaded_chat_id == str(self.current_chat.get("id"))
            )
            self.set_reply_sync(state["enabled"], available)
            self.set_status("Replies will sync only to this Codex conversation on its next prompt")
        except Exception:
            self.set_status("Could not save the selected Codex conversation")

    @staticmethod
    def _safe_error(exc: Exception) -> str:
        """Return a short UI error without leaking bearer or OAuth-like values."""
        message = str(exc).strip() or "DataMondo could not complete that action."
        message = re.sub(r"(?i)bearer\s+[^\s,;]+", "Bearer [hidden]", message)
        message = re.sub(r"\bdm_(?:desk|code)_[A-Za-z0-9_-]+", "[hidden]", message)
        return message[:240]

    def _toggle_theme(self):
        next_theme = "light" if self.theme == "dark" else "dark"
        self._theme_settings.setValue("theme", next_theme)
        self._theme_settings.sync()
        self.set_theme(next_theme)

    def _run_async(
        self,
        action,
        message: str,
        on_success=None,
        *,
        key: str | None = None,
        show_status: bool = True,
    ):
        if key and key in self._active_tasks:
            return
        if key:
            self._active_tasks.add(key)
        if show_status and message:
            self.set_status(message, syncing=True)

        def worker():
            try:
                self._queue.put(("ok", action(), on_success, key, show_status))
            except Exception as exc:
                self._queue.put(("error", self._safe_error(exc), None, key, show_status))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self):
        try:
            while True:
                kind, value, callback, key, show_status = self._queue.get_nowait()
                if key:
                    self._active_tasks.discard(key)
                if key == "codex-sessions":
                    self.refresh_codex_sessions.setEnabled(True)
                if kind == "error":
                    if "session expired" in value.casefold():
                        self.api = None
                        self.set_authenticated(False)
                        self.set_reply_sync(False, False)
                    self.set_error(value)
                    continue
                try:
                    if callback:
                        callback(value)
                    elif show_status:
                        self.set_status("Up to date")
                except Exception as exc:
                    self.set_error(self._safe_error(exc))
        except queue.Empty:
            pass

    def _load_local_session(self):
        try:
            token = read_bearer()
            if not token:
                self.set_authenticated(False)
                self.set_status("Sign in to DataMondo")
                return
            self.api = DataMondoApi(token_getter=lambda: token)
            self._run_async(self._fetch_workspaces, "Checking DataMondo session…", self._apply_workspaces, key="session")
        except Exception as exc:
            self.set_authenticated(False)
            self.set_status(self._safe_error(exc))

    def _start_login(self, provider: str):
        def worker():
            try:
                profile = sign_in(provider)
                self._queue.put(("ok", profile, self._after_login, None, True))
            except Exception as exc:
                self._queue.put(("error", self._safe_error(exc), None, None, True))

        self.set_status(f"Starting {provider.title()} sign-in…", syncing=True)
        threading.Thread(target=worker, daemon=True).start()

    def _send_email_code(self, email: str):
        def worker():
            try:
                challenge = send_email_code(email)
                self._queue.put(("ok", (email, challenge), self._on_email_code_sent, None, True))
            except Exception as exc:
                self._queue.put(("error", self._safe_error(exc), None, None, True))

        self.set_status("Sending a sign-in code…", syncing=True)
        threading.Thread(target=worker, daemon=True).start()

    def _on_email_code_sent(self, sent):
        self._email_challenge = sent
        self.show_email_code_entry(True)
        self.set_status(f"Code sent to {sent[0]}. It expires in 10 minutes.")

    def _verify_email_code(self, email: str, code: str):
        challenge = self._email_challenge
        if not challenge or challenge[0].casefold() != email.strip().casefold():
            self.show_email_code_entry(False)
            self.set_status("Request a code for this email first.")
            return

        def worker():
            try:
                profile = sign_in_with_email_code(challenge[0], challenge[1], code)
                self._queue.put(("ok", profile, self._after_email_login, None, True))
            except Exception as exc:
                self._queue.put(("error", self._safe_error(exc), None, None, True))

        self.set_status("Signing in…", syncing=True)
        threading.Thread(target=worker, daemon=True).start()

    def _after_email_login(self, profile):
        self._email_challenge = None
        self.show_email_code_entry(False)
        self._after_login(profile)

    def _after_login(self, _profile):
        try:
            self.api = DataMondoApi()
            self._run_async(self._fetch_workspaces, "Loading authorized workspaces…", self._apply_workspaces, key="session")
        except Exception as exc:
            self.set_status(self._safe_error(exc))

    def _sign_out(self):
        answer = QMessageBox.question(
            self,
            "Sign out",
            "Sign out of DataMondo on this device?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        api = self.api

        def worker():
            try:
                sign_out(api)
                self._queue.put(("ok", None, lambda _result: self._after_sign_out(), None, True))
            except Exception:
                clear_selection()
                try:
                    delete_bearer()
                except Exception:
                    pass
                self._queue.put((
                    "error",
                    "Server revocation could not be confirmed. The local credential was removed; sign in again when online.",
                    None,
                    None,
                    True,
                ))

        self.set_status("Revoking this device session…", syncing=True)
        threading.Thread(target=worker, daemon=True).start()

    def _quit_panel(self):
        if self.composer_text().strip():
            answer = QMessageBox.question(
                self,
                "Quit DataMondo",
                "Close the panel and discard the unsent message? You will stay signed in.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self.close()

    def _after_sign_out(self):
        try:
            disable_reply_sync()
        except Exception:
            pass
        for host in ("claude-code", "antigravity"):
            try:
                set_assistant_sync_enabled(host, False)
            except Exception:
                pass
        clear_selection()
        self.api = None
        self.current_user_id = None
        self.current_user_name = "You"
        self.workspaces = []
        self.projects = []
        self.chats_data = []
        self.current_workspace = None
        self.current_chat = None
        self.current_team_id = None
        self.latest_message_id = None
        self.messages_loaded_chat_id = None
        self._refresh_assistant_sessions("claude-code")
        self._refresh_assistant_sessions("antigravity")
        self.workspace_by_title.clear()
        self.project_by_title.clear()
        self.chat_by_title.clear()
        self.set_authenticated(False)
        self.set_workspaces([])
        self.set_projects([])
        self.set_chats([])
        self.clear_messages()
        self.set_reply_sync(False, False)
        self.title.setText("Select a chat")
        self.set_status("Signed out. The saved credential was removed from the OS store.")

    def _fetch_workspaces(self):
        if self.api is None:
            raise DataMondoError("Sign in to DataMondo first")
        return {"profile": self.api.session(), "workspaces": self.api.workspaces()}

    def _apply_workspaces(self, result):
        self.set_authenticated(True)
        profile = result.get("profile") or {}
        self.current_user_id = str(profile.get("userId") or "") or None
        self.current_user_name = str(profile.get("displayName") or profile.get("name") or "You")
        self.set_profile(self.current_user_name)
        self.workspaces = visible_workspaces(result.get("workspaces") or [])
        self.workspace_by_title = {}
        for workspace in self.workspaces:
            title = str(workspace.get("name") or "Workspace")
            while title in self.workspace_by_title:
                title = f"{title} · {str(workspace.get('workspace_id', ''))[:8]}"
            self.workspace_by_title[title] = workspace
        names = list(self.workspace_by_title)
        previous = load_selection()
        selected = next(
            (name for name, item in self.workspace_by_title.items() if previous and item.get("workspace_id") == previous.get("workspace_id")),
            names[0] if names else "",
        )
        self.set_workspaces(names, selected)
        self._workspace_changed(selected)
        if not names:
            self.set_status("No authorized DataMondo workspaces")

    def _workspace_changed(self, title: str):
        if self.api is None:
            return
        self.current_workspace = self.workspace_by_title.get(title)
        if not self.current_workspace:
            return
        workspace = self.current_workspace
        workspace_id = str(workspace.get("workspace_id") or "")
        self._run_async(
            lambda: self.api.projects(workspace),
            "Loading authorized projects…",
            lambda projects: self._apply_projects_for(workspace_id, projects),
            key=f"projects:{workspace_id}",
        )

    def _apply_projects_for(self, workspace_id: str, projects):
        if not self.current_workspace or str(self.current_workspace.get("workspace_id") or "") != workspace_id:
            return
        self._apply_projects(projects)

    def _apply_projects(self, projects):
        self.projects = projects or []
        self.project_by_title = {"All accessible chats": None}
        for project in self.projects:
            name = project.get("name", "Project")
            team = " · team" if project.get("team_id") else ""
            title = f"{name}{team}"
            while title in self.project_by_title and self.project_by_title[title] is not project:
                title += f" · {str(project.get('id', ''))[:8]}"
            self.project_by_title[title] = project
        names = list(self.project_by_title)
        previous = load_selection()
        selected = next(
            (name for name, project in self.project_by_title.items() if project and previous and project.get("id") == previous.get("project_id")),
            "All accessible chats",
        )
        self.set_projects(names, selected)
        self._project_changed(selected)

    def _project_changed(self, title: str):
        project = self.project_by_title.get(title)
        self.current_team_id = project.get("team_id") if project else None
        self._load_chats()

    def _load_chats(self):
        if self.api is None or self.current_workspace is None:
            return
        selected_project = self.project_by_title.get(self.project.currentText())
        workspace = self.current_workspace
        projects = list(self.projects)

        def fetch_chats():
            if selected_project:
                return self.api.chats(
                    workspace,
                    project_id=selected_project.get("id"),
                    team_id=selected_project.get("team_id"),
                )
            unique = {chat["id"]: chat for chat in self.api.chats(workspace)}
            for project in projects:
                for chat in self.api.chats(workspace, project_id=project.get("id"), team_id=project.get("team_id")):
                    unique[chat["id"]] = chat
            return list(unique.values())

        self.current_team_id = selected_project.get("team_id") if selected_project else None
        workspace_id = str(workspace.get("workspace_id") or "")
        project_id = str(selected_project.get("id") or "") if selected_project else "all"
        request_key = f"chats:{workspace_id}:{project_id}"
        self._run_async(
            fetch_chats,
            "Loading shared chats…",
            lambda chats: self._apply_chats_for(workspace_id, project_id, chats),
            key=request_key,
        )

    def _apply_chats_for(self, workspace_id: str, project_id: str, chats):
        if not self.current_workspace or str(self.current_workspace.get("workspace_id") or "") != workspace_id:
            return
        selected_project = self.project_by_title.get(self.project.currentText())
        selected_id = str(selected_project.get("id") or "") if selected_project else "all"
        if selected_id != project_id:
            return
        self._apply_chats(chats)

    def _apply_chats(self, chats):
        self.chats_data = chats or []
        self.chat_by_title = {}
        ordered = sorted(self.chats_data, key=lambda item: item.get("updated_at") or "", reverse=True)
        for chat in ordered:
            title = str(chat.get("title") or "Untitled chat")
            while title in self.chat_by_title:
                title = f"{title} · {str(chat.get('id', ''))[:8]}"
            self.chat_by_title[title] = chat
        previous = load_selection()
        selected = None
        if previous and self.current_workspace and previous.get("workspace_id") == self.current_workspace.get("workspace_id"):
            selected = next((title for title, chat in self.chat_by_title.items() if chat.get("id") == previous.get("chat_id")), None)
        previews = []
        for title, chat in self.chat_by_title.items():
            last = (
                chat.get("last_message")
                or chat.get("last_message_content")
                or chat.get("recent_message")
                or chat.get("latest_message")
                or ""
            )
            if isinstance(last, dict):
                preview = str(last.get("content") or last.get("text") or "")
                author = last.get("author") or {}
                author_name = str(author.get("display_name") or last.get("author_name") or "")
                if author_name:
                    preview = f"{author_name}: {preview}"
                stamp_value = last.get("created_at") or last.get("updated_at") or chat.get("updated_at")
            else:
                preview = str(last)
                stamp_value = chat.get("last_message_at") or chat.get("updated_at")
            preview = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", preview)
            preview = re.sub(r"[*_~`]+", "", preview)
            preview = re.sub(r"\s+", " ", preview).strip()
            if chat.get("kind") == "personal":
                preview = "Personal · only you" + (f" · {preview}" if preview else "")
            unread = bool(
                chat.get("is_unread")
                or chat.get("unread")
                or (chat.get("unread_count") or 0)
            )
            previews.append((title, preview[:100], self._format_chat_time(stamp_value), unread))
        self.set_chats(previews, selected)
        if selected:
            self._chat_selected(selected)
        else:
            self.current_chat = None
            self.clear_messages()
            self.title.setText("Choose a chat to get started")
            self.set_reply_sync(False, False)
            if previews:
                self._chat_selected(previews[0][0])
            else:
                self.set_status("No shared chats available in this selection")

    def _chat_selected(self, title: str):
        self.current_chat = self.chat_by_title.get(title)
        if not self.current_chat:
            return
        self.current_team_id = self.current_chat.get("team_id")
        self.title.setText(str(self.current_chat.get("title") or "Shared chat"))
        self.set_member_count(None)
        self.chat_participants = []
        self.set_mention_names([])
        if self.current_workspace:
            save_selection(self.current_workspace, self.current_chat)
            chat_id = str(self.current_chat.get("id") or "")
            workspace = self.current_workspace
            team_id = self.current_team_id
            api = self.api
            if api and chat_id:
                self._run_async(
                    lambda: api.participants(workspace, chat_id, team_id),
                    "",
                    lambda rows: self._apply_member_count(chat_id, rows),
                    key=f"participants:{chat_id}",
                    show_status=False,
                )
        self._load_messages()

    def _apply_member_count(self, chat_id: str, rows):
        if self.current_chat and str(self.current_chat.get("id")) == chat_id:
            self.set_member_count(len(rows or []))
            self.chat_participants = [row for row in rows or [] if row.get("user_id")]
            self.set_mention_names(
                self._display_name(row)
                for row in self.chat_participants
                if str(row.get("user_id")) != str(self.current_user_id or "")
            )

    @staticmethod
    def _display_name(row) -> str:
        return re.sub(r"\s+", " ", str(row.get("display_name") or "Teammate")).strip()

    def _mentioned_user_ids(self, content: str) -> list[str]:
        """Members whose "@Display Name" appears in the message, for notifications."""
        mentioned: list[str] = []
        for row in getattr(self, "chat_participants", []):
            user_id = str(row.get("user_id") or "")
            if not user_id or user_id == str(self.current_user_id or "") or user_id in mentioned:
                continue
            name = self._display_name(row)
            if re.search(rf"(?<![\w.+-])@{re.escape(name)}(?![\w])", content, re.IGNORECASE):
                mentioned.append(user_id)
        return mentioned[:20]

    def _refresh_participants(self):
        if not self.api or not self.current_workspace or not self.current_chat:
            return
        api, workspace, team_id = self.api, self.current_workspace, self.current_team_id
        chat_id = str(self.current_chat.get("id") or "")
        self._run_async(
            lambda: api.participants(workspace, chat_id, team_id),
            "",
            lambda rows: self._apply_member_count(chat_id, rows),
            key=f"participants:{chat_id}",
            show_status=False,
        )

    @staticmethod
    def _format_chat_time(value):
        if not value:
            return ""
        try:
            stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if stamp.tzinfo:
                stamp = stamp.astimezone()
            now = datetime.now().astimezone()
            if stamp.date() == now.date():
                return stamp.strftime("%I:%M %p").lstrip("0")
            if (now.date() - stamp.date()).days == 1:
                return "Yesterday"
            return stamp.strftime("%b %d").replace(" 0", " ")
        except (TypeError, ValueError):
            return ""

    def _load_messages(self):
        if self.api is None or self.current_workspace is None or self.current_chat is None:
            return
        chat_id = str(self.current_chat.get("id"))
        self.messages_loaded_chat_id = None
        self._known_message_ids.clear()
        self.set_reply_sync(False, False)
        self._refresh_assistant_sessions("claude-code")
        self._refresh_assistant_sessions("antigravity")
        api, workspace, chat, team_id = self.api, self.current_workspace, self.current_chat, self.current_team_id
        self._run_async(
            lambda: api.messages(workspace, chat["id"], team_id),
            "Syncing…",
            lambda rows: self._show_messages_for(chat_id, rows),
            key=f"messages:{chat_id}",
        )

    @staticmethod
    def _format_stamp(value):
        if not value:
            return ""
        try:
            stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if stamp.tzinfo:
                stamp = stamp.astimezone()
            return stamp.strftime("%I:%M %p").lstrip("0")
        except (TypeError, ValueError):
            return ""

    def _show_messages_for(self, chat_id: str, rows):
        if not self.current_chat or str(self.current_chat.get("id")) != chat_id:
            return
        rows = rows or []
        self.clear_messages()
        self._known_message_ids = {
            str(row.get("id")) for row in rows if row.get("id")
        }
        self.latest_message_id = str(rows[-1].get("id")) if rows and rows[-1].get("id") else None
        self.messages_loaded_chat_id = chat_id
        for row in rows:
            self._append_message_row(row)

        state = load_reply_sync_state()
        if state["enabled"] and state.get("chat_id") != chat_id:
            try:
                enable_reply_sync(chat_id, self.latest_message_id, state.get("codex_session_id"))
            except Exception:
                self.set_status("Could not update the local reply-sync cursor")
        state = load_reply_sync_state()
        available = bool(self.api and self.current_user_id and self.messages_loaded_chat_id == chat_id)
        if state["enabled"] and not state.get("codex_session_id"):
            disable_reply_sync()
            state = load_reply_sync_state()
        self.set_reply_sync(state["enabled"], available)
        for host in ("claude-code", "antigravity"):
            assistant_state = load_host_state(host)
            if assistant_state["enabled"] and assistant_state.get("chat_id") != chat_id:
                try:
                    baseline_assistant_sync(host, chat_id, rows)
                except Exception:
                    pass
            self._refresh_assistant_sessions(host)
        self.set_status("Up to date")

    def _append_message_row(self, row, *, scroll_to_bottom=True):
        author_data = row.get("author") or {}
        author_id = author_data.get("user_id") or row.get("author_user_id")
        mine = bool(self.current_user_id and author_id and str(author_id) == self.current_user_id)
        author = str(author_data.get("display_name") or row.get("role", "Message").title())
        if mine and (not author or author.casefold() in {"user", "you", "message"}):
            author = self.current_user_name
        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        source = str(
            row.get("source")
            or row.get("assistant_source")
            or row.get("client")
            or metadata.get("source")
            or metadata.get("assistant")
            or ""
        ).casefold()
        via = {
            "claude": "Claude Code",
            "claude-code": "Claude Code",
            "antigravity": "Antigravity",
            "codex": "Codex",
        }.get(source, "")
        grouping_key = str(author_id or author)
        text = str(row.get("content") or "")
        message_id = str(row.get("id") or "")
        files = []
        for index, item in enumerate(row.get("attachments") or []):
            if not isinstance(item, dict):
                continue
            name = str(item.get("filename") or "file")
            key = f"{message_id}|{index}"
            self._shared_files[key] = name
            files.append((name, key))
        self.add_message(
            author,
            text,
            self._format_stamp(row.get("created_at")),
            mine=mine,
            grouping_key=grouping_key,
            scroll_to_bottom=scroll_to_bottom,
            via=via,
            files=files,
        )

    def _save_shared_file(self, key: str):
        name = self._shared_files.get(key)
        if not name or self.api is None or self.current_workspace is None or self.current_chat is None:
            return
        message_id, _, index_text = key.rpartition("|")
        folder = default_download_folder()
        folder.mkdir(parents=True, exist_ok=True)
        path, _filter = QFileDialog.getSaveFileName(self, "Save shared file", str(folder / name))
        if not path:
            return
        api, workspace = self.api, self.current_workspace
        chat_id, team_id = str(self.current_chat["id"]), self.current_team_id

        def download():
            data = api.download_attachment(workspace, chat_id, message_id, int(index_text), team_id)
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return str(target)

        self._run_async(download, f"Downloading {name}…", lambda saved: self.set_status(f"Saved {name} to {saved}"))

    def _sync_messages_for(self, chat_id: str, rows):
        if not self.current_chat or str(self.current_chat.get("id")) != chat_id:
            return
        if self.messages_loaded_chat_id != chat_id:
            self._show_messages_for(chat_id, rows)
            return

        rows = rows or []
        scrollbar = self.scroll.verticalScrollBar()
        follow_latest = scrollbar.maximum() - scrollbar.value() <= 16
        appended = False
        for row in rows:
            message_id = str(row.get("id") or "")
            if not message_id or message_id in self._known_message_ids:
                continue
            self._known_message_ids.add(message_id)
            self._append_message_row(row, scroll_to_bottom=False)
            appended = True
        if rows and rows[-1].get("id"):
            self.latest_message_id = str(rows[-1]["id"])
        if appended and follow_latest:
            QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()))

    def _reply_sync_toggled(self, enabled: bool):
        if not enabled:
            try:
                disable_reply_sync()
                self.set_status("Automatic Codex reply sync is off")
            except Exception:
                state = load_reply_sync_state()
                self.set_reply_sync(state["enabled"], bool(self.messages_loaded_chat_id))
                self.set_status("Could not update the local reply-sync setting")
            return
        codex_session_id = self.selected_codex_session()
        if not codex_session_id:
            self.set_reply_sync(False, bool(self.api and self.messages_loaded_chat_id))
            self.set_status("Choose a Codex conversation first")
            return
        if not self.current_chat or self.messages_loaded_chat_id != str(self.current_chat.get("id")):
            self.set_reply_sync(False, False)
            self.set_status("Select a chat and wait for its messages to load first")
            return
        try:
            enable_reply_sync(str(self.current_chat["id"]), self.latest_message_id, codex_session_id)
            self.set_status("New replies will appear in this Codex conversation after its next prompt")
        except Exception:
            self.set_reply_sync(False, True)
            self.set_status("Could not save the local reply-sync preference")

    def _create_chat(self):
        if self.api is None or self.current_workspace is None:
            QMessageBox.information(self, "Sign in first", "Sign in to DataMondo and choose an organization workspace.")
            return
        if self.current_workspace.get("scope") != "organization":
            QMessageBox.information(self, "Organization workspace required", "Shared chats can be created in an organization workspace.")
            return
        project = self.project_by_title.get(self.project.currentText())
        if not project or not project.get("id"):
            # Chats without a project never appear in the DataMondo web or desktop app.
            QMessageBox.information(
                self,
                "Choose a project",
                "Choose a project above before creating a shared chat, so it also appears in the DataMondo web and desktop apps.",
            )
            return
        title, accepted = QInputDialog.getText(self, "New shared chat", "Chat name:")
        if not accepted or not title.strip():
            return
        api, workspace = self.api, self.current_workspace
        self._run_async(
            lambda: api.create_chat(workspace, title.strip(), project_id=project["id"]),
            "Creating shared chat…",
            self._created_chat,
        )

    def _created_chat(self, chat):
        self.current_chat = chat
        self.current_team_id = chat.get("team_id")
        if self.current_workspace:
            save_selection(self.current_workspace, chat)
        self.set_status(f"Created shared chat: {chat.get('title', 'New chat')}")
        self._load_chats()

    def _invite(self):
        if self.api is None or self.current_workspace is None or self.current_chat is None:
            QMessageBox.information(self, "Choose a chat", "Select a chat before inviting a teammate.")
            return
        chat = self.current_chat
        if chat.get("kind") == "personal":
            self._invite_from_personal(chat)
            return
        self._open_invite(chat)

    def _invite_from_personal(self, chat):
        """Personal chats are owner-only; inviting turns them into a shared copy first."""
        if chat.get("is_private"):
            QMessageBox.information(self, "Private chat", PERSONAL_CHAT_PRIVATE)
            return
        if not chat.get("project_id"):
            QMessageBox.information(self, "Personal chat", PERSONAL_CHAT_NO_PROJECT)
            return
        answer = QMessageBox.question(
            self, "Turn into a shared chat", PERSONAL_CHAT_CONVERT,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        api, workspace = self.api, self.current_workspace
        self._run_async(
            lambda: api.share_personal_chat(workspace, chat),
            "Turning this chat into a shared chat…",
            self._shared_copy_ready,
        )

    def _shared_copy_ready(self, shared):
        self._created_chat(shared)
        self.set_status(f"Now a shared chat: {shared.get('title', 'Shared chat')}. Choose who to invite.")
        self._open_invite(shared)

    def _open_invite(self, chat):
        api, workspace = self.api, self.current_workspace
        team_id = chat.get("team_id") or None

        def load_invitable():
            people = api.teammates(workspace, team_id)
            active = {row.get("user_id") for row in api.participants(workspace, chat["id"], team_id)}
            return [person for person in people if person.get("user_id") not in active]

        self._run_async(
            load_invitable,
            "Loading authorized teammates…",
            lambda people: self._show_invite(people, api, workspace, chat, team_id),
        )

    def _show_invite(self, people, api, workspace, chat, team_id):
        self.member_by_title = {
            f"{person.get('display_name') or 'Member'} ({person.get('email') or person.get('user_id')})": person
            for person in people
        }
        if not self.member_by_title:
            QMessageBox.information(self, "No teammates available", "No uninvited teammates were returned for this chat.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Invite a teammate")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Active workspace teammates"))
        combo = QComboBox()
        combo.addItems(self.member_by_title)
        layout.addWidget(combo)
        history = QCheckBox("Share chat history with this teammate")
        layout.addWidget(history)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        buttons.button(QDialogButtonBox.Ok).setText("Add teammate")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        person = self.member_by_title.get(combo.currentText())
        if not person:
            return
        share_history = history.isChecked()
        self._run_async(
            lambda: api.add_participant(
                workspace,
                chat["id"],
                str(person["user_id"]),
                team_id=team_id,
                share_history=share_history,
            ),
            "Adding teammate to shared chat…",
            self._teammate_added,
        )

    def _teammate_added(self, _result):
        self.set_status("Teammate added to the shared chat")
        self._refresh_participants()

    def _choose_files(self):
        if self.current_chat is None:
            QMessageBox.information(self, "Choose a chat", "Select a shared chat before attaching files.")
            return
        paths, _filter = QFileDialog.getOpenFileNames(self, "Attach files or images")
        if paths:
            chosen = self.pending_files() + paths
            if len(chosen) > MAX_SHARED_FILES:
                QMessageBox.information(self, "Too many files", f"Attach at most {MAX_SHARED_FILES} files to one message.")
                chosen = chosen[:MAX_SHARED_FILES]
            self.set_pending_files(chosen)

    def _send_message(self, content: str):
        if self.api is None or self.current_workspace is None or self.current_chat is None:
            QMessageBox.information(self, "Choose a chat", "Select a shared chat first.")
            return
        files = self.pending_files()
        if not content.strip() and not files:
            return
        api, workspace, chat, team_id = self.api, self.current_workspace, self.current_chat, self.current_team_id
        project_id = str(chat.get("project_id") or "")
        if files and not project_id:
            QMessageBox.information(
                self, "Files need a project chat",
                "This chat does not belong to a project, so files cannot be attached. Choose a chat inside a project.",
            )
            return
        chat_id = str(chat["id"])
        mentioned = self._mentioned_user_ids(content) if content.strip() else []

        def send():
            # Files are sent as they are, without a privacy check (product decision).
            refs = []
            for path in files:
                name, data = read_shared_file(path)
                refs.append(api.upload_file(workspace, project_id, name, data, team_id=team_id))
            return api.send_human_message(
                workspace, chat_id, content, team_id=team_id, mentioned_user_ids=mentioned, files=refs
            )

        self._run_async(
            send,
            "Uploading files…" if files else "Sending to shared chat…",
            lambda _result: self._message_sent(content, chat_id, files),
        )

    def _message_sent(self, content: str, chat_id: str, files=None):
        if files and self.pending_files() == files:
            self.set_pending_files([])
        self.clear_composer_if(content)
        self.set_status("Shared in DataMondo. No model was called.")
        if self.current_chat and str(self.current_chat.get("id")) == chat_id:
            self._refresh_selected_chat()

    def _refresh_selected_chat(self):
        if not self.api or not self.current_workspace or not self.current_chat:
            return
        try:
            selection = load_selection()
            if selection and str(self.current_chat.get("id")) != str(selection.get("chat_id")):
                self._run_async(self._fetch_workspaces, "Switching to selected chat…", self._apply_workspaces, key="session")
            else:
                chat_id = str(self.current_chat.get("id"))
                api, workspace, chat, team_id = self.api, self.current_workspace, self.current_chat, self.current_team_id
                self._run_async(
                    lambda: api.messages(workspace, chat["id"], team_id),
                    "",
                    lambda rows: self._sync_messages_for(chat_id, rows),
                    key=f"messages:{chat_id}",
                    show_status=False,
                )
        except Exception as exc:
            self.set_error(self._safe_error(exc))


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    window = SharedChatWindow()
    window.show()
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()

