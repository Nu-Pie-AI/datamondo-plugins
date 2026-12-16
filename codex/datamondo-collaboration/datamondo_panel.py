"""DataMondo shared-chat desktop panel (PySide6 / Qt Widgets).

A self-contained UI layer. It holds no network code: your app feeds it data with
the set_* / append_* methods and reacts to its signals.

    panel = DataMondoPanel()
    panel.sendRequested.connect(my_client.send)
    panel.set_chats([...]); panel.set_messages([...])

Run this file directly to see it with demo data:
    py -3 datamondo_panel.py
    py -3 datamondo_panel.py --dark
    py -3 datamondo_panel.py --screenshot out.png
    py -3 datamondo_panel.py --privacy          (preview the privacy check)
"""
from __future__ import annotations

import html
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field

import dm_shared  # noqa: F401  (loads the installer's private Python packages first)
from PySide6.QtCore import QByteArray, QRectF, QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QIcon,
                           QPainter, QPixmap, QTextBlockFormat, QTextCharFormat,
                           QTextCursor, QTextDocument, QTextFormat)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QFrame,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QStyle,
                               QStyledItemDelegate, QToolButton, QVBoxLayout,
                               QWidget)

# --------------------------------------------------------------------------- data

@dataclass
class ChatSummary:
    id: str
    title: str
    preview: str = "No messages yet"
    time: str = ""
    unread: bool = False


@dataclass
class Message:
    author: str
    text: str                      # Markdown
    time: str = ""
    day: str = "Today"             # messages with a new day get a divider
    initials: str = ""
    via: str | None = None         # e.g. "Claude Code" for shared AI replies
    is_assistant: bool = False
    mentions: list[str] = field(default_factory=list)  # display names to highlight
    files: list[tuple[str, str]] = field(default_factory=list)  # (file name, key) shown as save links

    def __post_init__(self):
        if not self.initials:
            parts = self.author.split()
            self.initials = "".join(p[0] for p in parts[:2]).upper() or "?"


# -------------------------------------------------------------------------- theme

LIGHT = dict(
    bg="#ffffff", side="#f5f4f1", sel="#e9e7e1", hover="#efede8",
    ink="#1b1b1a", ink2="#5f5e5a", ink3="#8f8d87",
    line="#e6e4df", line2="#d9d6cf",
    navy="#1e3a8a", navySoft="#e8edf8", onNavy="#ffffff", orange="#f29d16",
    bannerBg="#fbf4e6", bannerLine="#f0e2c4", bannerInk="#7a5a17",
    sendOff="#e3e1db", avBg="#d8d4cb", avInk="#4a4842",
)
DARK = dict(
    bg="#161615", side="#1c1c1b", sel="#2a2a28", hover="#232322",
    ink="#ecebe8", ink2="#b3b1ab", ink3="#85837d",
    line="#2c2c2a", line2="#3a3936",
    navy="#8aa4ea", navySoft="#24304d", onNavy="#10131c", orange="#f2a63a",
    bannerBg="#33291a", bannerLine="#4a3c1f", bannerInk="#f0d39a",
    sendOff="#32312e", avBg="#3a3936", avInk="#d6d3cc",
)
T: dict[str, str] = dict(LIGHT)  # active theme, read by painters

FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", "Arial"]


def ui_font(px: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


# -------------------------------------------------------------------------- icons

ICONS = {
    "pencil": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    "invite": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M19 8v6M16 11h6"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
           'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "at": '<circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 5 0v-1a9 9 0 1 0-3.5 7.1"/>',
    "more": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    "updown": '<path d="m7 15 5 5 5-5M7 9l5-5 5 5"/>',
    "alert": '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>',
    "check": '<path d="m5 12 5 5 9-10"/>',
    "chevron": '<path d="m6 9 6 6 6-6"/>',
}


def svg_markup(name: str, color: str, stroke: float = 1.9) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
            f'stroke-linejoin="round">{ICONS[name]}</svg>')


def svg_pixmap(name: str, color: str, px: int = 16, stroke: float = 1.9) -> QPixmap:
    screen = QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0
    pm = QPixmap(int(px * dpr), int(px * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg_markup(name, color, stroke).encode()))
    p = QPainter(pm)
    renderer.render(p)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


_svg_dir = tempfile.mkdtemp(prefix="datamondo_qss_")


def svg_file(name: str, color: str, stroke: float) -> str:
    """Write an icon to disk so QSS `image: url(...)` can use it."""
    path = os.path.join(_svg_dir, f"{name}_{color.strip('#')}.svg")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(svg_markup(name, color, stroke))
    return path.replace("\\", "/")


# ------------------------------------------------------------------------- styles

