"""Composer UI (mockup 4, FR-05, FR-07, FR-08, FR-09, US-3.1 - US-3.3)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeySequence, QShortcut, QTextCharFormat, QTextListFormat
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from malemail.models.entities import Attachment, Email, OutgoingEmail
from malemail.views import icons
from malemail.views.theme import Palette
from malemail.views.widgets import EMAIL_RE, AttachmentChip, FlowLayout, RecipientField

FONT_SIZES = [8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36]
DEFAULT_FONT_SIZE = 11


def signature_html(signature: str) -> str:
    return "<br>".join(html.escape(line) for line in signature.splitlines())


def _quote_header(email: Email) -> str:
    when = email.date.astimezone().strftime("%d %b %Y at %H:%M") if email.date else ""
    who = f"{email.sender_name} &lt;{html.escape(email.sender)}&gt;" if email.sender_name else html.escape(email.sender)
    return f"On {when}, {who} wrote:" if when else f"{who} wrote:"


def _original_html(email: Email) -> str:
    if email.body_html:
        return email.body_html
    return "<div style='white-space:pre-wrap'>" + html.escape(email.body_text or "") + "</div>"


class ComposerView(QWidget):
    send_requested = Signal(object)  # OutgoingEmail
    discard_requested = Signal(object)  # draft Email or None
    pop_out_requested = Signal()

    def __init__(self, popped_out: bool = False, parent=None):
        super().__init__(parent)
        self._palette: Optional[Palette] = None
        self._validator: Optional[Callable[[list[int]], object]] = None
        self._attachment_paths: list[str] = []
        self._forwarded: list[Attachment] = []
        self._quote_html = ""
        self._quote_text = ""
        self._in_reply_to = ""
        self._references = ""
        self._draft: Optional[Email] = None
        self._signature_html = ""
        self._initial_html = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        self._title = QLabel("New Message")
        self._title.setObjectName("PageTitle")
        header.addWidget(self._title)
        header.addStretch()
        self._popout = QPushButton()
        self._popout.setObjectName("IconButton")
        self._popout.setToolTip("Open in a new window")
        self._popout.setIconSize(QSize(18, 18))
        self._popout.clicked.connect(self.pop_out_requested.emit)
        self._popout.setVisible(not popped_out)
        header.addWidget(self._popout)
        self._discard = QPushButton()
        self._discard.setObjectName("IconButton")
        self._discard.setToolTip("Discard")
        self._discard.setIconSize(QSize(18, 18))
        self._discard.clicked.connect(lambda: self.discard_requested.emit(self._draft))
        header.addWidget(self._discard)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("ComposerCard")
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 6, 16, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)

        def label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setStyleSheet("font-weight: 600;")
            lbl.setFixedWidth(64)
            return lbl

        def separator(row: int) -> None:
            line = QFrame()
            line.setObjectName("Separator")
            line.setStyleSheet("background: rgba(127,160,200,0.25);")
            grid.addWidget(line, row, 0, 1, 3)

        self.to_field = RecipientField()
        self.cc_field = RecipientField()
        self.bcc_field = RecipientField()
        grid.addWidget(label("To:"), 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(self.to_field, 0, 1)
        self._bcc_toggle = QPushButton("Bcc")
        self._bcc_toggle.setObjectName("LinkButton")
        self._bcc_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bcc_toggle.clicked.connect(self._toggle_bcc)
        grid.addWidget(self._bcc_toggle, 0, 2, Qt.AlignmentFlag.AlignTop)
        separator(1)
        grid.addWidget(label("Cc:"), 2, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.cc_field, 2, 1, 1, 2)
        separator(3)
        self._bcc_label = label("Bcc:")
        grid.addWidget(self._bcc_label, 4, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.bcc_field, 4, 1, 1, 2)
        self._bcc_sep = QFrame()
        self._bcc_sep.setObjectName("Separator")
        self._bcc_sep.setStyleSheet("background: rgba(127,160,200,0.25);")
        grid.addWidget(self._bcc_sep, 5, 0, 1, 3)
        for widget in (self._bcc_label, self.bcc_field, self._bcc_sep):
            widget.hide()

        grid.addWidget(label("Subject:"), 6, 0)
        self.subject = QLineEdit()
        self.subject.setObjectName("BareField")
        grid.addWidget(self.subject, 6, 1, 1, 2)
        separator(7)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(2)
        self._format_buttons: dict[str, QPushButton] = {}
        for key, text, tip in (("bold", "B", "Bold"), ("italic", "I", "Italic"), ("underline", "U", "Underline")):
            button = QPushButton(text)
            button.setObjectName("FormatButton")
            button.setCheckable(True)
            button.setToolTip(tip)
            font = QFont()
            font.setBold(key == "bold")
            font.setItalic(key == "italic")
            font.setUnderline(key == "underline")
            font.setPointSize(11)
            button.setFont(font)
            button.clicked.connect(lambda checked, k=key: self._apply_format(k, checked))
            toolbar.addWidget(button)
            self._format_buttons[key] = button
        divider = QFrame()
        divider.setFixedSize(1, 18)
        divider.setStyleSheet("background: rgba(127,160,200,0.35);")
        toolbar.addSpacing(6)
        toolbar.addWidget(divider)
        toolbar.addSpacing(6)
        self._icon_buttons: dict[str, QPushButton] = {}
        for key, tip, handler in (
            ("list", "Bulleted list", self._insert_list),
            ("link", "Insert link", self._insert_link),
            ("paperclip", "Attach files", self._attach_files),
        ):
            button = QPushButton()
            button.setObjectName("FormatButton")
            button.setToolTip(tip)
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(handler)
            toolbar.addWidget(button)
            self._icon_buttons[key] = button
        toolbar.addSpacing(8)
        self._font_size = QComboBox()
        self._font_size.setToolTip("Font size")
        for size in FONT_SIZES:
            self._font_size.addItem(f"{size} pt", size)
        self._font_size.setCurrentIndex(FONT_SIZES.index(DEFAULT_FONT_SIZE))
        self._font_size.activated.connect(self._apply_font_size)
        toolbar.addWidget(self._font_size)
        toolbar.addStretch()
        grid.addLayout(toolbar, 8, 0, 1, 3)
        separator(9)

        self.editor = QTextEdit()
        self.editor.setObjectName("BareEditor")
        self.editor.setAcceptRichText(True)
        self.editor.setMinimumHeight(160)
        self.editor.cursorPositionChanged.connect(self._sync_format_buttons)
        grid.addWidget(self.editor, 10, 0, 1, 3)

        self._quote_label = QLabel()
        self._quote_label.setObjectName("Muted")
        self._quote_label.hide()
        grid.addWidget(self._quote_label, 11, 0, 1, 3)

        self._attachment_box = QWidget()
        self._attachment_flow = FlowLayout(self._attachment_box)
        grid.addWidget(self._attachment_box, 12, 0, 1, 3)
        self._warning = QLabel()
        self._warning.setObjectName("WarningLabel")
        self._warning.setWordWrap(True)
        self._warning.hide()
        grid.addWidget(self._warning, 13, 0, 1, 3)
        grid.setRowStretch(10, 1)
        layout.addWidget(card, 1)

        bottom = QHBoxLayout()
        self._send = QPushButton("  Send")
        self._send.setObjectName("PrimaryButton")
        self._send.setIconSize(QSize(16, 16))
        self._send.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send.clicked.connect(self._on_send)
        bottom.addWidget(self._send)
        bottom.addStretch()
        layout.addLayout(bottom)

        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._on_send)
        QShortcut(QKeySequence.StandardKey.Bold, self.editor, activated=lambda: self._toggle("bold"))
        QShortcut(QKeySequence.StandardKey.Italic, self.editor, activated=lambda: self._toggle("italic"))
        QShortcut(QKeySequence.StandardKey.Underline, self.editor, activated=lambda: self._toggle("underline"))

    # ------------------------------------------------------------ set-up
    def set_validator(self, validator: Callable[[list[int]], object]) -> None:
        self._validator = validator

    def reset(self) -> None:
        for field in (self.to_field, self.cc_field, self.bcc_field):
            field.set_addresses([])
        self.subject.clear()
        self.editor.clear()
        self._attachment_paths = []
        self._forwarded = []
        self._quote_html = self._quote_text = ""
        self._in_reply_to = self._references = ""
        self._draft = None
        self._quote_label.hide()
        self._refresh_attachments()
        self._title.setText("New Message")
        self._discard.setToolTip("Discard")

    def _set_body(self, top_html: str) -> None:
        self.editor.setHtml(top_html)
        self._initial_html = self.editor.toHtml()
        cursor = self.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)

    def new_message(self, signature: str) -> None:
        self.reset()
        self._signature_html = signature_html(signature)
        self._set_body(f"<br><br>{self._signature_html}" if signature else "")
        self.to_field.setFocus()

    def reply(self, email: Email, me: str, signature: str, reply_all: bool = False) -> None:
        self.reset()
        target = email.reply_to or email.sender
        to = [target] if target else []
        cc: list[str] = []
        if reply_all:
            others = [a for a in email.to if a.lower() not in (me.lower(), target.lower())]
            to += others
            cc = [a for a in email.cc if a.lower() != me.lower()]
        self.to_field.set_addresses(to)
        self.cc_field.set_addresses(cc)
        subject = email.subject or ""
        self.subject.setText(subject if subject.lower().startswith("re:") else f"Re: {subject}")
        self._in_reply_to = email.message_id
        self._references = f"{email.references} {email.message_id}".strip()
        self._quote_html = (
            f"<br><div>{_quote_header(email)}</div>"
            "<blockquote style='margin:0 0 0 .8ex;border-left:2px solid #9ab;padding-left:1ex'>"
            f"{_original_html(email)}</blockquote>"
        )
        self._quote_text = "\n\n" + "\n".join("> " + line for line in (email.body_text or "").splitlines())
        self._quote_label.setText(f"↳ The original message from {email.sender} is included below your reply.")
        self._quote_label.show()
        self._signature_html = signature_html(signature)
        self._set_body(f"<br><br>{self._signature_html}" if signature else "")
        self.editor.setFocus()

    def forward(self, email: Email, signature: str) -> None:
        self.reset()
        subject = email.subject or ""
        self.subject.setText(subject if subject.lower().startswith("fwd:") else f"Fwd: {subject}")
        when = email.date.astimezone().strftime("%d %b %Y at %H:%M") if email.date else ""
        header = (
            "<br><div>---------- Forwarded message ----------<br>"
            f"From: {html.escape(email.sender_name or '')} &lt;{html.escape(email.sender)}&gt;<br>"
            f"Date: {when}<br>Subject: {html.escape(email.subject or '')}<br>"
            f"To: {html.escape(', '.join(email.to))}</div><br>"
        )
        self._quote_html = header + _original_html(email)  # content forwarded unaltered (FR-07)
        self._quote_text = "\n\n---------- Forwarded message ----------\n" + (email.body_text or "")
        self._forwarded = [a for a in email.attachments if not a.is_inline and a.path]
        self._quote_label.setText(f"↳ The forwarded message from {email.sender} is included below.")
        self._quote_label.show()
        self._signature_html = signature_html(signature)
        self._set_body(f"<br><br>{self._signature_html}" if signature else "")
        self._refresh_attachments()
        self.to_field.setFocus()

    def open_draft(self, email: Email) -> None:
        self.reset()
        self._draft = email
        self.to_field.set_addresses(email.to)
        self.cc_field.set_addresses(email.cc)
        self.subject.setText(email.subject)
        self._set_body(email.body_html or html.escape(email.body_text).replace("\n", "<br>"))
        self._forwarded = [a for a in email.attachments if not a.is_inline and a.path]
        self._in_reply_to = email.in_reply_to
        self._references = email.references
        self._refresh_attachments()
        self._title.setText("Edit Draft")
        self._discard.setToolTip("Delete draft")

    # ------------------------------------------------------------- state
    def has_content(self) -> bool:
        if self.to_field.addresses() or self.cc_field.addresses() or self.bcc_field.addresses():
            return True
        if self.subject.text().strip() or self._attachment_paths:
            return True
        return self.editor.toHtml() != self._initial_html and bool(self.editor.toPlainText().strip())

    def get_state(self) -> dict:
        return {
            "to": self.to_field.addresses(),
            "cc": self.cc_field.addresses(),
            "bcc": self.bcc_field.addresses(),
            "subject": self.subject.text(),
            "html": self.editor.toHtml(),
            "attachments": list(self._attachment_paths),
            "forwarded": list(self._forwarded),
            "quote_html": self._quote_html,
            "quote_text": self._quote_text,
            "quote_label": self._quote_label.text() if self._quote_label.isVisible() else "",
            "in_reply_to": self._in_reply_to,
            "references": self._references,
            "draft": self._draft,
            "title": self._title.text(),
        }

    def load_state(self, state: dict) -> None:
        self.reset()
        self.to_field.set_addresses(state["to"])
        self.cc_field.set_addresses(state["cc"])
        self.bcc_field.set_addresses(state["bcc"])
        if state["bcc"]:
            self._toggle_bcc()
        self.subject.setText(state["subject"])
        self.editor.setHtml(state["html"])
        self._attachment_paths = state["attachments"]
        self._forwarded = state["forwarded"]
        self._quote_html = state["quote_html"]
        self._quote_text = state["quote_text"]
        if state["quote_label"]:
            self._quote_label.setText(state["quote_label"])
            self._quote_label.show()
        self._in_reply_to = state["in_reply_to"]
        self._references = state["references"]
        self._draft = state["draft"]
        self._title.setText(state["title"])
        self._refresh_attachments()

    def to_outgoing(self) -> OutgoingEmail:
        body_html = self.editor.toHtml()
        if self._quote_html:
            body_html = body_html.replace("</body>", self._quote_html + "</body>")
        return OutgoingEmail(
            to=self.to_field.addresses(),
            cc=self.cc_field.addresses(),
            bcc=self.bcc_field.addresses(),
            subject=self.subject.text().strip(),
            body_html=body_html,
            body_text=self.editor.toPlainText() + self._quote_text,
            attachment_paths=list(self._attachment_paths),
            extra_attachments=list(self._forwarded),
            in_reply_to=self._in_reply_to,
            references=self._references,
            draft_id=self._draft.id if self._draft and self._draft.uid is None else None,
        )

    @property
    def draft(self) -> Optional[Email]:
        return self._draft

    # --------------------------------------------------------- formatting
    def _merge(self, fmt: QTextCharFormat) -> None:
        cursor = self.editor.textCursor()
        cursor.mergeCharFormat(fmt)
        self.editor.mergeCurrentCharFormat(fmt)
        self.editor.setFocus()

    def _toggle(self, key: str) -> None:
        button = self._format_buttons[key]
        button.setChecked(not button.isChecked())
        self._apply_format(key, button.isChecked())

    def _apply_format(self, key: str, enabled: bool) -> None:
        fmt = QTextCharFormat()
        if key == "bold":
            fmt.setFontWeight(QFont.Weight.Bold if enabled else QFont.Weight.Normal)
        elif key == "italic":
            fmt.setFontItalic(enabled)
        else:
            fmt.setFontUnderline(enabled)
        self._merge(fmt)

    def _apply_font_size(self, _index: int) -> None:
        fmt = QTextCharFormat()
        fmt.setFontPointSize(float(self._font_size.currentData()))
        self._merge(fmt)

    def _sync_format_buttons(self) -> None:
        fmt = self.editor.currentCharFormat()
        self._format_buttons["bold"].setChecked(fmt.fontWeight() >= QFont.Weight.Bold)
        self._format_buttons["italic"].setChecked(fmt.fontItalic())
        self._format_buttons["underline"].setChecked(fmt.fontUnderline())
        size = int(round(fmt.fontPointSize())) or DEFAULT_FONT_SIZE
        if size in FONT_SIZES:
            self._font_size.setCurrentIndex(FONT_SIZES.index(size))

    def _insert_list(self) -> None:
        cursor = self.editor.textCursor()
        current = cursor.currentList()
        if current is not None:
            block_fmt = cursor.blockFormat()
            current.remove(cursor.block())
            block_fmt.setIndent(0)
            cursor.setBlockFormat(block_fmt)
        else:
            cursor.createList(QTextListFormat.Style.ListDisc)
        self.editor.setFocus()

    def _insert_link(self) -> None:
        url, ok = QInputDialog.getText(self, "Insert link", "Link address (https://…):")
        url = url.strip()
        if not ok or not url:
            return
        if "://" not in url and not url.startswith("mailto:"):
            url = "https://" + url
        cursor = self.editor.textCursor()
        text = cursor.selectedText() or url
        cursor.insertHtml(f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>&nbsp;')
        self.editor.setFocus()

    # -------------------------------------------------------- attachments
    def _attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach files")
        if paths:
            self._attachment_paths.extend(p for p in paths if p not in self._attachment_paths)
            self._refresh_attachments()

    def _remove_attachment(self, path: Optional[str], forwarded: Optional[Attachment]) -> None:
        if path in self._attachment_paths:
            self._attachment_paths.remove(path)
        if forwarded in self._forwarded:
            self._forwarded.remove(forwarded)
        self._refresh_attachments()

    def _chip_menu(self, chip: QWidget, path: Optional[str], forwarded: Optional[Attachment]) -> None:
        menu = QMenu(self)
        menu.addAction("Remove attachment", lambda: self._remove_attachment(path, forwarded))
        menu.exec(chip.mapToGlobal(chip.rect().bottomLeft()))

    def _refresh_attachments(self) -> None:
        while self._attachment_flow.count():
            item = self._attachment_flow.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        sizes: list[int] = []
        entries: list[tuple[str, int, Optional[str], Optional[Attachment]]] = []
        for path in self._attachment_paths:
            try:
                size = Path(path).stat().st_size
            except OSError:
                size = 0
            entries.append((Path(path).name, size, path, None))
        for att in self._forwarded:
            entries.append((att.filename, att.size, None, att))
        for name, size, path, att in entries:
            sizes.append(size)
            if self._palette is None:
                continue
            chip = AttachmentChip(name, size, self._palette)
            chip.setToolTip(f"{name} – click to remove")
            chip.clicked.connect(lambda _=False, c=chip, p=path, a=att: self._chip_menu(c, p, a))
            self._attachment_flow.addWidget(chip)
        self._attachment_box.setVisible(bool(entries))
        self._validate(sizes)

    def _validate(self, sizes: list[int]) -> None:
        """E02.1: show a warning and block sending while attachments exceed 25 MB."""
        if self._validator is None:
            return
        result = self._validator(sizes)
        ok = getattr(result, "ok", True)
        self._warning.setText("" if ok else getattr(result, "message", ""))
        self._warning.setVisible(not ok)
        self._send.setEnabled(ok)

    def _toggle_bcc(self) -> None:
        show = not self.bcc_field.isVisible()
        for widget in (self._bcc_label, self.bcc_field, self._bcc_sep):
            widget.setVisible(show)

    def _on_send(self) -> None:
        if not self._send.isEnabled():
            return
        pending = [f.invalid_text() for f in (self.to_field, self.cc_field, self.bcc_field) if f.invalid_text()]
        outgoing = self.to_outgoing()
        if pending:
            self._warning.setText(f"'{pending[0]}' is not a valid email address.")
            self._warning.show()
            return
        if not (outgoing.to or outgoing.cc or outgoing.bcc):
            self._warning.setText("Add at least one recipient.")
            self._warning.show()
            return
        self._warning.hide()
        self.send_requested.emit(outgoing)

    def apply_theme(self, p: Palette) -> None:
        self._palette = p
        self._popout.setIcon(icons.icon("external", p.text, 18))
        self._discard.setIcon(icons.icon("trash", p.text, 18))
        for key, button in self._icon_buttons.items():
            button.setIcon(icons.icon(key, p.text, 18))
        self._send.setIcon(icons.icon("send", p.accent_text, 16))
        self._bcc_toggle.setStyleSheet(f"color: {p.accent_hover};")
        self._refresh_attachments()


class ComposerWindow(QWidget):
    """Popped-out composer (mockup's 'open in new window' button)."""

    closing = Signal(object)  # ComposerWindow, emitted before the window closes

    def __init__(self, composer: ComposerView):
        super().__init__(None, Qt.WindowType.Window)
        self.setObjectName("ComposerWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("New Message – MaleMail")
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.composer = composer
        self.skip_draft = False  # set when the message was sent or discarded
        layout.addWidget(composer)

    def closeEvent(self, event) -> None:
        self.closing.emit(self)
        super().closeEvent(event)
