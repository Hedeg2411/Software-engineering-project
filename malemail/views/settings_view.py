"""Settings page: theme, signature and spam filter (FR-10, FR-11, US-3.3)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from malemail.views import icons
from malemail.views.theme import THEMES, Palette
from malemail.views.widgets import icon_label, repolish


class SettingsView(QWidget):
    theme_changed = Signal(str)
    signature_changed = Signal(str)
    auto_rule_changed = Signal(bool)
    blacklist_add = Signal(str)
    blacklist_remove = Signal(str)
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(14)
        header = QHBoxLayout()
        self._back = QPushButton("  Back")
        self._back.setObjectName("LinkButton")
        self._back.clicked.connect(self.back_requested.emit)
        self._back.hide()
        header.addWidget(self._back)
        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        outer.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        column = QVBoxLayout(host)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(14)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)
        self._section_icons: list[tuple[QHBoxLayout, str]] = []

        # Theme
        theme_card, theme = self._section(column, "palette", "Appearance")
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme"))
        self.theme = QComboBox()
        for palette in THEMES.values():
            self.theme.addItem(palette.name, palette.key)
        self.theme.currentIndexChanged.connect(lambda _: self.theme_changed.emit(self.theme.currentData()))
        row.addWidget(self.theme)
        row.addStretch()
        theme.addLayout(row)

        # Signature
        self._signature_card, signature = self._section(column, "signature", "Signature")
        self._sig_note = QLabel("Added automatically to new messages, replies and forwards.")
        self._sig_note.setObjectName("Muted")
        self._sig_note.setWordWrap(True)
        signature.addWidget(self._sig_note)
        self.signature = QPlainTextEdit()
        self.signature.setPlaceholderText("Best regards,\nYour name")
        self.signature.setFixedHeight(110)
        self._saved_signature = ""
        self.signature.textChanged.connect(self._update_signature_status)
        signature.addWidget(self.signature)
        save_row = QHBoxLayout()
        save_row.addStretch()
        self._sig_saved = QLabel("")
        self._sig_saved.setObjectName("Muted")
        save_row.addWidget(self._sig_saved)
        save = QPushButton("Save signature")
        save.clicked.connect(self._save_signature)
        save_row.addWidget(save)
        signature.addLayout(save_row)

        # Spam
        self._spam_card, spam = self._section(column, "shield", "Spam filter")
        self.auto_rule = QCheckBox("Use automatic spam rule (capital letters, many '!', suspicious phrases and links)")
        self.auto_rule.toggled.connect(self.auto_rule_changed.emit)
        spam.addWidget(self.auto_rule)
        bl_note = QLabel("Emails containing a blacklisted word in the sender, subject or body are moved to Spam.")
        bl_note.setObjectName("Muted")
        bl_note.setWordWrap(True)
        spam.addWidget(bl_note)
        add_row = QHBoxLayout()
        self._keyword = QLineEdit()
        self._keyword.setPlaceholderText("Add a word or sender to the blacklist")
        self._keyword.returnPressed.connect(self._add_keyword)
        add_row.addWidget(self._keyword, 1)
        add = QPushButton("Add")
        add.clicked.connect(self._add_keyword)
        add_row.addWidget(add)
        spam.addLayout(add_row)
        self.blacklist = QListWidget()
        self.blacklist.setFixedHeight(140)
        spam.addWidget(self.blacklist)
        remove_row = QHBoxLayout()
        remove_row.addStretch()
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self._remove_keyword)
        remove_row.addWidget(remove)
        spam.addLayout(remove_row)
        column.addStretch()

    def _section(self, column: QVBoxLayout, icon_name: str, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("SettingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(8)
        head = QHBoxLayout()
        label = QLabel(title)
        label.setObjectName("SectionTitle")
        head.addWidget(label)
        head.addStretch()
        layout.addLayout(head)
        self._section_icons.append((head, icon_name))
        column.addWidget(card)
        return card, layout

    # -------------------------------------------------------------- state
    def set_logged_in(self, logged_in: bool) -> None:
        """Before login only appearance can be changed (login page gear icon)."""
        self._signature_card.setVisible(logged_in)
        self._spam_card.setVisible(logged_in)
        self._back.setVisible(not logged_in)

    def load(self, theme: str, signature: str, auto_rule: bool, blacklist: list[str], account_email: str = "") -> None:
        index = self.theme.findData(theme)
        self.theme.blockSignals(True)
        self.theme.setCurrentIndex(max(index, 0))
        self.theme.blockSignals(False)
        self._saved_signature = signature
        self.signature.setPlainText(signature)
        self._update_signature_status()
        self._sig_note.setText(
            f"Signature for {account_email}. Each account has its own signature, added automatically to "
            "new messages, replies and forwards."
            if account_email
            else "Added automatically to new messages, replies and forwards."
        )
        self.auto_rule.blockSignals(True)
        self.auto_rule.setChecked(auto_rule)
        self.auto_rule.blockSignals(False)
        self.set_blacklist(blacklist)

    def set_blacklist(self, keywords: list[str]) -> None:
        self.blacklist.clear()
        self.blacklist.addItems(keywords)

    def _save_signature(self) -> None:
        self._saved_signature = self.signature.toPlainText().rstrip()
        self.signature_changed.emit(self._saved_signature)
        self._sig_saved.setText("Saved ✓")
        self._sig_saved.setObjectName("SavedLabel")
        repolish(self._sig_saved)

    def _update_signature_status(self) -> None:
        """Show 'Not saved' as soon as the text differs from the saved signature."""
        changed = self.signature.toPlainText().rstrip() != self._saved_signature
        self._sig_saved.setText("Not saved" if changed else "")
        self._sig_saved.setObjectName("WarningLabel" if changed else "Muted")
        repolish(self._sig_saved)

    def _add_keyword(self) -> None:
        keyword = self._keyword.text().strip()
        if keyword:
            self.blacklist_add.emit(keyword)
            self._keyword.clear()

    def _remove_keyword(self) -> None:
        item = self.blacklist.currentItem()
        if item:
            self.blacklist_remove.emit(item.text())

    def apply_theme(self, p: Palette) -> None:
        self._back.setIcon(icons.icon("arrow_left", p.accent_hover, 16))
        for head, name in self._section_icons:
            old = head.itemAt(0).widget()
            if isinstance(old, QLabel) and old.objectName() == "SectionIcon":
                head.removeWidget(old)
                old.deleteLater()
            icon = icon_label(name, p.text, 20)
            icon.setObjectName("SectionIcon")
            head.insertWidget(0, icon)
