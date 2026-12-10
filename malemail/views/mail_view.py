"""Main mail page (mockup 2): search bar, action toolbar, email list and viewer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from malemail.models.entities import Email, EmailSummary
from malemail.views import icons
from malemail.views.email_viewer import EmailViewer
from malemail.views.theme import Palette, qcolor
from malemail.views.widgets import IconSpinner, ToolbarAction, repolish

EMPTY_TEXT = {
    "inbox": "Your inbox is empty",
    "favorites": "No favorites yet",
    "sent": "No sent emails",
    "spam": "No spam",
    "drafts": "No drafts",
    "trash": "Trash is empty",
    "search": "No results",
}


class EmailListModel(QAbstractListModel):
    SummaryRole = Qt.ItemDataRole.UserRole + 1

    def __init__(self):
        super().__init__()
        self._rows: list[EmailSummary] = []

    def set_rows(self, rows: list[EmailSummary]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        if role == self.SummaryRole:
            return row
        if role == Qt.ItemDataRole.DisplayRole:
            return row.subject
        return None

    def row_of(self, email_id: int) -> int:
        for i, row in enumerate(self._rows):
            if row.id == email_id:
                return i
        return -1

    def update_flags(self, email: Email) -> None:
        i = self.row_of(email.id)
        if i >= 0:
            self._rows[i].is_read = email.is_read
            self._rows[i].is_flagged = email.is_flagged
            idx = self.index(i)
            self.dataChanged.emit(idx, idx)

    def remove(self, email_id: int) -> int:
        i = self.row_of(email_id)
        if i >= 0:
            self.beginRemoveRows(QModelIndex(), i, i)
            self._rows.pop(i)
            self.endRemoveRows()
        return i


def _short_date(value: Optional[datetime]) -> str:
    if value is None:
        return ""
    local = value.astimezone()
    now = datetime.now(timezone.utc).astimezone()
    if local.date() == now.date():
        return local.strftime("%H:%M")
    if local.year == now.year:
        return local.strftime("%d %b")
    return local.strftime("%d-%m-%Y")


class EmailCardDelegate(QStyledItemDelegate):
    """Paints each email as a rounded card: subject, sender, date, star, unread dot."""

    HEIGHT = 74
    GAP = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.palette: Optional[Palette] = None

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(option.rect.width(), self.HEIGHT + self.GAP)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        p = self.palette
        row: EmailSummary = index.data(EmailListModel.SummaryRole)
        if p is None or row is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(2, 0, -4, -self.GAP)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        fill = p.card_selected if selected else (p.card_hover if hovered else p.card)
        painter.fillPath(path, qcolor(fill))
        painter.setPen(QPen(qcolor(p.border_strong if selected else p.border), 1))
        painter.drawPath(path)

        left = rect.left() + 12
        right_pad = 30
        if not row.is_read:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(p.accent_hover))
            painter.drawEllipse(rect.left() + 4, rect.top() + 14, 5, 5)

        date_text = _short_date(row.date)
        small = QFont(option.font)
        small.setPointSizeF(max(8.0, option.font.pointSizeF() - 1))
        painter.setFont(small)
        painter.setPen(qcolor(p.muted))
        date_width = QFontMetrics(small).horizontalAdvance(date_text)
        painter.drawText(QRect(rect.right() - date_width - 10, rect.top() + 8, date_width, 16), Qt.AlignmentFlag.AlignRight, date_text)

        subject_font = QFont(option.font)
        subject_font.setPointSizeF(option.font.pointSizeF() + 1.5)
        subject_font.setWeight(QFont.Weight.Bold if not row.is_read else QFont.Weight.DemiBold)
        painter.setFont(subject_font)
        painter.setPen(qcolor(p.text))
        subject_rect = QRect(left, rect.top() + 6, rect.width() - 24 - date_width - right_pad + 18, 42)
        metrics = QFontMetrics(subject_font)
        subject = row.subject or "(no subject)"
        lines = self._wrap(subject, metrics, subject_rect.width(), 2)
        painter.drawText(subject_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, "\n".join(lines))

        sender_font = QFont(option.font)
        sender_font.setPointSizeF(option.font.pointSizeF() + 0.5)
        painter.setFont(sender_font)
        painter.setPen(qcolor(p.muted))
        sender = row.sender_name or row.sender
        if row.folder in ("sent", "drafts"):
            sender = row.sender
        sender_rect = QRect(left, rect.bottom() - 22, rect.width() - 24 - right_pad, 18)
        painter.drawText(sender_rect, Qt.AlignmentFlag.AlignLeft, QFontMetrics(sender_font).elidedText(sender, Qt.TextElideMode.ElideRight, sender_rect.width()))

        icon_x = rect.right() - 26
        if row.is_flagged:
            painter.drawPixmap(icon_x, rect.top() + (rect.height() - 18) // 2 + 4, icons.pixmap("star", p.star, 18, filled=True))
        elif row.has_attachments:
            painter.drawPixmap(icon_x, rect.top() + (rect.height() - 16) // 2 + 6, icons.pixmap("paperclip", p.muted, 16))
        painter.restore()

    @staticmethod
    def _wrap(text: str, metrics: QFontMetrics, width: int, max_lines: int) -> list[str]:
        """Word-wrap into at most max_lines lines; the last line is elided."""
        words = text.split()
        lines: list[str] = []
        current = ""
        i = 0
        while i < len(words) and len(lines) < max_lines - 1:
            candidate = f"{current} {words[i]}".strip()
            if metrics.horizontalAdvance(candidate) <= width or not current:
                current = candidate
                i += 1
            else:
                lines.append(current)
                current = ""
        rest = f"{current} {' '.join(words[i:])}".strip()
        if rest:
            lines.append(metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width))
        return lines


class MailView(QWidget):
    search_changed = Signal(str)
    email_selected = Signal(int)
    reply_requested = Signal(object)
    reply_all_requested = Signal(object)
    forward_requested = Signal(object)
    favorite_requested = Signal(object)
    read_toggle_requested = Signal(object)
    delete_requested = Signal(object)
    restore_requested = Signal(object)
    draft_open_requested = Signal(object)
    refresh_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._palette: Optional[Palette] = None
        self._view = "inbox"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 16, 14)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(6)
        search_box = QWidget()
        search_box.setFixedWidth(258)
        search_layout = QHBoxLayout(search_box)
        search_layout.setContentsMargins(0, 0, 0, 0)
        self._search = QLineEdit()
        self._search.setObjectName("SearchField")
        self._search.setPlaceholderText("Search")
        self._search.setClearButtonEnabled(True)
        search_layout.addWidget(self._search)
        self._search_icon = QLabel(self._search)
        self._search_icon.setGeometry(13, 11, 20, 20)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(lambda: self.search_changed.emit(self._search.text().strip()))
        self._search.textChanged.connect(lambda _: self._search_timer.start())
        self._search.returnPressed.connect(lambda: (self._search_timer.stop(), self.search_changed.emit(self._search.text().strip())))
        top.addWidget(search_box)
        top.addStretch()

        self.refresh_action = ToolbarAction("refresh", "Refresh")
        self.refresh_action.setToolTip("Check for new mail (F5)")
        self.refresh_action.spinner = IconSpinner(self.refresh_action, "refresh", 24)
        self.refresh_action.clicked.connect(self.refresh_requested.emit)
        top.addWidget(self.refresh_action)
        divider = QFrame()
        divider.setObjectName("ToolbarDivider")
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFixedHeight(36)
        top.addWidget(divider)

        self.actions: dict[str, ToolbarAction] = {}
        for key, icon_name, text in (
            ("edit", "signature", "Edit"),
            ("reply", "reply", "Reply"),
            ("reply_all", "reply_all", "Reply All"),
            ("forward", "forward", "Forward"),
            ("favorite", "star", "Favorite"),
            ("read", "mail", "Unread"),
            ("restore", "inbox", "Move to Inbox"),
            ("delete", "trash", "Delete"),
        ):
            action = ToolbarAction(icon_name, text)
            action.clicked.connect(lambda _=False, k=key: self._action(k))
            top.addWidget(action)
            self.actions[key] = action
        layout.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(14)
        list_column = QVBoxLayout()
        self._list = QListView()
        self._list.setObjectName("EmailList")
        self._list.setFixedWidth(258)
        self._list.setMouseTracking(True)
        self._list.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self._list.setUniformItemSizes(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._model = EmailListModel()
        self._delegate = EmailCardDelegate(self._list)
        self._list.setModel(self._model)
        self._list.setItemDelegate(self._delegate)
        self._list.selectionModel().currentChanged.connect(self._on_current)
        self._list.doubleClicked.connect(self._on_double_click)
        list_column.addWidget(self._list)
        self._empty = QLabel("")
        self._empty.setObjectName("Faint")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._empty.setFixedWidth(258)
        list_column.addWidget(self._empty)
        body.addLayout(list_column)

        self.viewer = EmailViewer()
        body.addWidget(self.viewer, 1)
        layout.addLayout(body, 1)

        QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self._list, activated=lambda: self._action("delete"))
        self._update_actions()

    # --------------------------------------------------------------- data
    def set_view(self, view: str) -> None:
        self._view = view
        self._update_actions()
        if self._search.text():
            self._search.blockSignals(True)
            self._search.clear()
            self._search.blockSignals(False)

    def set_emails(self, view: str, rows: list[EmailSummary]) -> None:
        current = self.viewer.current()
        self._model.set_rows(rows)
        self._empty.setText(EMPTY_TEXT.get(view, "No emails") if not rows else "")
        self._empty.setVisible(not rows)
        self._list.setVisible(bool(rows))
        if current is not None:
            row = self._model.row_of(current.id)
            if row >= 0:
                self._list.selectionModel().blockSignals(True)
                self._list.setCurrentIndex(self._model.index(row))
                self._list.selectionModel().blockSignals(False)
            else:
                self.viewer.clear()
        self._update_actions()

    def show_email(self, email: Email) -> None:
        self.viewer.show_email(email)
        self._update_actions()

    def update_email(self, email: Email) -> None:
        self._model.update_flags(email)
        if self.viewer.current() and self.viewer.current().id == email.id:
            self.viewer.current().is_read = email.is_read
            self.viewer.current().is_flagged = email.is_flagged
        self._update_actions()

    def remove_email(self, email_id: int) -> None:
        current = self.viewer.current()
        row = self._model.remove(email_id)
        if current is not None and current.id == email_id:
            self.viewer.clear()
            if self._model.rowCount() and row >= 0:
                self._list.setCurrentIndex(self._model.index(min(row, self._model.rowCount() - 1)))
        self._update_actions()

    def focus_search(self) -> None:
        self._search.setFocus()
        self._search.selectAll()

    # ------------------------------------------------------------ actions
    def _on_current(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if current.isValid():
            summary: EmailSummary = current.data(EmailListModel.SummaryRole)
            self.email_selected.emit(summary.id)

    def _on_double_click(self, index: QModelIndex) -> None:
        summary: EmailSummary = index.data(EmailListModel.SummaryRole)
        if summary and summary.folder == "drafts":
            email = self.viewer.current()
            if email is not None and email.id == summary.id:
                self.draft_open_requested.emit(email)

    def _action(self, key: str) -> None:
        email = self.viewer.current()
        if email is None:
            return
        {
            "edit": self.draft_open_requested,
            "reply": self.reply_requested,
            "reply_all": self.reply_all_requested,
            "forward": self.forward_requested,
            "favorite": self.favorite_requested,
            "read": self.read_toggle_requested,
            "restore": self.restore_requested,
            "delete": self.delete_requested,
        }[key].emit(email)

    def set_refreshing(self, running: bool) -> None:
        """Clear feedback for Refresh: spinning icon, 'Refreshing …' label, button locked."""
        self.refresh_action.setEnabled(not running)
        self.refresh_action.setText("Refreshing …" if running else "Refresh")
        self.refresh_action.setProperty("busy", running)
        repolish(self.refresh_action)
        if running:
            self.refresh_action.spinner.start(self._palette.accent if self._palette else "#2f80d8")
        else:
            self.refresh_action.spinner.stop()
            if self._palette:
                self.refresh_action.apply_theme(self._palette)

    def _update_actions(self) -> None:
        email = self.viewer.current()
        drafts = self._view == "drafts"
        # Drafts only offer Edit (opens the composer) and Delete.
        # "Move to Inbox" is only offered for an email that is in Trash.
        in_trash = email is not None and email.folder == "trash"
        for key, action in self.actions.items():
            if drafts:
                visible = key in ("edit", "delete")
            elif key == "restore":
                visible = in_trash or (email is None and self._view == "trash")
            else:
                visible = key != "edit"
            action.setVisible(visible)
            action.setEnabled(email is not None)
        self.actions["restore"].setToolTip("Move the email back to the Inbox")
        flagged = bool(email and email.is_flagged)
        self.actions["favorite"].set_filled(flagged)
        self.actions["favorite"].setText("Unfavorite" if flagged else "Favorite")
        is_read = bool(email and email.is_read)
        self.actions["read"].icon_name = "mail" if is_read else "mail_open"
        self.actions["read"].setText("Unread" if is_read else "Read")
        self.actions["read"].setToolTip("Mark as unread" if is_read else "Mark as read")
        if self._palette:
            for action in self.actions.values():
                action.apply_theme(self._palette)

    def apply_theme(self, p: Palette) -> None:
        self._palette = p
        self._delegate.palette = p
        self._search_icon.setPixmap(icons.pixmap("search", p.muted, 20))
        self.viewer.apply_theme(p)
        self._update_actions()
        self.refresh_action.apply_theme(p)
        self._list.viewport().update()
