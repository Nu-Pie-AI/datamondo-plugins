"""DataMondo shared team chat: redesigned UI (PySide6).

Run:  pip install PySide6-Essentials  &&  python datamondo_chat.py

The window is UI only. Connect your existing backend through the signals
and methods listed at the bottom of ChatWindow.
"""
import re
import html
import hashlib
from datetime import datetime

from PySide6.QtCore import Qt, Signal, QTimer, QRegularExpression
from PySide6.QtGui import QColor, QPainter, QFont, QBrush, QPixmap, QTextCursor, QAction
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QListWidget, QListWidgetItem, QScrollArea, QPlainTextEdit,
    QFrame, QSplitter, QCheckBox, QToolButton, QTextBrowser, QMenu,
)

AVATARS = ["#3B7BFF", "#22B8A6", "#A06CF0", "#E5694F", "#D9A22E", "#4FA8E8"]

THEMES = {
    "dark": {
        "ink": "#0B1220", "panel": "#0F192B", "raised": "#16233A", "line": "#22334F",
        "text": "#E8EEF8", "muted": "#8294B0", "blue": "#3B7BFF", "blue_hover": "#5A92FF",
        "amber": "#F2B33D", "selected": "#1A2D52", "status_ok": "#5ED6A0", "bubble_mine": "#3B7BFF",
        "error_bg": "#352817", "error_line": "#72521D", "error_text": "#FFD27A",
    },
    "light": {
        "ink": "#F3F6FB", "panel": "#FFFFFF", "raised": "#E8EEF7", "line": "#D5DEEA",
        "text": "#1B2638", "muted": "#63738A", "blue": "#2865E8", "blue_hover": "#1E55CC",
        "amber": "#925400", "selected": "#DCE8FF", "status_ok": "#16865B", "bubble_mine": "#2865E8",
        "error_bg": "#FFF5E4", "error_line": "#E9C88D", "error_text": "#805000",
    },
}


