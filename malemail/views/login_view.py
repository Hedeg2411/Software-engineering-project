"""Log-in page (mockup 1): provider buttons that start the OAuth2 browser flow."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from malemail import config
from malemail.views import icons
from malemail.views.theme import Palette, qcolor
from malemail.views.widgets import Spinner


def wordmark(first: str, second: str, size: int = 26) -> str:
    return (
        f'<span style="font-size:{size}px; font-weight:800; color:{first};">Male</span>'
        f'<span style="font-size:{size}px; font-weight:800; color:{second};">Mail</span>'
    )


class LoginView(QWidget):
    login_requested = Signal(str)  # "google" | "microsoft"
    settings_requested = Signal()
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("LoginPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)

        top = QHBoxLayout()
        self._back = QPushButton("  Back")
        self._back.setObjectName("LinkButton")
        self._back.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back.clicked.connect(self.back_requested.emit)
        self._back.hide()
        top.addWidget(self._back)
        top.addStretch()
        outer.addLayout(top)
        outer.addStretch(1)

        self._card = QFrame()
        self._card.setObjectName("LoginCard")
        self._card.setFixedWidth(340)
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 8)
        shadow.setColor(qcolor("rgba(0, 0, 0, 0.35)"))
        self._card.setGraphicsEffect(shadow)
        card = QVBoxLayout(self._card)
        card.setContentsMargins(36, 24, 36, 40)
        card.setSpacing(6)

        logo = QLabel()
        logo.setPixmap(
            QPixmap(str(config.resource_path("logo.png"))).scaled(
                84, 84, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.addWidget(logo)
        self._wordmark = QLabel()
        self._wordmark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.addWidget(self._wordmark)
        card.addSpacing(14)

        title = QLabel("Log in to your email")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 23px;")
        card.addWidget(title)
        subtitle = QLabel("Choose your provider to get started")
        subtitle.setObjectName("Muted")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.addWidget(subtitle)
        card.addSpacing(16)

        self._gmail = QPushButton("  Sign in with Gmail")
        self._gmail.setObjectName("GmailButton")
        self._gmail.setIcon(icons.icon("google", size=22))
        self._gmail.setIconSize(QSize(22, 22))
        self._gmail.setCursor(Qt.CursorShape.PointingHandCursor)
        self._gmail.clicked.connect(lambda: self.login_requested.emit("google"))
        card.addWidget(self._gmail)
        card.addSpacing(8)

        self._outlook = QPushButton("  Sign in with Outlook")
        self._outlook.setObjectName("OutlookButton")
        self._outlook.setIcon(icons.icon("outlook", size=24))
        self._outlook.setIconSize(QSize(24, 24))
        self._outlook.setCursor(Qt.CursorShape.PointingHandCursor)
        self._outlook.clicked.connect(lambda: self.login_requested.emit("microsoft"))
        card.addWidget(self._outlook)

        status = QHBoxLayout()
        status.setContentsMargins(0, 12, 0, 0)
        self._spinner = Spinner(16)
        self._status = QLabel("")
        self._status.setObjectName("Muted")
        self._status.setWordWrap(True)
        status.addStretch()
        status.addWidget(self._spinner)
        status.addWidget(self._status)
        status.addStretch()
        card.addLayout(status)

        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self._card)
        row.addStretch()
        outer.addLayout(row)
        outer.addStretch(1)

        bottom = QHBoxLayout()
        self._gear = QPushButton()
        self._gear.setObjectName("FormatButton")
        self._gear.setToolTip("Settings")
        self._gear.setIconSize(QSize(22, 22))
        self._gear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._gear.clicked.connect(self.settings_requested.emit)
        bottom.addWidget(self._gear)
        bottom.addStretch()
        outer.addLayout(bottom)

    def set_can_go_back(self, can: bool) -> None:
        self._back.setVisible(can)

    def set_busy(self, busy: bool, message: str = "") -> None:
        self._gmail.setEnabled(not busy)
        self._outlook.setEnabled(not busy)
        self._status.setText(message if busy else "")
        if busy:
            self._spinner.start()
        else:
            self._spinner.stop()

    def apply_theme(self, p: Palette) -> None:
        male = "#1b3a62" if p.key == "dark" else "#1b3a62"
        self._wordmark.setText(wordmark(male, "#3fb3e6", 28))
        self._gear.setIcon(icons.icon("settings", p.muted, 22))
        self._back.setIcon(icons.icon("arrow_left", p.accent_hover, 16))
        self._spinner.set_color(p.text)
        bg = "rgba(255, 255, 255, 0.20)" if p.key == "dark" else "rgba(255, 255, 255, 0.70)"
        self._card.setStyleSheet(f"#LoginCard {{ background: {bg}; }}")
