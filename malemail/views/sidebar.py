"""Left navigation (mockups 2-4): Compose, folders, Calendar, Account, Settings."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from malemail import config
from malemail.views import icons
from malemail.views.login_view import wordmark
from malemail.views.theme import Palette
from malemail.views.widgets import Spinner, repolish

NAV_ITEMS = [
    ("inbox", "Inbox", "inbox"),
    ("favorites", "Favorites", "star"),
    ("calendar", "Calendar", "calendar"),
    ("sent", "Sent", "send"),
    ("spam", "Spam", "spam"),
    ("drafts", "Drafts", "drafts"),
    ("trash", "Trash", "trash"),
]
BOTTOM_ITEMS = [("account", "Account", "account"), ("settings", "Settings", "settings")]


class Sidebar(QFrame):
    navigate = Signal(str)
    compose_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(178)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 14)
        layout.setSpacing(4)

        brand = QHBoxLayout()
        brand.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(
            QPixmap(str(config.resource_path("logo.png"))).scaled(
                38, 38, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        brand.addWidget(logo)
        self._wordmark = QLabel()
        self._wordmark.setObjectName("Wordmark")
        brand.addWidget(self._wordmark)
        brand.addStretch()
        layout.addLayout(brand)
        layout.addSpacing(10)

        self._compose = QPushButton("  Compose")
        self._compose.setObjectName("ComposeButton")
        self._compose.setIconSize(QSize(18, 18))
        self._compose.setCursor(Qt.CursorShape.PointingHandCursor)
        self._compose.clicked.connect(self.compose_requested.emit)
        layout.addWidget(self._compose)
        layout.addSpacing(8)

        self._buttons: dict[str, tuple[QPushButton, str]] = {}
        for key, label, icon_name in NAV_ITEMS:
            layout.addWidget(self._make_button(key, label, icon_name))
        layout.addStretch()

        status = QHBoxLayout()
        status.setContentsMargins(8, 0, 0, 6)
        self._spinner = Spinner(14)
        self._status = QLabel("")
        self._status.setObjectName("SidebarStatus")
        status.addWidget(self._spinner)
        status.addWidget(self._status)
        status.addStretch()
        layout.addLayout(status)

        for key, label, icon_name in BOTTOM_ITEMS:
            layout.addWidget(self._make_button(key, label, icon_name))
        self._active = ""
        self._syncing = False
        self._offline = False
        self._palette: Palette | None = None

    def _make_button(self, key: str, label: str, icon_name: str) -> QPushButton:
        button = QPushButton(f"  {label}")
        button.setObjectName("NavButton")
        button.setIconSize(QSize(20, 20))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self.navigate.emit(key))
        self._buttons[key] = (button, icon_name)
        return button

    def set_active(self, key: str) -> None:
        self._active = key
        for name, (button, _) in self._buttons.items():
            button.setProperty("active", name == key)
            repolish(button)
        self._compose.setProperty("active", key == "compose")
        repolish(self._compose)

    def set_syncing(self, syncing: bool) -> None:
        self._syncing = syncing
        self._refresh_status()

    def set_offline(self, offline: bool) -> None:
        self._offline = offline
        self._refresh_status()

    def _refresh_status(self) -> None:
        if self._syncing:
            self._spinner.start()
            self._status.setText("Syncing …")
        else:
            self._spinner.stop()
            self._status.setText("Offline – cached mail" if self._offline else "")

    def apply_theme(self, p: Palette) -> None:
        self._palette = p
        self._wordmark.setText(wordmark(p.text, "#3fb3e6", 22))
        self._compose.setIcon(icons.icon("plus", p.text, 18))
        for _name, (button, icon_name) in self._buttons.items():
            button.setIcon(icons.icon(icon_name, p.muted, 20))
        self._spinner.set_color(p.muted)