def stylesheet(theme="dark"):
    p = THEMES.get(theme, THEMES["dark"])
    ink, panel, raised, line = p["ink"], p["panel"], p["raised"], p["line"]
    text, muted, blue, amber = p["text"], p["muted"], p["blue"], p["amber"]
    blue_hover, selected, status_ok = p["blue_hover"], p["selected"], p["status_ok"]
    return f"""
* {{ font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', sans-serif; font-size: 13px; color: {text}; }}
QWidget#root {{ background: {ink}; }}
QFrame#sidebar {{ background: {panel}; border-right: 1px solid {line}; }}
QLabel#brand {{ font-size: 17px; font-weight: 700; }}
QLabel#brandSub {{ color: {amber}; font-size: 11px; }}
QLabel#field {{ color: {muted}; font-size: 11px; margin-top: 4px; }}
QLabel#section {{ color: {muted}; font-size: 12px; font-weight: 600; }}
QFrame#workspaceProjectSwitcher {{ background: {raised}; border: 1px solid {line}; border-radius: 11px; }}
QLabel#memberCount {{ color: {muted}; font-size: 12px; }}

QComboBox {{ background: {raised}; border: 1px solid {line}; border-radius: 8px; padding: 7px 10px; }}
QComboBox:hover, QComboBox:focus {{ border-color: {blue}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {panel}; border: 1px solid {line};
    selection-background-color: {blue}; outline: none; padding: 4px; }}

QPushButton {{ background: {raised}; border: 1px solid {line}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {blue}; }}
QPushButton#primary {{ background: {blue}; border-color: {blue}; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: {blue_hover}; }}
QPushButton#primary:disabled {{ background: {selected}; border-color: {selected}; color: {muted}; }}
QPushButton#ghost {{ background: transparent; border: none; color: {muted}; }}
QPushButton#ghost:hover {{ color: {text}; background: {raised}; }}
QToolButton#headerAction {{ background: transparent; border: none; border-radius: 8px; color: {muted}; padding: 6px; font-size: 17px; }}
QToolButton#headerAction:hover {{ color: {text}; background: {raised}; }}
QCheckBox#replySync {{ color: {muted}; spacing: 8px; padding: 2px 4px; }}
QCheckBox#replySync:hover {{ color: {text}; }}
QCheckBox#replySync::indicator {{ width: 15px; height: 15px; border: 1px solid {line}; border-radius: 4px; background: {raised}; }}
QCheckBox#replySync::indicator:checked {{ background: {blue}; border-color: {blue}; }}
QCheckBox#replySync::indicator:disabled {{ background: {panel}; border-color: {line}; }}
QToolButton#replySyncToggle {{ background: transparent; border: 1px solid {line}; border-radius: 8px; color: {muted}; padding: 5px 9px; text-align: left; }}
QToolButton#replySyncToggle:hover {{ border-color: {blue}; color: {text}; background: {raised}; }}
QFrame#replySyncSettings {{ background: {panel}; border: 1px solid {line}; border-radius: 10px; }}
QLabel#syncLead {{ color: {muted}; }}
QLabel#sharingHint {{ color: {muted}; font-size: 11px; }}

QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ border-radius: 10px; margin: 1px 0; }}
QListWidget::item:hover {{ background: {raised}; }}
QListWidget::item:selected {{ background: {selected}; }}
QWidget#chatItem {{ background: transparent; }}
QLabel#chatTitle {{ font-weight: 600; }}
QLabel#chatPreview {{ color: {muted}; font-size: 12px; }}

QFrame#header {{ background: {ink}; border-bottom: 1px solid {line}; }}
QLabel#headTitle {{ font-size: 16px; font-weight: 600; }}
QLabel#status {{ background: {raised}; border-radius: 10px; padding: 3px 10px; color: {muted}; font-size: 11px; }}
QLabel#status[ok="true"] {{ color: {status_ok}; }}

QScrollArea {{ border: none; background: {ink}; }}
QWidget#feed {{ background: {ink}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {line}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}

QLabel#meta {{ color: {muted}; font-size: 11px; }}
QLabel#name {{ font-weight: 600; font-size: 12px; }}
QTextBrowser#messageBody {{ background: transparent; border: none; padding: 0; selection-background-color: {selected}; }}
QToolButton#showMore {{ background: transparent; border: none; color: {blue}; padding: 2px 0; text-align: left; }}
QToolButton#showMore:hover {{ color: {blue_hover}; }}
QLabel#empty {{ color: {muted}; font-size: 14px; }}
QFrame#errorBanner {{ background: {p['error_bg']}; border-bottom: 1px solid {p['error_line']}; }}
QLabel#errorIcon {{ color: {amber}; font-size: 17px; }}
QLabel#errorText {{ color: {p['error_text']}; }}
QToolButton#errorRetry {{ background: transparent; border: none; color: {p['error_text']}; text-decoration: underline; font-weight: 600; }}

QFrame#composer {{ background: {panel}; border: 1px solid {line}; border-radius: 14px; }}
QFrame#composer[focus="true"] {{ border-color: {blue}; }}
QPlainTextEdit {{ background: transparent; border: none; padding: 4px; selection-background-color: {blue}; }}
QLabel#hint {{ color: {muted}; font-size: 11px; }}
QLabel#syncHint {{ color: {muted}; font-size: 11px; }}
QSplitter::handle {{ background: {line}; width: 1px; }}
"""


QSS = stylesheet("dark")


def esc_with_mentions(text: str, mine: bool, theme: str = "dark") -> str:
    safe = html.escape(text).replace("\n", "<br>")
    color = "#FFFFFF" if mine else THEMES.get(theme, THEMES["dark"])["amber"]
    return re.sub(r"(@[\w][\w.\-]*)",
                  rf'<span style="color:{color}; font-weight:600;">\1</span>', safe)


class Avatar(QWidget):
    def __init__(self, name: str, size: int = 34):
        super().__init__()
        self.setFixedSize(size, size)
        self.name = name
        h = int(hashlib.md5(name.lower().encode()).hexdigest(), 16)
        self.color = QColor(AVATARS[h % len(AVATARS)])
        parts = name.split()
        self.initials = "".join(p[0] for p in parts[:2]).upper() or "?"

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QBrush(self.color))
        p.setPen(Qt.NoPen)
        p.drawEllipse(self.rect())
        p.setPen(QColor("white"))
        f = QFont(self.font())
        f.setPointSizeF(self.width() * 0.26)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, self.initials)