QSS = """
QWidget { color: @ink; font-size: 14px; }
QMainWindow, #main, #feedBody, QScrollArea, #feedViewport { background: @bg; border: none; }
#sidebar { background: @side; border-right: 1px solid @line; }

#ctx { background: @bg; border: 1px solid @line2; border-radius: 8px; }
#ctx:hover { border-color: @ink3; }
#ctxBadge { background: @navy; color: @onNavy; border-radius: 6px; font-weight: 700; font-size: 12px; }
#ctxL1 { font-weight: 600; font-size: 13px; }
#ctxL2 { color: @ink3; font-size: 12px; }

QPushButton#nav, QPushButton#navStrong {
    background: transparent; border: none; border-radius: 7px;
    text-align: left; padding: 8px 10px; color: @ink2;
}
QPushButton#navStrong { color: @ink; font-weight: 600; }
QPushButton#nav:hover, QPushButton#navStrong:hover { background: @hover; }
#section { color: @ink3; font-size: 12px; font-weight: 600; padding: 16px 10px 4px 10px; }
QListWidget#chatList { background: transparent; border: none; outline: 0; }
#divider, #dayLine { background: @line; min-height: 1px; max-height: 1px; }
#accountName { font-weight: 600; }

QToolButton { background: transparent; border: none; border-radius: 7px; padding: 6px; }
QToolButton:hover { background: @hover; }
QToolButton::menu-indicator { image: none; width: 0; }

#header { background: @bg; border-bottom: 1px solid @line; }
#title { font-size: 16px; font-weight: 600; }
#muted { color: @ink3; font-size: 13px; }

#banner { background: @bannerBg; border-bottom: 1px solid @bannerLine; }
#banner QLabel { color: @bannerInk; font-size: 13px; background: transparent; }
QPushButton#retry { color: @bannerInk; background: transparent; border: none;
                    font-weight: 600; text-decoration: underline; font-size: 13px; }

#dayLabel { color: @ink3; font-size: 12px; font-weight: 600; }
#author { font-weight: 600; }
#meta { color: @ink3; font-size: 12px; }
QPushButton#showMore { color: @navy; background: transparent; border: none;
                       font-weight: 600; font-size: 13px; padding: 0; text-align: left; }

#composer { background: @bg; border: 1px solid @line2; border-radius: 10px; }
QPlainTextEdit#input { background: transparent; border: none; color: @ink; font-size: 14px;
                       selection-background-color: @navySoft; selection-color: @ink; }
QPushButton#send { background: @navy; color: @onNavy; border: none; border-radius: 7px;
                   padding: 6px 16px; font-weight: 600; font-size: 13px; }
QPushButton#send:disabled { background: @sendOff; color: @bg; }

#opts QLabel, #opts QCheckBox { color: @ink2; font-size: 12px; background: transparent; }
#opts QLabel#optsHint { color: @ink3; }
QComboBox { border: 1px solid @line2; border-radius: 6px; padding: 3px 8px; background: @bg;
            color: @ink; font-size: 12px; min-width: 110px; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox::down-arrow { image: url(@chevronUrl); width: 11px; height: 11px; }
QComboBox QAbstractItemView { background: @bg; color: @ink; border: 1px solid @line2;
                              selection-background-color: @sel; selection-color: @ink; outline: 0; }
QCheckBox { spacing: 7px; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 3px;
                       border: 1px solid @line2; background: @bg; }
QCheckBox::indicator:checked { background: @navy; border-color: @navy; image: url(@checkUrl); }

QMenu { background: @bg; border: 1px solid @line2; padding: 4px; border-radius: 8px; }
QMenu::item { padding: 6px 16px; border-radius: 5px; color: @ink; }
QMenu::item:selected { background: @sel; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @line2; border-radius: 3px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QToolTip { background: @ink; color: @bg; border: none; padding: 4px 8px; }

QDialog#privacyDialog { background: @bg; }
#warnBadge { background: @bannerBg; border: 1px solid @bannerLine; border-radius: 18px; }
#dlgTitle { font-size: 16px; font-weight: 600; }
#dlgText { color: @ink2; font-size: 13px; }
#gateCard { background: @bg; border: 1px solid @line2; border-radius: 12px; }
#gateTitle { font-size: 20px; font-weight: 700; }
#gateText { color: @ink2; font-size: 13px; }
#findings { background: @side; border: 1px solid @line2; border-radius: 8px; }
#findingRow { background: transparent; }
#findingRow[first="false"] { border-top: 1px solid @line; }
#findingRow QLabel { background: transparent; font-size: 13px; }
QLabel#masked { color: @ink2; font-family: "Cascadia Mono", Consolas, monospace; }
QPushButton#secondary { background: @bg; color: @ink; border: 1px solid @line2; border-radius: 7px;
                        padding: 6px 16px; font-weight: 600; font-size: 13px; }
QPushButton#secondary:hover { border-color: @ink3; }

/* Standard pop-ups (new chat name, invite, notices, confirmations) follow the
   panel theme instead of the Windows colours, which could be dark on dark. */
QDialog, QMessageBox { background: @bg; }
QDialog QLabel, QMessageBox QLabel { color: @ink; background: transparent; font-size: 13px; }
QDialog QLineEdit { background: @bg; color: @ink; border: 1px solid @line2; border-radius: 6px;
                    padding: 6px 8px; font-size: 13px;
                    selection-background-color: @navySoft; selection-color: @ink; }
QDialog QLineEdit:focus { border-color: @navy; }
QDialog QPushButton, QMessageBox QPushButton {
    background: @bg; color: @ink; border: 1px solid @line2; border-radius: 7px;
    padding: 6px 16px; font-weight: 600; font-size: 13px; min-width: 64px; }
QDialog QPushButton:hover, QMessageBox QPushButton:hover { border-color: @ink3; }
QDialog QPushButton:default, QMessageBox QPushButton:default {
    background: @navy; color: @onNavy; border-color: @navy; }
QDialog QPushButton:disabled, QMessageBox QPushButton:disabled { color: @ink3; }
QListView#mentionPopup { background: @bg; color: @ink; border: 1px solid @line2; border-radius: 6px;
                         padding: 4px; outline: 0; font-size: 13px;
                         selection-background-color: @sel; selection-color: @ink; }
QListView#mentionPopup::item { padding: 5px 8px; border-radius: 4px; }
"""


