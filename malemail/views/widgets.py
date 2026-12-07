"""Shared widgets: theme manager, spinner, toast, flow layout, chips, toolbar actions."""

from __future__ import annotations

import re
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QToolButton,
    QWidget,
    QWidgetItem,
)

from malemail.views import icons
from malemail.views.theme import DARK, THEMES, Palette, qcolor

EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


class ThemeManager(QObject):
    changed = Signal(object)  # Palette

    def __init__(self, key: str = DARK.key):
        super().__init__()
        self.palette: Palette = THEMES.get(key, DARK)

    def set_theme(self, key: str) -> None:
        palette = THEMES.get(key, DARK)
        if palette is not self.palette:
            self.palette = palette
            self.changed.emit(palette)


class Spinner(QWidget):
    """Loading spinner (Requirements doc: interaction design)."""

    def __init__(self, size: int = 18, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._angle = 0
        self._color = QColor("#ffffff")
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def set_color(self, color: str) -> None:
        self._color = qcolor(color)
        self.update()

    def start(self) -> None:
        self.show()
        self._timer.start(16)

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._angle = (self._angle + 8) % 360
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self._color, 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        rect = self.rect().adjusted(3, 3, -3, -3)
        painter.drawArc(rect, -self._angle * 16, 270 * 16)


class Toast(QFrame):
    """Non-modal status message / error notice (NFR-08)."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        self._label = QLabel()
        self._label.setWordWrap(True)
        layout.addWidget(self._label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()
        parent.installEventFilter(self)

    def show_message(self, text: str, kind: str = "info", msec: int = 4500) -> None:
        self.setProperty("kind", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        self._label.setText(text)
        self.setMaximumWidth(520)
        self.setMinimumWidth(min(520, 60 + self._label.fontMetrics().horizontalAdvance(text)))
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(msec if kind == "info" else max(msec, 7000))

    def _place(self) -> None:
        parent = self.parentWidget()
        self.adjustSize()
        x = (parent.width() - self.width()) // 2
        self.move(max(10, x), parent.height() - self.height() - 24)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False

    def mousePressEvent(self, _event) -> None:
        self.hide()


class FlowLayout(QLayout):
    """Wrapping layout for recipient and attachment chips."""

    def __init__(self, parent: Optional[QWidget] = None, spacing: int = 6):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def insertWidget(self, index: int, widget: QWidget) -> None:
        self.addChildWidget(widget)
        self._items.insert(index, QWidgetItem(widget))
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QLayoutItem]:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> Optional[QLayoutItem]:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _layout(self, rect: QRect, apply: bool) -> int:
        x, y, line_height = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._spacing
            if next_x - self._spacing > rect.right() and line_height > 0:
                x = rect.x()
                y += line_height + self._spacing
                next_x = x + hint.width() + self._spacing
                line_height = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y()


class RecipientChip(QFrame):
    removed = Signal(str)

    def __init__(self, address: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.address = address
        self.setObjectName("Chip")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 2, 4, 2)
        layout.setSpacing(4)
        layout.addWidget(QLabel(address))
        close = QPushButton("✕")
        close.setObjectName("ChipClose")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip(f"Remove {address}")
        close.clicked.connect(lambda: self.removed.emit(self.address))
        layout.addWidget(close)


class RecipientField(QWidget):
    """Email addresses as removable chips followed by an 'Add recipient' input (mockup)."""

    changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._flow = FlowLayout(self)
        self._input = QLineEdit()
        self._input.setObjectName("BareField")
        self._input.setPlaceholderText("Add recipient")
        self._input.setMinimumWidth(160)
        self._input.installEventFilter(self)
        self._input.editingFinished.connect(self._commit)
        self._input.textEdited.connect(self._maybe_split)
        self._flow.addWidget(self._input)
        self._chips: list[RecipientChip] = []

    def addresses(self) -> list[str]:
        self._commit()
        return [chip.address for chip in self._chips]

    def invalid_text(self) -> str:
        return self._input.text().strip()

    def set_addresses(self, addresses: list[str]) -> None:
        for chip in list(self._chips):
            self._remove(chip.address)
        for address in addresses:
            self._add(address)

    def _maybe_split(self, text: str) -> None:
        if any(sep in text for sep in ",; "):
            self._commit()

    def _commit(self) -> None:
        text = self._input.text()
        parts = [p.strip() for p in re.split(r"[,;\s]+", text) if p.strip()]
        leftovers = []
        for part in parts:
            if EMAIL_RE.match(part):
                self._add(part)
            else:
                leftovers.append(part)
        self._input.setText(" ".join(leftovers))

    def _add(self, address: str) -> None:
        if any(chip.address.lower() == address.lower() for chip in self._chips):
            return
        chip = RecipientChip(address)
        chip.removed.connect(self._remove)
        self._chips.append(chip)
        self._flow.insertWidget(len(self._chips) - 1, chip)
        self.updateGeometry()
        self.changed.emit()

    def _remove(self, address: str) -> None:
        for chip in list(self._chips):
            if chip.address == address:
                self._chips.remove(chip)
                for i in range(self._flow.count()):
                    item = self._flow.itemAt(i)
                    if item and item.widget() is chip:
                        self._flow.takeAt(i)
                        break
                chip.deleteLater()
        self.updateGeometry()
        self.changed.emit()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self._commit()
            elif key == Qt.Key.Key_Backspace and not self._input.text() and self._chips:
                self._remove(self._chips[-1].address)
                return True
        return False

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._flow.heightForWidth(width)

    def sizeHint(self) -> QSize:
        return QSize(300, max(32, self._flow.heightForWidth(max(self.width(), 300))))


class AttachmentChip(QPushButton):
    remove_requested = Signal()

    def __init__(self, filename: str, size: int, palette: Palette, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("AttachmentChip")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(icons.icon("file", palette.muted, 18))
        self.setIconSize(QSize(18, 18))
        self.setText(f"  {filename}    {human_size(size)}")
        self.setToolTip(filename)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)


class ToolbarAction(QToolButton):
    """Icon above label, like the Reply / Forward / Delete actions in the mockup."""

    def __init__(self, icon_name: str, text: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.setObjectName("ToolbarAction")
        self.setText(text)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(24, 24))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(62)
        self._filled = False

    def set_filled(self, filled: bool) -> None:
        self._filled = filled

    def apply_theme(self, palette: Palette) -> None:
        spinner = getattr(self, "spinner", None)
        if spinner is not None and spinner.running:
            return  # the spinner owns the icon while it runs
        color = palette.star if self._filled else palette.muted
        self.setIcon(icons.icon(self.icon_name, color, 24, filled=self._filled))


class IconSpinner(QObject):
    """Rotates a button's icon while something is running (e.g. 'Refresh' -> 'Refreshing …')."""

    def __init__(self, button, icon_name: str, size: int):
        super().__init__(button)
        self._button = button
        self._name = icon_name
        self._size = size
        self._angle = 0
        self._color = "#2f80d8"
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def start(self, color: str) -> None:
        self._color = color
        if not self._timer.isActive():
            self._angle = 0
            self._timer.start()
            self._tick()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        from PySide6.QtGui import QIcon, QPixmap, QTransform

        self._angle = (self._angle + 18) % 360
        base = icons.pixmap(self._name, self._color, self._size)
        canvas = QPixmap(base.size())
        canvas.setDevicePixelRatio(base.devicePixelRatio())
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        half = self._size / 2
        painter.setTransform(QTransform().translate(half, half).rotate(self._angle).translate(-half, -half))
        painter.drawPixmap(0, 0, base)
        painter.end()
        # Disabled buttons grey their icon out; register the same pixmap for that mode.
        icon = QIcon()
        icon.addPixmap(canvas, QIcon.Mode.Normal)
        icon.addPixmap(canvas, QIcon.Mode.Disabled)
        self._button.setIcon(icon)


def icon_label(name: str, color: str, size: int = 20) -> QLabel:
    label = QLabel()
    label.setPixmap(icons.pixmap(name, color, size))
    label.setFixedSize(size, size)
    return label


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()