class MessageRow(QWidget):
    def __init__(self, sender, text, stamp, mine, grouped, theme="dark", via=""):
        super().__init__()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(24, 8 if grouped else 14, 24, 2)
        outer.setSpacing(12)

        col = QVBoxLayout()
        col.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        name = QLabel(sender)
        name.setObjectName("name")
        name.setTextFormat(Qt.PlainText)
        timestamp = QLabel(stamp or "")
        timestamp.setObjectName("meta")
        timestamp.setTextFormat(Qt.PlainText)
        head.addWidget(name)
        if via:
            source = QLabel(f"via {via}")
            source.setObjectName("meta")
            head.addWidget(source)
        head.addWidget(timestamp)
        head.addStretch()
        col.addLayout(head)

        self.body = QTextBrowser()
        self.body.setObjectName("messageBody")
        self.body.setReadOnly(True)
        self.body.setOpenExternalLinks(False)
        self.body.setOpenLinks(False)
        self.body.setFrameShape(QFrame.NoFrame)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        markdown = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"[image: \1]", text or "")
        markdown = re.sub(r"<[^>]*>", "", markdown)
        self.body.setMarkdown(markdown)
        self.body.setMaximumWidth(1120)
        self.body.document().setDocumentMargin(0)
        self.body.document().setTextWidth(900)
        self._full_height = int(self.body.document().documentLayout().documentSize().height()) + 4
        self._expanded = self._full_height <= 230
        self.body.setFixedHeight(min(230, self._full_height))
        col.addWidget(self.body)

        cursor = QTextCursor(self.body.document())
        expression = QRegularExpression(r"@[\w][\w.\-]*")
        while True:
            cursor = self.body.document().find(expression, cursor)
            if cursor.isNull():
                break
            fmt = cursor.charFormat()
            fmt.setForeground(QColor(THEMES.get(theme, THEMES["dark"])["amber"]))
            fmt.setFontWeight(QFont.DemiBold)
            cursor.mergeCharFormat(fmt)

        self.more = QToolButton()
        self.more.setObjectName("showMore")
        self.more.setText("Show more")
        self.more.setVisible(not self._expanded)
        self.more.clicked.connect(self._toggle_expanded)
        col.addWidget(self.more, alignment=Qt.AlignLeft)
        outer.addWidget(Avatar(sender), alignment=Qt.AlignTop)
        outer.addLayout(col, 1)
        QTimer.singleShot(0, self._fit_markdown)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_markdown()

    def _fit_markdown(self):
        if not hasattr(self, "body"):
            return
        width = max(280, min(1120, self.width() - 90))
        self.body.setMaximumWidth(width)
        self.body.document().setTextWidth(max(240, width - 8))
        self._full_height = int(self.body.document().documentLayout().documentSize().height()) + 4
        self._expanded = self._expanded or self._full_height <= 230
        self.body.setFixedHeight(self._full_height if self._expanded else 230)
        self.more.setVisible(not self._expanded)

    def _toggle_expanded(self):
        self._expanded = not self._expanded
        self.body.setFixedHeight(self._full_height if self._expanded else 230)
        self.more.setText("Show less" if self._expanded else "Show more")
        self.updateGeometry()
        self.adjustSize()


class ChatItem(QWidget):
    def __init__(self, title, preview="", stamp="", unread=False):
        super().__init__()
        self.setObjectName("chatItem")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        t = QLabel(title)
        t.setObjectName("chatTitle")
        t.setStyleSheet("font-weight: 700" if unread else "font-weight: 600")
        head.addWidget(t, 1)
        time = QLabel(stamp)
        time.setObjectName("chatPreview")
        head.addWidget(time)
        self.preview = QLabel(preview or "No messages yet")
        self.preview.setObjectName("chatPreview")
        if unread:
            self.preview.setStyleSheet("font-weight: 600")
        lay.addLayout(head)
        lay.addWidget(self.preview)
        self.title = title
        self.unread = unread