def build_qss() -> str:
    tokens = dict(T)
    tokens["chevronUrl"] = svg_file("chevron", T["ink3"], 2.4)
    tokens["checkUrl"] = svg_file("check", T["onNavy"], 3.5)
    out = QSS
    for key in sorted(tokens, key=len, reverse=True):  # longest first: @navySoft before @navy
        out = out.replace("@" + key, tokens[key])
    return out


# ----------------------------------------------------------------------- widgets

class Avatar(QWidget):
    """Circle with initials, painted from the active theme."""

    def __init__(self, initials: str, assistant: bool = False, size: int = 32, parent=None):
        super().__init__(parent)
        self.initials, self.assistant = initials, assistant
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg, fg = (T["navy"], T["onNavy"]) if self.assistant else (T["avBg"], T["avInk"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(bg))
        p.drawEllipse(self.rect())
        p.setPen(QColor(fg))
        p.setFont(ui_font(max(10, self.width() * 11 // 32), QFont.Weight.Bold))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.initials)


class ChatDelegate(QStyledItemDelegate):
    """Two-line chat row: title + time, then a one-line preview."""

    ROW_H = 54

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.ROW_H)

    def paint(self, p: QPainter, opt, index):
        chat: ChatSummary = index.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect.adjusted(0, 1, 0, -1)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        hovered = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T["sel"] if selected else T["hover"]))
            p.drawRoundedRect(QRectF(r), 7, 7)

        x, w = r.left() + 10, r.width() - 20
        strong = selected or chat.unread

        time_font = ui_font(12)
        tfm = QFontMetrics(time_font)
        time_w = tfm.horizontalAdvance(chat.time)

        title_font = ui_font(14, QFont.Weight.DemiBold if strong else QFont.Weight.Normal)
        fm = QFontMetrics(title_font)
        y_title = r.top() + 8
        p.setFont(title_font)
        p.setPen(QColor(T["ink"] if strong else T["ink2"]))
        title = fm.elidedText(chat.title, Qt.TextElideMode.ElideRight, w - time_w - 10)
        p.drawText(x, y_title + fm.ascent(), title)

        p.setFont(time_font)
        p.setPen(QColor(T["ink3"]))
        p.drawText(x + w - time_w, y_title + fm.ascent(), chat.time)

        prev_font = ui_font(12)
        pfm = QFontMetrics(prev_font)
        p.setFont(prev_font)
        preview = pfm.elidedText(chat.preview, Qt.TextElideMode.ElideRight, w)
        p.drawText(x, y_title + fm.height() + 2 + pfm.ascent(), preview)
        p.restore()


def markdown_to_html(text: str, mentions: list[str]) -> str:
    """Render Markdown with Qt, then highlight @mentions."""
    doc = QTextDocument()
    doc.setDefaultFont(ui_font(14))
    doc.setMarkdown(text, QTextDocument.MarkdownFeature.MarkdownDialectGitHub)

    # Chat-sized rhythm: modest headings, a small gap between paragraphs.
    block = doc.begin()
    while block.isValid():
        nxt = block.next()
        level = block.blockFormat().headingLevel()
        cur = QTextCursor(block)
        bf = QTextBlockFormat(block.blockFormat())
        bf.setTopMargin(6 if level else 0)
        bf.setBottomMargin(0 if not nxt.isValid() else (2 if block.textList() else 8))
        cur.setBlockFormat(bf)
        if level:
            cur.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cf = QTextCharFormat()
            cf.setProperty(QTextFormat.Property.FontSizeAdjustment, 0)
            cf.setProperty(QTextFormat.Property.FontPixelSize, 15)
            cf.setFontWeight(QFont.Weight.DemiBold)
            cur.mergeCharFormat(cf)
        block = nxt

    out = doc.toHtml()
    for name in mentions:
        token = "@" + html.escape(name)
        out = out.replace(token, f'<span style="color:{T["navy"]}; background-color:{T["navySoft"]};'
                                 f' font-weight:500;">&nbsp;{token}&nbsp;</span>')
    return out


class MessageWidget(QWidget):
    COLLAPSED_H = 190
    fileClicked = Signal(str)

    def __init__(self, msg: Message, parent=None):
        super().__init__(parent)
        self.msg = msg
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 10, 0, 10)
        row.setSpacing(12)
        row.addWidget(Avatar(msg.initials, msg.is_assistant, 32), 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(8)
        author = QLabel(msg.author)
        author.setObjectName("author")
        head.addWidget(author)
        if msg.via:
            via = QLabel(f"via {msg.via}")
            via.setObjectName("meta")
            head.addWidget(via)
        if msg.time:
            tm = QLabel(msg.time)
            tm.setObjectName("meta")
            head.addWidget(tm)
        head.addStretch(1)
        col.addLayout(head)

        self.body = QLabel()
        self.body.setObjectName("body")
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setOpenExternalLinks(True)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.body.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        col.addWidget(self.body)

        self.more = None
        if msg.text.count("\n") > 8 or len(msg.text) > 700:
            self._expanded = False
            self.body.setMaximumHeight(self.COLLAPSED_H)
            self.more = QPushButton("Show more")
            self.more.setObjectName("showMore")
            self.more.setCursor(Qt.CursorShape.PointingHandCursor)
            self.more.clicked.connect(self._toggle)
            col.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)

        if msg.files:
            links = "&nbsp;&nbsp; ".join(
                f'<a href="{html.escape(key, quote=True)}">📎 {html.escape(name)}</a>' for name, key in msg.files
            )
            self.files = QLabel(links)
            self.files.setObjectName("fileLinks")
            self.files.setWordWrap(True)
            self.files.setTextFormat(Qt.TextFormat.RichText)
            self.files.setOpenExternalLinks(False)
            self.files.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
            self.files.setCursor(Qt.CursorShape.PointingHandCursor)
            self.files.setToolTip("Click a file to save it to this computer")
            self.files.linkActivated.connect(self.fileClicked.emit)
            col.addWidget(self.files)

        row.addLayout(col, 1)
        self.refresh_theme()

    def _toggle(self):
        self._expanded = not self._expanded
        self.body.setMaximumHeight(16777215 if self._expanded else self.COLLAPSED_H)
        self.more.setText("Show less" if self._expanded else "Show more")
        self.body.updateGeometry()
        self.updateGeometry()

    def refresh_theme(self):
        self.body.setText(markdown_to_html(self.msg.text, self.msg.mentions))


