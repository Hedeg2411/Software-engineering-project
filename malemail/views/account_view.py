"""Account page: switch active account, add another account, log out (FR-02, FR-03)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from malemail.models.entities import Account
from malemail.views import icons
from malemail.views.theme import Palette
from malemail.views.widgets import icon_label

PROVIDER_NAME = {"google": "Gmail", "microsoft": "Outlook"}


class AccountView(QWidget):
    switch_requested = Signal(int)
    add_requested = Signal()
    logout_requested = Signal(object)  # Account

    def __init__(self, parent=None):
        super().__init__(parent)
        self._accounts: list[Account] = []
        self._palette: Optional[Palette] = None
        self._busy = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel("Account")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        self._add = QPushButton("  Add account")
        self._add.setObjectName("PrimaryButton")
        self._add.setIconSize(QSize(18, 18))
        self._add.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add.clicked.connect(self.add_requested.emit)
        header.addWidget(self._add)
        outer.addLayout(header)

        hint = QLabel(
            "Only one account is active at a time. The inbox, folders and the sender of new mail follow the active account."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        self._list = QVBoxLayout(host)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(10)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)

    def set_accounts(self, accounts: list[Account]) -> None:
        self._accounts = accounts
        self._render()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._add.setEnabled(not busy)
        self._render()

    def _render(self) -> None:
        while self._list.count():
            item = self._list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not self._accounts:
            empty = QLabel("No accounts. Add one to get started.")
            empty.setObjectName("Faint")
            self._list.addWidget(empty)
        for account in self._accounts:
            self._list.addWidget(self._card(account))
        self._list.addStretch()

    def _card(self, account: Account) -> QWidget:
        p = self._palette
        card = QFrame()
        card.setObjectName("AccountCard")
        if account.is_active and p:
            card.setStyleSheet(f"#AccountCard {{ border: 1px solid {p.accent_hover}; }}")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(12)
        row.addWidget(icon_label("google" if account.provider == "google" else "outlook", "#000", 28))
        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel(account.display_name or account.email)
        name.setStyleSheet("font-size: 15px; font-weight: 600;")
        text.addWidget(name)
        detail = QLabel(f"{account.email}  ·  {PROVIDER_NAME.get(account.provider, account.provider)}")
        detail.setObjectName("Muted")
        text.addWidget(detail)
        row.addLayout(text, 1)
        if account.is_active:
            badge = QLabel("Active")
            badge.setObjectName("Chip")
            badge.setStyleSheet("padding: 3px 10px;")
            row.addWidget(badge)
        else:
            switch = QPushButton("Switch to")
            switch.setEnabled(not self._busy)
            switch.clicked.connect(lambda _=False, a=account: self.switch_requested.emit(a.id))
            row.addWidget(switch)
        logout = QPushButton("  Log out")
        logout.setObjectName("DangerButton")
        if p:
            logout.setIcon(icons.icon("logout", p.danger, 16))
        logout.setEnabled(not self._busy)
        logout.clicked.connect(lambda _=False, a=account: self.logout_requested.emit(a))
        row.addWidget(logout)
        return card

    def apply_theme(self, p: Palette) -> None:
        self._palette = p
        self._add.setIcon(icons.icon("user_plus", p.accent_text, 18))
        self._render()
