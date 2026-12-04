"""Email Viewer (FR-14): header, attachments and a QWebEngineView body.

JavaScript is disabled for email content, and clicked links open in the
system browser instead of inside the client (security tests, Test Plan 4.2).
"""

from __future__ import annotations

import html
import re
import tempfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget

from malemail.models.entities import Attachment, Email
from malemail.views.theme import Palette
from malemail.views.widgets import AttachmentChip, FlowLayout

MAX_INLINE_HTML = 1_500_000  # QWebEngineView.setHtml is limited to ~2 MB


class _ExternalLinkPage(QWebEnginePage):
    def acceptNavigationRequest(self, url: QUrl, nav_type, is_main_frame: bool) -> bool:
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            QDesktopServices.openUrl(url)
            return False
        return True

    def createWindow(self, _type):
        # target="_blank" links: hand the URL to the system browser
        page = _ExternalLinkPage(self)
        page.urlChanged.connect(lambda url: (QDesktopServices.openUrl(url), page.deleteLater()))
        return page


def _format_date(email: Email) -> str:
    if not email.date:
        return ""
    return email.date.astimezone().strftime("%d %b %Y, %H:%M")


class EmailViewer(QFrame):
    attachment_open = Signal(object)  # Attachment
    attachment_save = Signal(object)
    attachment_to_calendar = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("ViewerCard")
        self._palette: Optional[Palette] = None
        self._email: Optional[Email] = None
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="malemail_view_"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(4)

        self._from = QLabel()
        self._from.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._from.setStyleSheet("font-size: 16px;")
        self._subject = QLabel()
        self._subject.setWordWrap(True)
        self._subject.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._subject.setStyleSheet("font-size: 16px;")
        self._meta = QLabel()
        self._meta.setObjectName("Muted")
        self._meta.setWordWrap(True)
        layout.addWidget(self._from)
        layout.addWidget(self._subject)
        layout.addWidget(self._meta)

        self._attachments = QWidget()
        self._attachment_flow = FlowLayout(self._attachments)
        layout.addWidget(self._attachments)

        separator = QFrame()
        separator.setObjectName("Separator")
        layout.addSpacing(6)
        layout.addWidget(separator)
        layout.addSpacing(6)

        self._web = QWebEngineView()
        self._page = _ExternalLinkPage(self._web)
        settings = self._page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
        self._page.setBackgroundColor(Qt.GlobalColor.transparent)
        self._web.setPage(self._page)
        self._web.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        layout.addWidget(self._web, 1)

        self._empty = QLabel("Select an email to read it")
        self._empty.setObjectName("Faint")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._empty, 1)
        self.clear()

    # -------------------------------------------------------------- content
    def clear(self) -> None:
        self._email = None
        for widget in (self._from, self._subject, self._meta, self._attachments, self._web):
            widget.hide()
        self._empty.show()

    def current(self) -> Optional[Email]:
        return self._email

    def show_email(self, email: Email) -> None:
        self._email = email
        self._empty.hide()
        for widget in (self._from, self._subject, self._web):
            widget.show()
        sender = html.escape(email.sender or "")
        if email.sender_name:
            sender = f"{html.escape(email.sender_name)} &lt;{sender}&gt;"
        self._from.setText(f"<b>From:</b> {sender}")
        self._subject.setText(f"<b>Subject:</b> {html.escape(email.subject or '(no subject)')}")
        meta = []
        if email.to:
            meta.append("To: " + ", ".join(email.to))
        if email.cc:
            meta.append("Cc: " + ", ".join(email.cc))
        when = _format_date(email)
        if when:
            meta.append(when)
        self._meta.setText("   ·   ".join(meta))
        self._meta.setVisible(bool(meta))
        self._fill_attachments(email)
        self._render_body(email)

    def _fill_attachments(self, email: Email) -> None:
        while self._attachment_flow.count():
            item = self._attachment_flow.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        files = [a for a in email.attachments if not a.is_inline]
        for att in files:
            chip = AttachmentChip(att.filename, att.size, self._palette) if self._palette else None
            if chip is None:
                continue
            chip.clicked.connect(lambda _=False, a=att, c=chip: self._attachment_menu(a, c))
            self._attachment_flow.addWidget(chip)
        self._attachments.setVisible(bool(files))

    def _attachment_menu(self, att: Attachment, anchor: QWidget) -> None:
        menu = QMenu(self)
        menu.addAction("Open", lambda: self.attachment_open.emit(att))
        menu.addAction("Save as …", lambda: self.attachment_save.emit(att))
        if att.filename.lower().endswith(".ics") or att.content_type == "text/calendar":
            menu.addAction("Add to calendar", lambda: self.attachment_to_calendar.emit(att))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _render_body(self, email: Email) -> None:
        p = self._palette
        text_color = p.text if p else "#eaf2fb"
        if email.body_html:
            body = self._inline_images(email.body_html, email.attachments)
            document = (
                "<html><head><meta charset='utf-8'><base target='_self'><style>"
                "html,body{margin:0;background:transparent;}"
                f".mail{{background:{p.viewer_html_bg if p else '#fff'};color:#1f1f1f;border-radius:8px;"
                "padding:14px;font-family:'Segoe UI',sans-serif;font-size:14px;overflow-wrap:anywhere;}"
                ".mail img{max-width:100%;height:auto;}"
                f"</style></head><body><div class='mail'>{body}</div></body></html>"
            )
        else:
            escaped = html.escape(email.body_text or "")
            escaped = re.sub(r"(https?://[^\s<]+)", r"<a href='\1' style='color:#6cb6ff'>\1</a>", escaped)
            document = (
                "<html><head><meta charset='utf-8'><style>"
                f"html,body{{margin:0;background:transparent;color:{text_color};"
                "font-family:'Segoe UI',sans-serif;font-size:16px;line-height:1.45;}"
                "pre{white-space:pre-wrap;font-family:inherit;margin:0;overflow-wrap:anywhere;}"
                f"</style></head><body><pre>{escaped}</pre></body></html>"
            )
        base = QUrl.fromLocalFile(str(self._tmp_dir) + "/")
        if len(document) > MAX_INLINE_HTML:
            target = self._tmp_dir / "message.html"
            target.write_text(document, encoding="utf-8")
            self._web.load(QUrl.fromLocalFile(str(target)))
        else:
            self._web.setHtml(document, base)

    @staticmethod
    def _inline_images(markup: str, attachments: list[Attachment]) -> str:
        for att in attachments:
            if att.content_id and att.path:
                url = QUrl.fromLocalFile(att.path).toString()
                markup = re.sub(rf"cid:{re.escape(att.content_id)}", url, markup, flags=re.IGNORECASE)
        return markup

    def apply_theme(self, p: Palette) -> None:
        self._palette = p
        if self._email is not None:
            self.show_email(self._email)