class Composer(QFrame):
    submitted = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("composer")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 8, 6)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Message the team. Use @name to mention someone.")
        self.edit.setFixedHeight(40)
        self.edit.textChanged.connect(self._resize)
        self.edit.installEventFilter(self)
        self.send = QPushButton("Send")
        self.send.setObjectName("primary")
        self.send.setEnabled(False)
        self.send.setFixedSize(76, 36)
        self.send.clicked.connect(self._submit)
        row.addWidget(self.edit, 1)
        row.addWidget(self.send, alignment=Qt.AlignBottom)

    def eventFilter(self, obj, ev):
        if obj is self.edit:
            if ev.type() == ev.Type.KeyPress and ev.key() in (Qt.Key_Return, Qt.Key_Enter) \
                    and not ev.modifiers() & Qt.ShiftModifier:
                self._submit()
                return True
            if ev.type() in (ev.Type.FocusIn, ev.Type.FocusOut):
                self.setProperty("focus", ev.type() == ev.Type.FocusIn)
                self.style().unpolish(self)
                self.style().polish(self)
        return super().eventFilter(obj, ev)

    def _resize(self):
        lines = self.edit.document().size().height()
        self.edit.setFixedHeight(int(min(140, max(40, lines + 14))))
        self.send.setEnabled(bool(self.edit.toPlainText().strip()))

    def _submit(self):
        text = self.edit.toPlainText().strip()
        if text:
            self.edit.clear()
            self.submitted.emit(text)