class DayDivider(QWidget):
    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 14, 0, 6)
        lay.setSpacing(12)
        for i in range(3):
            if i == 1:
                lab = QLabel(label)
                lab.setObjectName("dayLabel")
                lay.addWidget(lab)
            else:
                line = QFrame()
                line.setObjectName("dayLine")
                lay.addWidget(line, 1, Qt.AlignmentFlag.AlignVCenter)


class ComposerEdit(QPlainTextEdit):
    """Enter sends, Shift+Enter adds a new line; grows with its content.

    Typing @ lists the chat's members; picking one inserts "@Name ".
    """

    submitted = Signal()
    MIN_H, MAX_H = 46, 160
    _MENTION_RE = re.compile(r"(?:^|(?<=\s))@([^\s@]{0,40})$")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("input")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(8)
        self._mention_names: list[str] = []
        self._completer = QCompleter(QStringListModel([], self), self)
        self._completer.setWidget(self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.activated.connect(self._insert_mention)
        self._completer.popup().setObjectName("mentionPopup")
        self.textChanged.connect(self._fit)
        self.textChanged.connect(self._update_mention_popup)
        self._fit()

    def set_mention_names(self, names) -> None:
        self._mention_names = sorted({str(n).strip() for n in names if str(n).strip()}, key=str.casefold)
        self._completer.model().setStringList(self._mention_names)
        if not self._mention_names:
            self._completer.popup().hide()

    def mention_popup_visible(self) -> bool:
        return self._completer.popup().isVisible()

    def _mention_prefix(self) -> str | None:
        cursor = self.textCursor()
        before = cursor.block().text()[: cursor.positionInBlock()]
        match = self._MENTION_RE.search(before)
        return match.group(1) if match else None

    def _update_mention_popup(self) -> None:
        popup = self._completer.popup()
        prefix = self._mention_prefix()
        if prefix is None or not self._mention_names:
            popup.hide()
            return
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount() == 0:
            popup.hide()
            return
        popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(max(220, popup.sizeHintForColumn(0) + 32))
        self._completer.complete(rect)

    def _insert_mention(self, name: str) -> None:
        prefix = self._mention_prefix()
        if prefix is None:
            return
        cursor = self.textCursor()
        cursor.movePosition(
            QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(prefix) + 1
        )
        cursor.insertText(f"@{name} ")
        self.setTextCursor(cursor)
        self._completer.popup().hide()

    def keyPressEvent(self, e):
        if self.mention_popup_visible() and e.key() in (
            Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Escape, Qt.Key.Key_Backtab
        ):
            e.ignore()  # the member list picks or closes
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
                e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            return
        super().keyPressEvent(e)

    def _fit(self):
        lines = max(1, int(self.document().documentLayout().documentSize().height()))
        h = lines * self.fontMetrics().lineSpacing() + 24
        self.setFixedHeight(max(self.MIN_H, min(self.MAX_H, h)))


# --------------------------------------------------------------------------- panel

class DataMondoPanel(QMainWindow):
    sendRequested = Signal(str)
    attachRequested = Signal()
    fileRequested = Signal(str)          # key of a shared file the user clicked to save
    chatSelected = Signal(str)
    newChatRequested = Signal()
    inviteRequested = Signal()
    signOutRequested = Signal()
    retryRequested = Signal()
    refreshRequested = Signal()
    contextClicked = Signal()           # open your workspace / project picker
    codexTargetChanged = Signal(str)
    syncToggled = Signal(bool)
    themeChanged = Signal(bool)         # True = dark

    def __init__(self):
        super().__init__()
        self.setWindowTitle("DataMondo")
        self.resize(1440, 900)
        self._dark = False
        self._icon_slots: list[tuple[object, str, str, int]] = []
        self._messages: list[MessageWidget] = []
        self._last_day: str | None = None
        self._chat_title = ""

        root = QWidget()
        root.setObjectName("main")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_sidebar())
        lay.addWidget(self._build_main(), 1)
        self.setCentralWidget(root)
        self.apply_theme(False)

    # ------------------------------------------------------------- building
    def _icon(self, widget, name: str, color_key: str = "ink2", px: int = 16):
        self._icon_slots.append((widget, name, color_key, px))

    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(280)
        v = QVBoxLayout(side)
        v.setContentsMargins(10, 16, 10, 10)
        v.setSpacing(2)

        self.wordmark = QLabel()
        self.wordmark.setContentsMargins(10, 0, 0, 0)
        self.wordmark.setFont(ui_font(16, QFont.Weight.ExtraBold))
        v.addWidget(self.wordmark)
        v.addSpacing(12)

        # workspace / project switcher
        self.ctx = QPushButton()
        self.ctx.setObjectName("ctx")
        self.ctx.setFixedHeight(50)
        self.ctx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ctx.clicked.connect(self.contextClicked)
        h = QHBoxLayout(self.ctx)
        h.setContentsMargins(10, 0, 10, 0)
        h.setSpacing(10)
        self.ctx_badge = QLabel("T")
        self.ctx_badge.setObjectName("ctxBadge")
        self.ctx_badge.setFixedSize(28, 28)
        self.ctx_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.ctx_l1, self.ctx_l2 = QLabel(), QLabel()
        self.ctx_l1.setObjectName("ctxL1")
        self.ctx_l2.setObjectName("ctxL2")
        texts.addWidget(self.ctx_l1)
        texts.addWidget(self.ctx_l2)
        self.ctx_arrow = QLabel()
        for w in (self.ctx_badge, self.ctx_l1, self.ctx_l2, self.ctx_arrow):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._icon(self.ctx_arrow, "updown", "ink3", 14)
        h.addWidget(self.ctx_badge)
        h.addLayout(texts, 1)
        h.addWidget(self.ctx_arrow)
        v.addWidget(self.ctx)
        v.addSpacing(10)

        new_chat = QPushButton("  New chat")
        new_chat.setObjectName("navStrong")
        new_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        new_chat.clicked.connect(self.newChatRequested)
        self._icon(new_chat, "pencil", "ink")
        v.addWidget(new_chat)

        section = QLabel("Chats")
        section.setObjectName("section")
        v.addWidget(section)

        self.chat_list = QListWidget()
        self.chat_list.setObjectName("chatList")
        self.chat_list.setItemDelegate(ChatDelegate(self.chat_list))
        self.chat_list.setMouseTracking(True)
        self.chat_list.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.chat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chat_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.chat_list.itemClicked.connect(
            lambda it: self.chatSelected.emit(it.data(Qt.ItemDataRole.UserRole).id))
        v.addWidget(self.chat_list, 1)

        invite = QPushButton("  Invite teammate")
        invite.setObjectName("nav")
        invite.setCursor(Qt.CursorShape.PointingHandCursor)
        invite.clicked.connect(self.inviteRequested)
        self._icon(invite, "invite")
        v.addWidget(invite)

        div = QFrame()
        div.setObjectName("divider")
        v.addWidget(div)

        acct = QHBoxLayout()
        acct.setContentsMargins(10, 6, 2, 0)
        acct.setSpacing(10)
        self.account_avatar = Avatar("?", size=24)
        self.account_name = QLabel()
        self.account_name.setObjectName("accountName")
        more = QToolButton()
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        menu.addAction("Sign out", self.signOutRequested.emit)
        more.setMenu(menu)
        self._icon(more, "more", "ink3")
        acct.addWidget(self.account_avatar)
        acct.addWidget(self.account_name, 1)
        acct.addWidget(more)
        v.addLayout(acct)
        return side

    def _build_main(self) -> QWidget:
        main = QWidget()
        v = QVBoxLayout(main)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # header
        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(56)
        h = QHBoxLayout(header)
        h.setContentsMargins(20, 0, 14, 0)
        h.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.members = QLabel()
        self.members.setObjectName("muted")
        refresh = QToolButton()
        refresh.setToolTip("Refresh")
        refresh.clicked.connect(self.refreshRequested)
        self._icon(refresh, "refresh")
        self.theme_btn = QToolButton()
        self.theme_btn.setToolTip("Toggle dark mode")
        self.theme_btn.clicked.connect(lambda: self.apply_theme(not self._dark))
        h.addWidget(self.title)
        h.addWidget(self.members)
        h.addStretch(1)
        h.addWidget(refresh)
        h.addWidget(self.theme_btn)
        v.addWidget(header)

        # connection banner
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        b = QHBoxLayout(self.banner)
        b.setContentsMargins(20, 8, 20, 8)
        b.setSpacing(10)
        self.banner_icon = QLabel()
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        retry = QPushButton("Retry")
        retry.setObjectName("retry")
        retry.setCursor(Qt.CursorShape.PointingHandCursor)
        retry.clicked.connect(self.retryRequested)
        self._icon(self.banner_icon, "alert", "bannerInk", 15)
        b.addWidget(self.banner_icon)
        b.addWidget(self.banner_text, 1)
        b.addWidget(retry)
        self.banner.hide()
        v.addWidget(self.banner)

        # message feed (centered 820px column)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setObjectName("feedViewport")
        body = QWidget()
        body.setObjectName("feedBody")
        center = QHBoxLayout(body)
        center.setContentsMargins(24, 8, 24, 8)
        center.addStretch(1)
        self.feed_col = QWidget()
        self.feed_col.setMaximumWidth(820)
        self.feed_col.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.feed = QVBoxLayout(self.feed_col)
        self.feed.setContentsMargins(0, 0, 0, 0)
        self.feed.setSpacing(0)
        self.feed.addStretch(1)
        center.addWidget(self.feed_col, 100)
        center.addStretch(1)
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._stick_to_bottom)
        v.addWidget(self.scroll, 1)

        # composer + options
        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(24, 10, 24, 14)
        fl.addStretch(1)
        fcol = QWidget()
        fcol.setMaximumWidth(820)
        fcol.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        fv = QVBoxLayout(fcol)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(9)

        composer = QFrame()
        composer.setObjectName("composer")
        cv = QVBoxLayout(composer)
        cv.setContentsMargins(6, 4, 8, 8)
        cv.setSpacing(0)
        self._pending_files: list[str] = []
        files_row = QHBoxLayout()
        files_row.setContentsMargins(8, 4, 4, 0)
        self.files_label = QLabel()
        self.files_label.setObjectName("muted")
        self.files_label.setWordWrap(True)
        self.files_clear = QToolButton()
        self.files_clear.setText("✕")
        self.files_clear.setToolTip("Remove attached files")
        self.files_clear.clicked.connect(lambda: self.set_pending_files([]))
        files_row.addWidget(self.files_label, 1)
        files_row.addWidget(self.files_clear)
        self.files_label.hide()
        self.files_clear.hide()
        cv.addLayout(files_row)
        self.input = ComposerEdit()
        self.input.submitted.connect(self._send)
        self.input.textChanged.connect(self._update_send_enabled)
        cv.addWidget(self.input)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        attach = QToolButton()
        attach.setToolTip("Attach files or images")
        attach.clicked.connect(self.attachRequested)
        self.attach_btn = attach
        self._icon(attach, "plus", "ink2", 17)
        mention = QToolButton()
        mention.setToolTip("Mention someone")
        mention.clicked.connect(lambda: (self.input.insertPlainText("@"), self.input.setFocus()))
        self._icon(mention, "at", "ink2", 17)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("send")
        self.send_btn.setEnabled(False)
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.clicked.connect(self._send)
        bar.addWidget(attach)
        bar.addWidget(mention)
        bar.addStretch(1)
        bar.addWidget(self.send_btn)
        cv.addLayout(bar)
        fv.addWidget(composer)

        opts = QWidget()
        opts.setObjectName("opts")
        ol = QHBoxLayout(opts)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(10)
        ol.addWidget(QLabel("Send replies to Codex chat"))
        self.codex_combo = QComboBox()
        self.codex_combo.currentTextChanged.connect(self.codexTargetChanged)
        ol.addWidget(self.codex_combo)
        ol.addSpacing(8)
        self.sync_box = QCheckBox("Show them on my next prompt")
        self.sync_box.toggled.connect(self.syncToggled)
        ol.addWidget(self.sync_box)
        ol.addStretch(1)
        hint = QLabel("Only messages sent here are shared")
        hint.setObjectName("optsHint")
        ol.addWidget(hint)
        fv.addWidget(opts)

        fl.addWidget(fcol, 100)
        fl.addStretch(1)
        v.addWidget(foot)
        return main

    # ------------------------------------------------------------ behaviour
    def _send(self):
        text = self.input.toPlainText().strip()
        if text or self._pending_files:
            self.sendRequested.emit(text)
            self.input.clear()

    def _update_send_enabled(self):
        self.send_btn.setEnabled(bool(self.input.toPlainText().strip() or self._pending_files))

    def pending_files(self) -> list[str]:
        return list(self._pending_files)

    def set_pending_files(self, paths: list[str]) -> None:
        """Files chosen with the attach button, sent with the next message."""
        self._pending_files = list(dict.fromkeys(paths))
        names = [os.path.basename(path) for path in self._pending_files]
        self.files_label.setText("Attached: " + ", ".join(names) if names else "")
        self.files_label.setVisible(bool(names))
        self.files_clear.setVisible(bool(names))
        self._update_send_enabled()

    def _stick_to_bottom(self, _min, maximum):
        self.scroll.verticalScrollBar().setValue(maximum)

    # ---------------------------------------------------------- public API
    def set_context(self, workspace: str, project: str):
        self.ctx_badge.setText(workspace[:1].upper() or "?")
        self.ctx_l1.setText(workspace)
        self.ctx_l2.setText(project)

    def set_account(self, name: str):
        self.account_name.setText(name)
        self.account_avatar.initials = "".join(p[0] for p in name.split()[:2]).upper()
        self.account_avatar.update()

    def set_chats(self, chats: list[ChatSummary], current_id: str | None = None):
        self.chat_list.clear()
        for chat in chats:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, chat)
            self.chat_list.addItem(item)
            if chat.id == current_id:
                item.setSelected(True)
                self.chat_list.setCurrentItem(item)

    def set_mention_names(self, names) -> None:
        """Names offered after typing @ (the chat's other members)."""
        self.input.set_mention_names(names)

    def set_chat_header(self, title: str, member_count: int):
        self._chat_title = title
        self.title.setText(title)
        self.members.setText(f"· {member_count} member{'s' if member_count != 1 else ''}")
        self.input.setPlaceholderText(f"Message {title}. Type @ to mention someone.")

    def set_messages(self, messages: list[Message]):
        for w in self._messages:
            w.deleteLater()
        while self.feed.count() > 1:  # keep the top stretch
            item = self.feed.takeAt(1)
            if item.widget():
                item.widget().deleteLater()
        self._messages.clear()
        self._last_day = None
        for m in messages:
            self.append_message(m)

    def append_message(self, msg: Message):
        if msg.day != self._last_day:
            self.feed.addWidget(DayDivider(msg.day))
            self._last_day = msg.day
        w = MessageWidget(msg)
        w.fileClicked.connect(self.fileRequested.emit)
        self._messages.append(w)
        self.feed.addWidget(w)

    def set_connection_error(self, text: str | None):
        """Show a banner (e.g. "Can't reach DataMondo…"); pass None to hide it."""
        self.banner_text.setText(text or "")
        self.banner.setVisible(bool(text))

    def set_codex_targets(self, names: list[str], current: str | None = None):
        self.codex_combo.blockSignals(True)
        self.codex_combo.clear()
        self.codex_combo.addItems(names)
        if current in names:
            self.codex_combo.setCurrentText(current)
        self.codex_combo.blockSignals(False)

    def set_sync_enabled(self, on: bool):
        self.sync_box.blockSignals(True)
        self.sync_box.setChecked(on)
        self.sync_box.blockSignals(False)

    def apply_theme(self, dark: bool):
        self._dark = dark
        T.clear()
        T.update(DARK if dark else LIGHT)
        QApplication.instance().setStyleSheet(build_qss())
        self.wordmark.setText(f'<span style="color:{T["navy"]}">DATA</span>'
                              f'<span style="color:{T["orange"]}">MONDO</span>')
        for widget, name, key, px in self._icon_slots:
            pm = svg_pixmap(name, T[key], px)
            if isinstance(widget, QLabel):
                widget.setPixmap(pm)
            else:
                widget.setIcon(QIcon(pm))
                widget.setIconSize(QSize(px, px))
        self.theme_btn.setIcon(QIcon(svg_pixmap("sun" if dark else "moon", T["ink2"], 16)))
        for m in self._messages:
            m.refresh_theme()
        self.centralWidget().update()
        self.chat_list.viewport().update()
        self.themeChanged.emit(dark)


