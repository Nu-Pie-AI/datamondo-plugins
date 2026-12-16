"""Connect the provided DataMondoPanel presentation to the authenticated client."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget, QFrame

from datamondo_panel import QSS, ChatSummary, DataMondoPanel, Message


# Shown in the project list when no single project is chosen.
ALL_PROJECTS = "All accessible chats"


class _Choice:
    def __init__(self, owner, kind):
        self.owner, self.kind = owner, kind

    def currentText(self):
        return self.owner._workspace_value if self.kind == "workspace" else self.owner._project_value


class _EnableFlag:
    def setEnabled(self, _enabled):
        pass


class ChatWindow(DataMondoPanel):
    send_requested = Signal(str)
    attach_requested = Signal()
    file_requested = Signal(str)
    new_chat_requested = Signal()
    refresh_requested = Signal()
    invite_requested = Signal()
    sign_out_requested = Signal()
    quit_requested = Signal()
    google_sign_in_requested = Signal()
    microsoft_sign_in_requested = Signal()
    email_code_requested = Signal(str)
    email_code_submitted = Signal(str, str)
    chat_selected = Signal(str)
    workspace_changed = Signal(str)
    project_changed = Signal(str)
    reply_sync_toggled = Signal(bool)
    codex_session_changed = Signal(str)
    codex_sessions_refresh_requested = Signal()
    assistant_session_changed = Signal(str, str)
    assistant_sessions_refresh_requested = Signal(str)
    assistant_sync_toggled = Signal(str, bool)
    theme_toggle_requested = Signal()

    def __init__(self, me="You", logo_path=""):
        super().__init__()
        self.me = me
        self.theme = "light"
        self.sidebar = self.chat_list.parentWidget()
        self._workspace_names = []
        self._project_names = []
        self._workspace_value = ""
        self._project_value = ""
        self._chat_rows = []
        self._chat_ids = {}
        self._messages_data = []
        self.workspace = _Choice(self, "workspace")
        self.project = _Choice(self, "project")
        self.codex_session = self.codex_combo
        self.refresh_codex_sessions = _EnableFlag()

        header = self.title.parentWidget()
        self.status = QLabel("Up to date", header)
        self.status.setObjectName("muted")
        header.layout().insertWidget(2, self.status)

        self._authenticated = False
        self._build_gate()
        self.set_authenticated(False)

        self._build_other_sync_controls()
        self.contextClicked.connect(self._show_context_menu)
        self.chatSelected.connect(self._route_chat_selected)
        self.newChatRequested.connect(self.new_chat_requested)
        self.refreshRequested.connect(self.refresh_requested)
        self.retryRequested.connect(self.refresh_requested)
        self.inviteRequested.connect(self.invite_requested)
        self.signOutRequested.connect(self.sign_out_requested)
        self.sendRequested.connect(self.send_requested)
        self.attachRequested.connect(self.attach_requested)
        self.fileRequested.connect(self.file_requested)
        self.codexTargetChanged.connect(self.codex_session_changed)
        try:
            self.codex_combo.currentTextChanged.disconnect()
        except RuntimeError:
            pass
        self.codex_combo.currentIndexChanged.connect(
            lambda _i: self.codex_session_changed.emit(str(self.codex_combo.currentData() or ""))
        )
        self.syncToggled.connect(self.reply_sync_toggled)
        self.theme_btn.clicked.disconnect()
        self.theme_btn.clicked.connect(self.theme_toggle_requested)

        menu_button = next((w for w in self.sidebar.findChildren(QToolButton) if w.menu()), None)
        if menu_button and menu_button.menu():
            menu_button.menu().addAction("Quit panel", self.quit_requested.emit)

    def _build_gate(self):
        """A card in the middle of the window that asks the user to sign in, then
        to choose a project, before the chat is shown. Without it, people missed
        the small sign-in buttons in the sidebar and chats were created with no
        project (which the DataMondo web and desktop apps never show)."""
        main_layout = self.scroll.parentWidget().layout()
        index = main_layout.indexOf(self.scroll)
        self._feed_widgets = [self.scroll, main_layout.itemAt(index + 1).widget()]

        self.gate = QWidget()
        self.gate.setObjectName("feedBody")
        outer = QVBoxLayout(self.gate)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        card = QFrame()
        card.setObjectName("gateCard")
        card.setFixedWidth(420)
        card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Maximum)
        v = QVBoxLayout(card)
        v.setContentsMargins(32, 28, 32, 28)
        v.setSpacing(12)
        self.gate_title = QLabel()
        self.gate_title.setObjectName("gateTitle")
        self.gate_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gate_title.setWordWrap(True)
        self.gate_text = QLabel()
        self.gate_text.setObjectName("gateText")
        self.gate_text.setWordWrap(True)
        self.gate_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.gate_title)
        v.addWidget(self.gate_text)
        v.addSpacing(6)

        self.google_sign_in = QPushButton("Continue with Google")
        self.google_sign_in.setObjectName("send")
        self.microsoft_sign_in = QPushButton("Continue with Microsoft")
        self.microsoft_sign_in.setObjectName("secondary")
        for button in (self.google_sign_in, self.microsoft_sign_in):
            button.setMinimumHeight(38)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            v.addWidget(button)
        self.google_sign_in.clicked.connect(self.google_sign_in_requested)
        self.microsoft_sign_in.clicked.connect(self.microsoft_sign_in_requested)

        # Email sign-in: send a six-digit code, then enter it here.
        self.email_or = QLabel("or sign in with an email code")
        self.email_or.setObjectName("gateText")
        self.email_or.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.email_or.setWordWrap(True)
        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("you@company.com")
        self.email_input.setMaxLength(320)
        self.email_send = QPushButton("Email me a code")
        self.email_send.setObjectName("secondary")
        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("6-digit code")
        self.code_input.setMaxLength(6)
        self.code_submit = QPushButton("Sign in")
        self.code_submit.setObjectName("send")
        for widget in (self.email_or, self.email_input, self.email_send, self.code_input, self.code_submit):
            if isinstance(widget, (QPushButton, QLineEdit)):
                widget.setMinimumHeight(38)
            if isinstance(widget, QPushButton):
                widget.setCursor(Qt.CursorShape.PointingHandCursor)
            v.addWidget(widget)
        self._email_code_sent = False
        self.email_send.clicked.connect(self._request_email_code)
        self.email_input.returnPressed.connect(self._request_email_code)
        self.code_submit.clicked.connect(self._submit_email_code)
        self.code_input.returnPressed.connect(self._submit_email_code)

        self.gate_workspace_label = QLabel("Workspace")
        self.gate_workspace_label.setObjectName("gateText")
        self.gate_workspace = QComboBox()
        self.gate_project_label = QLabel("Project")
        self.gate_project_label.setObjectName("gateText")
        self.gate_project = QComboBox()
        for widget in (self.gate_workspace_label, self.gate_workspace, self.gate_project_label, self.gate_project):
            v.addWidget(widget)
        self.gate_workspace.activated.connect(
            lambda i: self._choose_workspace(self.gate_workspace.itemText(i)))
        self.gate_project.activated.connect(self._gate_project_activated)

        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)
        main_layout.insertWidget(index, self.gate, 1)

    def _request_email_code(self):
        email = self.email_input.text().strip()
        if email:
            self.email_code_requested.emit(email)

    def _submit_email_code(self):
        code = self.code_input.text().strip()
        if code:
            self.email_code_submitted.emit(self.email_input.text().strip(), code)

    def show_email_code_entry(self, sent):
        """After a code is emailed, show the code box; ``False`` goes back to the email."""
        self._email_code_sent = bool(sent)
        if not sent:
            self.code_input.clear()
        self._refresh_gate()
        if sent:
            self.code_input.setFocus()

    def _gate_project_activated(self, index):
        name = self.gate_project.itemData(index)
        if name:
            self._choose_project(name)

    def needs_project(self):
        return self._project_value in ("", ALL_PROJECTS)

    def _refresh_gate(self):
        if not hasattr(self, "gate"):
            return
        signing_in = not self._authenticated
        choosing = self._authenticated and self.needs_project()
        self.gate.setVisible(signing_in or choosing)
        for widget in self._feed_widgets:
            widget.setVisible(not (signing_in or choosing))
        self.google_sign_in.setVisible(signing_in)
        self.microsoft_sign_in.setVisible(signing_in)
        self.email_or.setVisible(signing_in)
        self.email_input.setVisible(signing_in)
        self.email_send.setVisible(signing_in)
        self.email_send.setText("Send a new code" if self._email_code_sent else "Email me a code")
        self.code_input.setVisible(signing_in and self._email_code_sent)
        self.code_submit.setVisible(signing_in and self._email_code_sent)
        many_workspaces = choosing and len(self._workspace_names) > 1
        self.gate_workspace_label.setVisible(many_workspaces)
        self.gate_workspace.setVisible(many_workspaces)
        projects = [name for name in self._project_names if name != ALL_PROJECTS]
        self.gate_project_label.setVisible(choosing and bool(projects))
        self.gate_project.setVisible(choosing and bool(projects))
        if signing_in:
            self.gate_title.setText("Sign in to DataMondo")
            self.gate_text.setText("Sign in to see your team's shared chats and send messages from your coding assistant.")
        elif choosing:
            self.gate_title.setText("Choose a project")
            if projects:
                self.gate_text.setText("Pick the project whose chats you want to use. New chats are created in this project.")
            elif self._workspace_names:
                self.gate_text.setText("Loading projects… If none appear, create a project in DataMondo first.")
            else:
                self.gate_text.setText("Loading your workspaces…")
        self.gate_workspace.blockSignals(True)
        self.gate_workspace.clear()
        self.gate_workspace.addItems(self._workspace_names)
        self.gate_workspace.setCurrentText(self._workspace_value)
        self.gate_workspace.blockSignals(False)
        self.gate_project.blockSignals(True)
        self.gate_project.clear()
        self.gate_project.addItem("Choose a project…", "")
        for name in projects:
            self.gate_project.addItem(name, name)
        self.gate_project.setCurrentIndex(0)
        self.gate_project.blockSignals(False)

    def _build_other_sync_controls(self):
        opts = self.sync_box.parentWidget()
        outer = opts.parentWidget().layout()
        self.reply_sync_toggle = QToolButton(self)
        self.reply_sync_toggle.setText("Other assistant reply sync")
        self.reply_sync_toggle.setCheckable(True)
        self.reply_sync_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.reply_sync_panel = QFrame(self)
        panel_layout = QVBoxLayout(self.reply_sync_panel)
        panel_layout.setContentsMargins(8, 4, 8, 4)
        self.assistant_sync_controls = {}
        for host, title in (("claude-code", "Claude Code"), ("antigravity", "Antigravity")):
            row = QHBoxLayout()
            label = QLabel(f"{title} conversation")
            combo = QComboBox(self.reply_sync_panel)
            combo.addItem(f"Choose a {title} conversation…", "")
            combo.currentIndexChanged.connect(
                lambda _i, key=host, widget=combo: self.assistant_session_changed.emit(key, str(widget.currentData() or ""))
            )
            refresh = QPushButton("Refresh", self.reply_sync_panel)
            refresh.clicked.connect(lambda _checked=False, key=host: self.assistant_sessions_refresh_requested.emit(key))
            check = QCheckBox(f"Show new replies in {title} on its next prompt", self.reply_sync_panel)
            check.toggled.connect(lambda enabled, key=host: self.assistant_sync_toggled.emit(key, enabled))
            row.addWidget(label)
            row.addWidget(combo, 1)
            row.addWidget(refresh)
            panel_layout.addLayout(row)
            panel_layout.addWidget(check)
            self.assistant_sync_controls[host] = (combo, refresh, check)
        self.reply_sync_panel.hide()
        self.reply_sync_toggle.toggled.connect(self.reply_sync_panel.setVisible)
        outer.addWidget(self.reply_sync_toggle)
        outer.addWidget(self.reply_sync_panel)

    def _show_context_menu(self):
        menu = QMenu(self)
        workspace_header = menu.addAction("Workspace")
        workspace_header.setEnabled(False)
        for name in self._workspace_names:
            action = menu.addAction(f"  {name}")
            action.setCheckable(True)
            action.setChecked(name == self._workspace_value)
            action.triggered.connect(lambda _checked=False, value=name: self._choose_workspace(value))
        if self._project_names:
            menu.addSeparator()
            project_header = menu.addAction("Project")
            project_header.setEnabled(False)
        for name in self._project_names:
            action = menu.addAction(f"  {name}")
            action.setCheckable(True)
            action.setChecked(name == self._project_value)
            action.triggered.connect(lambda _checked=False, value=name: self._choose_project(value))
        menu.setMinimumWidth(max(260, self.ctx.width()))
        menu.exec(self.ctx.mapToGlobal(self.ctx.rect().bottomLeft()))

    def _choose_workspace(self, value):
        self._workspace_value = value
        self._project_value = ""
        self._update_context()
        self.workspace_changed.emit(value)

    def _choose_project(self, value):
        self._project_value = value
        self._update_context()
        self.project_changed.emit(value)

    def set_workspaces(self, names, selected=None):
        self._workspace_names = list(names or [])
        self._workspace_value = selected if selected in self._workspace_names else (self._workspace_names[0] if self._workspace_names else "")
        self._update_context()

    def set_projects(self, names, selected=None):
        self._project_names = list(names or [])
        self._project_value = selected if selected in self._project_names else (self._project_names[0] if self._project_names else "")
        self._update_context()

    def _update_context(self):
        self.set_context(self._workspace_value or "Workspace", self._project_value or "All projects")
        self._refresh_gate()

    def set_chats(self, chats, selected=None):
        self._chat_rows = list(chats or [])
        items = []
        self._chat_ids = {}
        selected_id = None
        for row in self._chat_rows:
            title, preview = row[:2]
            stamp = row[2] if len(row) > 2 else ""
            unread = bool(row[3]) if len(row) > 3 else False
            info = self.parent_chat_for_title(title)
            chat_id = str((info or {}).get("id") or title)
            self._chat_ids[chat_id] = title
            items.append(ChatSummary(chat_id, title, preview or "No messages yet", stamp, unread))
            if title == selected:
                selected_id = chat_id
        super().set_chats(items, selected_id)

    def parent_chat_for_title(self, title):
        return getattr(self, "chat_by_title", {}).get(title)

    def _route_chat_selected(self, chat_id):
        self.chat_selected.emit(self._chat_ids.get(chat_id, chat_id))

    def set_messages(self, messages):
        self._messages_data = list(messages or [])
        super().set_messages(self._messages_data)

    def add_message(self, sender, text, stamp=None, mine=None, grouping_key=None, *, scroll_to_bottom=True, via="", files=None):
        is_assistant = bool(via) or str(sender).casefold() in {"assistant", "datamondo assistant"}
        msg = Message(
            str(sender), str(text), stamp or "", via=via or None, is_assistant=is_assistant, files=list(files or [])
        )
        self._messages_data.append(msg)
        self.append_message(msg)

    def clear_messages(self):
        self._messages_data = []
        super().set_messages([])

    def set_theme(self, theme):
        self.theme = theme if theme in {"light", "dark"} else "light"
        self.apply_theme(self.theme == "dark")

    def set_status(self, message, syncing=False):
        self.status.setText("Syncing…" if syncing else (message or "Up to date"))
        self.status.setToolTip(message or "")
        if message and message != "Up to date":
            self.set_connection_error(None)

    def set_error(self, message):
        self.set_connection_error(message)
        self.status.setText("Connection issue")

    def set_member_count(self, count):
        self.members.setText("· Members unavailable" if count is None else f"· {count} member{'s' if count != 1 else ''}")

    def set_profile(self, name):
        self.set_account(name)

    def set_authenticated(self, authenticated):
        self._authenticated = bool(authenticated)
        self._refresh_gate()
        self.invite_button = next((w for w in self.sidebar.findChildren(QPushButton) if w.text().strip() == "Invite teammate"), None)
        if self.invite_button:
            self.invite_button.setVisible(authenticated)

    def set_reply_sync(self, enabled, available):
        self.sync_box.blockSignals(True)
        self.sync_box.setChecked(bool(enabled))
        self.sync_box.setEnabled(bool(available))
        self.sync_box.blockSignals(False)

    def set_codex_sessions(self, sessions, selected=None, *, tooltip=""):
        self.codex_combo.blockSignals(True)
        self.codex_combo.clear()
        self.codex_combo.addItem("Choose a Codex conversation…", "")
        for session_id, label in sessions:
            self.codex_combo.addItem(label, session_id)
        index = self.codex_combo.findData(selected or "")
        self.codex_combo.setCurrentIndex(max(0, index))
        self.codex_combo.setToolTip(tooltip)
        self.codex_combo.blockSignals(False)

    def selected_codex_session(self):
        return str(self.codex_combo.currentData() or "")

    def set_assistant_sessions(self, host, sessions, selected=None, *, enabled=False, available=False):
        combo, refresh, checkbox = self.assistant_sync_controls[host]
        combo.blockSignals(True)
        combo.clear()
        title = "Claude Code" if host == "claude-code" else "Antigravity"
        combo.addItem(f"Choose a {title} conversation…", "")
        for session_id, label in sessions:
            combo.addItem(label, session_id)
        combo.setCurrentIndex(max(0, combo.findData(selected or "")))
        combo.setEnabled(bool(available))
        combo.blockSignals(False)
        checkbox.blockSignals(True)
        checkbox.setChecked(bool(enabled))
        checkbox.setEnabled(bool(available and selected))
        checkbox.blockSignals(False)
        refresh.setEnabled(True)

    def composer_text(self):
        return self.input.toPlainText()

    def clear_composer_if(self, expected):
        if self.input.toPlainText() == expected:
            self.input.clear()