class ChatWindow(QWidget):
    # Hook these up to your backend
    send_requested = Signal(str)
    new_chat_requested = Signal()
    refresh_requested = Signal()
    invite_requested = Signal()
    sign_out_requested = Signal()
    quit_requested = Signal()
    google_sign_in_requested = Signal()
    microsoft_sign_in_requested = Signal()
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
        self.logo_path = logo_path
        self._last_sender = None
        self._last_group_key = None
        self.theme = "dark"
        self._messages = []
        self.setObjectName("root")
        self.setWindowTitle("DataMondo shared chat")
        self.resize(1080, 720)
        self.setMinimumSize(820, 540)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        root.addWidget(split)
        split.addWidget(self._build_sidebar())
        split.addWidget(self._build_main())
        split.setStretchFactor(1, 1)
        split.setSizes([300, 780])

    # ---------- sidebar ----------
    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setMinimumWidth(250)
        side.setMaximumWidth(380)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(16, 18, 16, 14)
        lay.setSpacing(6)

        brand_row = QHBoxLayout()
        logo = QLabel()
        logo.setFixedSize(38, 38)
        pixmap = QPixmap(self.logo_path) if self.logo_path else QPixmap()
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo = Avatar("D", 38)
        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        b = QLabel("DataMondo")
        b.setObjectName("brand")
        s = QLabel("Team chat")
        s.setObjectName("brandSub")
        brand_col.addWidget(b)
        brand_col.addWidget(s)
        brand_row.addWidget(logo)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()
        lay.addLayout(brand_row)
        lay.addSpacing(10)

        switcher = QFrame()
        switcher.setObjectName("workspaceProjectSwitcher")
        switcher_lay = QVBoxLayout(switcher)
        switcher_lay.setContentsMargins(10, 8, 10, 8)
        switcher_lay.setSpacing(3)
        self.workspace = QComboBox()
        self.workspace.setObjectName("workspaceChoice")
        self.workspace.currentTextChanged.connect(self.workspace_changed.emit)
        self.project = QComboBox()
        self.project.setObjectName("projectChoice")
        self.project.currentTextChanged.connect(self.project_changed.emit)
        workspace_label = QLabel("WORKSPACE")
        workspace_label.setObjectName("field")
        project_label = QLabel("PROJECT")
        project_label.setObjectName("field")
        switcher_lay.addWidget(workspace_label)
        switcher_lay.addWidget(self.workspace)
        switcher_lay.addWidget(project_label)
        switcher_lay.addWidget(self.project)
        lay.addWidget(switcher)

        lay.addSpacing(12)
        row = QHBoxLayout()
        sec = QLabel("Chats")
        sec.setObjectName("section")
        refresh = QPushButton("Refresh")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_requested)
        row.addWidget(sec)
        row.addStretch()
        row.addWidget(refresh)
        lay.addLayout(row)

        new = QPushButton("New chat")
        new.setObjectName("primary")
        new.clicked.connect(self.new_chat_requested)
        lay.addWidget(new)

        self.chats = QListWidget()
        self.chats.currentItemChanged.connect(self._on_chat_changed)
        lay.addWidget(self.chats, 1)

        invite = QPushButton("Invite teammate")
        invite.clicked.connect(self.invite_requested)
        self.google_sign_in = QPushButton("Continue with Google")
        self.google_sign_in.clicked.connect(self.google_sign_in_requested)
        self.microsoft_sign_in = QPushButton("Continue with Microsoft")
        self.microsoft_sign_in.clicked.connect(self.microsoft_sign_in_requested)
        lay.addWidget(invite)
        lay.addWidget(self.google_sign_in)
        lay.addWidget(self.microsoft_sign_in)
        lay.addStretch(0)
        profile_row = QHBoxLayout()
        self.profile = QLabel("Signed out")
        self.profile.setObjectName("profileName")
        self.profile_menu_button = QToolButton()
        self.profile_menu_button.setObjectName("headerAction")
        self.profile_menu_button.setText("⋯")
        menu = QMenu(self)
        self.sign_out_action = QAction("Sign out", self)
        self.sign_out_action.triggered.connect(self.sign_out_requested)
        self.quit_action = QAction("Quit panel", self)
        self.quit_action.triggered.connect(self.quit_requested)
        menu.addAction(self.sign_out_action)
        menu.addAction(self.quit_action)
        self.profile_menu_button.setMenu(menu)
        self.profile_menu_button.setPopupMode(QToolButton.InstantPopup)
        profile_row.addWidget(self.profile)
        profile_row.addStretch()
        profile_row.addWidget(self.profile_menu_button)
        lay.addLayout(profile_row)
        self.set_authenticated(False)
        return side

    # ---------- main ----------
    def _build_main(self):
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(64)
        h = QHBoxLayout(header)
        h.setContentsMargins(24, 0, 24, 0)
        self.title = QLabel("Select a chat")
        self.title.setObjectName("headTitle")
        self.status = QLabel("Up to date")
        self.status.setObjectName("status")
        self.member_count = QLabel("0 members")
        self.member_count.setObjectName("memberCount")
        self.refresh_button = QToolButton()
        self.refresh_button.setObjectName("headerAction")
        self.refresh_button.setText("↻")
        self.refresh_button.setToolTip("Refresh chat")
        self.refresh_button.clicked.connect(self.refresh_requested)
        self.theme_button = QToolButton()
        self.theme_button.setObjectName("headerAction")
        self.theme_button.clicked.connect(self.theme_toggle_requested)
        h.addWidget(self.title)
        h.addWidget(self.member_count)
        h.addStretch()
        h.addWidget(self.status)
        h.addWidget(self.refresh_button)
        h.addWidget(self.theme_button)
        lay.addWidget(header)

        self.error_banner = QFrame()
        self.error_banner.setObjectName("errorBanner")
        error_row = QHBoxLayout(self.error_banner)
        error_row.setContentsMargins(20, 8, 20, 8)
        self.error_text = QLabel("")
        self.error_text.setObjectName("errorText")
        self.error_text.setWordWrap(True)
        self.error_retry = QToolButton()
        self.error_retry.setObjectName("errorRetry")
        self.error_retry.setText("Retry")
        self.error_retry.clicked.connect(self.refresh_requested)
        error_icon = QLabel("ⓘ")
        error_icon.setObjectName("errorIcon")
        error_row.addWidget(error_icon)
        error_row.addWidget(self.error_text, 1)
        error_row.addWidget(self.error_retry)
        self.error_banner.hide()
        lay.addWidget(self.error_banner)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.feed = QWidget()
        self.feed.setObjectName("feed")
        self.feed_lay = QVBoxLayout(self.feed)
        self.feed_lay.setContentsMargins(0, 8, 0, 16)
        self.feed_lay.setSpacing(0)
        self.empty = QLabel("No messages yet. Say hello to your team.")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.feed_lay.addWidget(self.empty)
        self.feed_lay.addStretch()
        self.scroll.setWidget(self.feed)
        lay.addWidget(self.scroll, 1)

        wrap = QVBoxLayout()
        wrap.setContentsMargins(24, 8, 24, 14)
        wrap.setSpacing(6)
        self.composer = Composer()
        self.composer.submitted.connect(self.send_requested)

        self.reply_sync_toggle = QToolButton()
        self.reply_sync_toggle.setObjectName("replySyncToggle")
        self.reply_sync_toggle.setText("Other assistant reply sync")
        self.reply_sync_toggle.setCheckable(True)
        self.reply_sync_toggle.setToolTip("Choose which assistant conversations receive new DataMondo replies")
        self.reply_sync_toggle.toggled.connect(self._set_reply_sync_panel_visible)
        self.reply_sync_panel = QFrame()
        self.reply_sync_panel.setObjectName("replySyncSettings")
        self.reply_sync_panel.setVisible(False)
        sync_settings = QVBoxLayout(self.reply_sync_panel)
        sync_settings.setContentsMargins(10, 8, 10, 8)
        sync_settings.setSpacing(4)
        self.reply_sync = QCheckBox("Show new replies in Codex on my next prompt")
        self.reply_sync.setObjectName("replySync")
        self.reply_sync.toggled.connect(self.reply_sync_toggled)
        self.reply_sync.toggled.connect(self._update_reply_sync_summary)
        codex_row = QHBoxLayout()
        codex_row.setContentsMargins(0, 0, 0, 0)
        codex_row.setSpacing(8)
        codex_lead = QLabel("Send replies to Codex chat")
        codex_lead.setObjectName("syncLead")
        self.codex_session = QComboBox()
        self.codex_session.setObjectName("codexSession")
        self.codex_session.setMinimumWidth(210)
        self.codex_session.currentIndexChanged.connect(
            lambda _index: self.codex_session_changed.emit(str(self.codex_session.currentData() or ""))
        )
        self.refresh_codex_sessions = QToolButton()
        self.refresh_codex_sessions.setObjectName("headerAction")
        self.refresh_codex_sessions.setText("↻")
        self.refresh_codex_sessions.setToolTip("Refresh Codex conversations")
        self.refresh_codex_sessions.setMaximumWidth(32)
        self.refresh_codex_sessions.clicked.connect(self.codex_sessions_refresh_requested)
        codex_row.addWidget(codex_lead)
        codex_row.addWidget(self.codex_session)
        codex_row.addWidget(self.refresh_codex_sessions)
        self.reply_sync.setText("Show them on my next prompt")
        sharing_hint = QLabel("Only messages sent here are shared")
        sharing_hint.setObjectName("sharingHint")
        hint = QLabel("Enter to send. Shift+Enter for a new line. Only messages sent here are shared.")
        hint.setObjectName("hint")
        self.assistant_sync_controls = {}
        for host, title in (("claude-code", "Claude Code"), ("antigravity", "Antigravity")):
            label = QLabel(f"{title} conversation for reply sync")
            label.setObjectName("field")
            row = QHBoxLayout()
            combo = QComboBox()
            combo.setObjectName(f"{host}Session")
            combo.currentIndexChanged.connect(
                lambda _index, key=host, widget=combo: self.assistant_session_changed.emit(
                    key, str(widget.currentData() or "")
                )
            )
            refresh = QPushButton("Refresh")
            refresh.clicked.connect(lambda _checked=False, key=host: self.assistant_sessions_refresh_requested.emit(key))
            row.addWidget(combo, 1)
            row.addWidget(refresh)
            checkbox = QCheckBox(f"Show new replies in {title} on its next prompt")
            checkbox.setObjectName("replySync")
            checkbox.toggled.connect(lambda enabled, key=host: self.assistant_sync_toggled.emit(key, enabled))
            checkbox.toggled.connect(self._update_reply_sync_summary)
            sync_settings.addWidget(label)
            sync_settings.addLayout(row)
            sync_settings.addWidget(checkbox)
            self.assistant_sync_controls[host] = (combo, refresh, checkbox)
        wrap.addWidget(self.composer)
        codex_sync_line = QHBoxLayout()
        codex_sync_line.setContentsMargins(0, 0, 0, 0)
        codex_sync_line.addLayout(codex_row)
        codex_sync_line.addWidget(self.reply_sync)
        codex_sync_line.addStretch()
        codex_sync_line.addWidget(sharing_hint)
        wrap.addLayout(codex_sync_line)
        wrap.addWidget(self.reply_sync_toggle, alignment=Qt.AlignLeft)
        wrap.addWidget(self.reply_sync_panel)
        hint.setText("Enter to send · Shift+Enter for a new line")
        wrap.addWidget(hint)
        lay.addLayout(wrap)
        return main

    # ---------- public API ----------
    def set_theme(self, theme: str):
        self.theme = theme if theme in THEMES else "dark"
        app = QApplication.instance()
        if app:
            app.setStyleSheet(stylesheet(self.theme))
        if self.theme == "dark":
            self.theme_button.setText("☀")
            self.theme_button.setToolTip("Switch to light theme")
        else:
            self.theme_button.setText("☾")
            self.theme_button.setToolTip("Switch to dark theme")
        saved = list(self._messages)
        if saved:
            self.clear_messages()
            for message in saved:
                self.add_message(*message[:5], via=message[5])

    def set_workspaces(self, names, selected=None):
        self.workspace.blockSignals(True)
        self.workspace.clear()
        self.workspace.addItems(names)
        if selected in names:
            self.workspace.setCurrentText(selected)
        self.workspace.blockSignals(False)

    def set_projects(self, names, selected=None):
        self.project.blockSignals(True)
        self.project.clear()
        self.project.addItems(names)
        if selected in names:
            self.project.setCurrentText(selected)
        self.project.blockSignals(False)

    def set_chats(self, chats, selected=None):
        """chats: list of (title, preview, time, unread)"""
        self.chats.blockSignals(True)
        self.chats.clear()
        for chat in chats:
            title, preview = chat[:2]
            stamp = chat[2] if len(chat) > 2 else ""
            unread = chat[3] if len(chat) > 3 else False
            item = QListWidgetItem()
            w = ChatItem(title, preview, stamp, unread)
            item.setSizeHint(w.sizeHint())
            self.chats.addItem(item)
            self.chats.setItemWidget(item, w)
        chosen = next((i for i, chat in enumerate(chats) if chat[0] == selected), 0 if chats else -1)
        self.chats.setCurrentRow(chosen)
        self.chats.blockSignals(False)

    def set_syncing(self, syncing: bool):
        self.status.setText("Syncing…" if syncing else "Up to date")
        self.status.setProperty("ok", not syncing)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def set_status(self, message: str, syncing: bool = False):
        self.error_banner.hide()
        self.status.setToolTip(message)
        concise = "Syncing…" if syncing else ("Up to date" if message == "Up to date" else message)
        self.status.setText(concise if len(concise) <= 32 else concise[:29] + "…")
        self.status.setProperty("ok", not syncing)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def set_error(self, message: str):
        self.status.setText("Connection issue")
        self.status.setProperty("ok", False)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.error_text.setText(message)
        self.error_banner.show()

    def set_member_count(self, count: int | None):
        self.member_count.setText(f"{count} members" if count is not None else "Members unavailable")

    def set_profile(self, name: str):
        self.profile.setText(name or "Signed in")

    def set_authenticated(self, authenticated: bool):
        self.google_sign_in.setVisible(not authenticated)
        self.microsoft_sign_in.setVisible(not authenticated)
        self.profile.setVisible(authenticated)
        self.profile_menu_button.setVisible(authenticated)

    def set_reply_sync(self, enabled: bool, available: bool):
        self.reply_sync.blockSignals(True)
        self.reply_sync.setChecked(enabled)
        self.reply_sync.setEnabled(available)
        self.reply_sync.blockSignals(False)
        self._update_reply_sync_summary()

    def set_codex_sessions(self, sessions, selected=None, *, tooltip=""):
        """Set Codex conversations as (session_id, display_label) rows."""
        self.codex_session.blockSignals(True)
        self.codex_session.clear()
        self.codex_session.addItem("Choose a Codex conversation…", "")
        selected_index = 0
        for session_id, label in sessions:
            self.codex_session.addItem(label, session_id)
            if session_id == selected:
                selected_index = self.codex_session.count() - 1
        self.codex_session.setCurrentIndex(selected_index)
        self.codex_session.setToolTip(tooltip)
        self.codex_session.blockSignals(False)

    def selected_codex_session(self):
        return str(self.codex_session.currentData() or "")

    def set_assistant_sessions(self, host, sessions, selected=None, *, enabled=False, available=False):
        combo, refresh, checkbox = self.assistant_sync_controls[host]
        combo.blockSignals(True)
        combo.clear()
        title = "Claude Code" if host == "claude-code" else "Antigravity"
        combo.addItem(f"Choose a {title} conversation…", "")
        selected_index = 0
        for session_id, label in sessions:
            combo.addItem(label, session_id)
            if session_id == selected:
                selected_index = combo.count() - 1
        combo.setCurrentIndex(selected_index)
        combo.setToolTip("Only hook-observed session metadata is listed; prompt and transcript text are never read.")
        combo.blockSignals(False)
        checkbox.blockSignals(True)
        checkbox.setChecked(enabled)
        checkbox.setEnabled(available and bool(selected))
        checkbox.blockSignals(False)
        combo.setEnabled(available)
        refresh.setEnabled(True)
        self._update_reply_sync_summary()

    def _set_reply_sync_panel_visible(self, expanded: bool):
        self.reply_sync_panel.setVisible(expanded)
        self._update_reply_sync_summary()

    def _update_reply_sync_summary(self, *_args):
        enabled = ["Codex"] if self.reply_sync.isChecked() else []
        for host, title in (("claude-code", "Claude Code"), ("antigravity", "Antigravity")):
            controls = self.assistant_sync_controls.get(host)
            if controls and controls[2].isChecked():
                enabled.append(title)
        label = "Other assistant reply sync"
        if enabled:
            label += " · " + ", ".join(enabled)
        arrow = "▾" if self.reply_sync_toggle.isChecked() else "▸"
        self.reply_sync_toggle.setText(f"{arrow} {label}")

    def composer_text(self):
        return self.composer.edit.toPlainText()

    def clear_composer_if(self, expected: str):
        if self.composer.edit.toPlainText() == expected:
            self.composer.edit.clear()

    def clear_messages(self):
        while self.feed_lay.count() > 2:
            w = self.feed_lay.takeAt(1).widget()
            if w:
                w.deleteLater()
        self._last_sender = None
        self._last_group_key = None
        self._messages.clear()
        self.empty.show()

    def add_message(self, sender, text, stamp=None, mine=None, grouping_key=None, *, scroll_to_bottom=True, via=""):
        self._messages.append((sender, text, stamp, mine, grouping_key, via))
        self.empty.hide()
        stamp = stamp or datetime.now().strftime("%I:%M %p").lstrip("0")
        mine = sender.strip().lower() == self.me.strip().lower() if mine is None else mine
        group_key = grouping_key if grouping_key is not None else sender
        grouped = group_key == self._last_group_key
        row = MessageRow(sender, text, stamp, mine, grouped, self.theme, via=via)
        self.feed_lay.insertWidget(self.feed_lay.count() - 1, row)
        self._last_sender = sender
        self._last_group_key = group_key
        if scroll_to_bottom:
            QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()))

    def _on_chat_changed(self, cur, _prev):
        if cur:
            w = self.chats.itemWidget(cur)
            self.title.setText(w.title)
            self.chat_selected.emit(w.title)