# ------------------------------------------------------------------ privacy check

def mask_match(text: str, keep: int = 4) -> str:
    """Hide all but the last `keep` letters/digits: '+1 415 555 0134' -> '+• ••• ••• 0134'."""
    chars = list(text)
    alnum = [i for i, c in enumerate(chars) if c.isalnum()]
    for i in alnum[:-keep] if len(alnum) > keep else alnum:
        chars[i] = "•"
    return "".join(chars)


class PrivacyCheckDialog(QDialog):
    """Asks before a prompt with likely sensitive data leaves the machine.

    "Don't send" is the default button and Esc also cancels, so a stray Enter
    never sends the text.
    """

    def __init__(self, findings: list[tuple[str, str]], destination: str, parent=None):
        super().__init__(parent)
        self.setObjectName("privacyDialog")
        self.setWindowTitle("DataMondo privacy check")
        self.setModal(True)
        self.setFixedWidth(480)

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(0)

        top = QHBoxLayout()
        top.setSpacing(14)
        badge = QLabel()
        badge.setObjectName("warnBadge")
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(svg_pixmap("alert", T["bannerInk"], 18, 2.0))
        top.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

        texts = QVBoxLayout()
        texts.setSpacing(6)
        if len(findings) == 1:
            heading = f"Possible {findings[0][0].lower()} in this prompt"
        else:
            heading = f"{len(findings)} possible sensitive items in this prompt"
        title = QLabel(heading)
        title.setObjectName("dlgTitle")
        title.setWordWrap(True)
        sub = QLabel(f"If you continue, the prompt is sent to {destination}. "
                     "Check these before you send it.")
        sub.setObjectName("dlgText")
        sub.setWordWrap(True)
        texts.addWidget(title)
        texts.addWidget(sub)
        top.addLayout(texts, 1)
        v.addLayout(top)
        v.addSpacing(16)

        box = QFrame()
        box.setObjectName("findings")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        for i, (label, match) in enumerate(findings):
            row = QFrame()
            row.setObjectName("findingRow")
            row.setProperty("first", i == 0)
            h = QHBoxLayout(row)
            h.setContentsMargins(12, 9, 12, 9)
            h.addWidget(QLabel(label))
            h.addStretch(1)
            masked = QLabel(mask_match(match))
            masked.setObjectName("masked")
            h.addWidget(masked)
            bl.addWidget(row)
        v.addWidget(box)
        v.addSpacing(20)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        send = QPushButton("Send anyway")
        send.setObjectName("secondary")
        send.setAutoDefault(False)
        send.clicked.connect(self.accept)
        cancel = QPushButton("Don't send")
        cancel.setObjectName("send")
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        for b in (send, cancel):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            btns.addWidget(b)
        v.addLayout(btns)
        cancel.setFocus()


def confirm_sensitive(findings: list[tuple[str, str]],
                      destination: str = "your assistant's model provider",
                      parent=None, dark: bool = False) -> bool:
    """Show the privacy check and return True only if the user chose "Send anyway".

    Works inside the panel or on its own (e.g. from a hook script):
        if not confirm_sensitive([("Phone number", "+1 415 555 0134")]): sys.exit(2)
    """
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
        app.setFont(ui_font(14))
    if not app.styleSheet():
        T.clear()
        T.update(DARK if dark else LIGHT)
        app.setStyleSheet(build_qss())
    dlg = PrivacyCheckDialog(findings, destination, parent)
    return dlg.exec() == QDialog.DialogCode.Accepted


# ---------------------------------------------------------------------------- demo

SHAWARMA = """## Shawarma ingredients

**Meat** (pick one)
- Chicken thighs, beef, or lamb, thinly sliced

**Marinade**
- Garlic, lemon juice, olive oil
- Plain yogurt (common for chicken)
- Salt and black pepper

**Spices**
- Cumin, paprika, coriander, turmeric
- Cinnamon, allspice, cardamom

**Wrap and toppings**
- Pita, lettuce, tomatoes, onions with sumac
- Cucumbers, pickles, parsley
"""


def demo(panel: DataMondoPanel):
    panel.set_context("Toheed_organization", "Getting started")
    panel.set_account("Toheed Soudagar")
    panel.set_chats([
        ChatSummary("1", "Antigravity Just say Hi", "You: @Toheed soudagar", "7:06 PM"),
        ChatSummary("2", "Can you summarize each file", "Toheed: Here's a summary of each file…", "6:40 PM", True),
        ChatSummary("3", "Hi we are testing plugin", "Toheed: Plugin installed, restarting now", "Yesterday", True),
        ChatSummary("4", "Testing MCP", "You: list_shared_chats works", "Nov 28"),
        ChatSummary("5", "Getting started", "No messages yet", "Nov 27"),
        ChatSummary("6", "Share chat testing", "You: DM sync 0.2.9 OK", "Nov 27"),
    ], current_id="1")
    panel.set_chat_header("Antigravity Just say Hi", 2)
    panel.set_connection_error("Can't reach DataMondo. Check your internet connection. "
                               "Messages you send will wait until it's back.")
    panel.set_messages([
        Message("Toheed Soudagar", SHAWARMA, "6:57 PM", via="Claude Code"),
        Message("Toheed Soudagar", "Hi", "7:02 PM"),
        Message("Assistant", "Hi! 👋\n\nI see there's been a lot of conversation about the Antigravity "
                "Windows plugin setup and DataMondo integration. The sign-in is finished and the MCP "
                "config has been corrected with the `enabledTools` array.", "7:03 PM",
                initials="A", is_assistant=True),
        Message("Toheed Soudagar", "@Toheed soudagar", "7:06 PM", mentions=["Toheed soudagar"]),
    ])
    panel.set_codex_targets(["new-chat", "datamondo-plugin"], "new-chat")
    panel.set_sync_enabled(True)

    # local echo so the demo feels alive
    panel.sendRequested.connect(
        lambda text: panel.append_message(Message("Toheed Soudagar", text, "now")))
    panel.retryRequested.connect(lambda: panel.set_connection_error(None))


def main():
    app = QApplication(sys.argv)
    app.setFont(ui_font(14))

    if "--privacy" in sys.argv:  # preview the privacy check on its own
        T.update(DARK if "--dark" in sys.argv else LIGHT)
        app.setStyleSheet(build_qss())
        dlg = PrivacyCheckDialog([("Phone number", "+1 415 555 0134"),
                                  ("Email address", "sam@example.com")],
                                 "Claude (Anthropic)")
        if "--screenshot" in sys.argv:
            out = sys.argv[sys.argv.index("--screenshot") + 1]
            dlg.show()
            QTimer.singleShot(500, lambda: (dlg.grab().save(out), app.quit()))
            sys.exit(app.exec())
        print("Send anyway" if dlg.exec() else "Don't send")
        return

    panel = DataMondoPanel()
    demo(panel)
    if "--dark" in sys.argv:
        panel.apply_theme(True)
    panel.show()
    if "--screenshot" in sys.argv:
        out = sys.argv[sys.argv.index("--screenshot") + 1]
        QTimer.singleShot(600, lambda: (panel.grab().save(out), app.quit()))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
