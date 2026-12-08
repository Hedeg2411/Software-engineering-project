"""Calendar page (mockup 3, FR-12, OPT-02): month grid, Add Event, Today's Schedule."""

from __future__ import annotations

import calendar as _calendar
from datetime import date, datetime, time, timedelta
from typing import Optional

from PySide6.QtCore import QDate, QSize, Qt, QTime, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableView,
    QTextEdit,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from malemail.controllers.calendar_controller import month_grid_range
from malemail.models.entities import Account, CalendarEvent
from malemail.views import icons
from malemail.views.theme import Palette, qcolor
from malemail.views.widgets import IconSpinner, RecipientField, repolish

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_PILLS = 3
SOURCE_LABEL = {"local": "", "ics": "Imported", "google": "Google Calendar", "microsoft": "Outlook Calendar"}
# Automatic colour per account (in login order); events without an account use OTHER_COLOR.
ACCOUNT_COLORS = ["#2f80d8", "#e8833a", "#3fb27f", "#a463d8", "#e0577f", "#c9a227", "#1fa2b0", "#8d6e63"]
OTHER_COLOR = "#7f8c9d"
OTHER_KEY = "other"
MAX_CHIPS = 4  # more calendars than this are chosen from a scrollable dropdown


def account_palette_color(index: int) -> str:
    """The first 8 colours are hand-picked; after that hues are spread with the golden angle,
    so every account keeps its own colour however many there are."""
    if index < len(ACCOUNT_COLORS):
        return ACCOUNT_COLORS[index]
    hue = (index * 137.508 + 17) % 360
    saturation = 0.55 if index % 2 else 0.70
    value = 0.80 if (index // 2) % 2 else 0.90
    return QColor.fromHsvF(hue / 360, saturation, value).name()


def color_dot(color: str, size: int = 12) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(qcolor(color))
    painter.drawEllipse(0, 0, size, size)
    painter.end()
    return QIcon(pixmap)


def _as_date(value: datetime | date) -> date:
    return value.date() if isinstance(value, datetime) else value


def _as_datetime(value: datetime | date) -> datetime:
    return value if isinstance(value, datetime) else datetime.combine(value, time(0))


def events_on(events: list[CalendarEvent], day: date) -> list[CalendarEvent]:
    """Events overlapping a calendar day (all-day end is exclusive)."""
    result = []
    for ev in events:
        start = _as_date(ev.start)
        end = _as_date(ev.end) if ev.end else start
        if ev.all_day:
            last = end - timedelta(days=1) if end > start else start
        else:
            midnight_end = isinstance(ev.end, datetime) and ev.end.time() == time(0)
            last = end - timedelta(days=1) if midnight_end and end > start else end
        if start <= day <= max(start, last):
            result.append(ev)
    return sorted(result, key=lambda e: (not e.all_day, _as_datetime(e.start)))


def time_label(ev: CalendarEvent) -> str:
    if ev.all_day:
        return "All day"
    text = ev.start.strftime("%H:%M")
    if ev.end:
        text += " – " + ev.end.strftime("%H:%M")
    return text


def style_date_picker(cal: QCalendarWidget, p: Palette) -> None:
    """Readable, themed date-picker popup: no red weekends, faint header, chevron icons."""
    cal.setGridVisible(False)
    cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
    cal.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
    cal.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
    cal.setMinimumSize(300, 250)
    header = QTextCharFormat()
    header.setForeground(qcolor(p.muted))
    header.setBackground(qcolor(p.bg_top))
    header.setFontWeight(QFont.Weight.DemiBold)
    cal.setHeaderTextFormat(header)
    day_format = QTextCharFormat()
    day_format.setForeground(qcolor(p.text))
    for weekday in Qt.DayOfWeek:
        if weekday.value:  # every real weekday the same colour (no red weekends)
            cal.setWeekdayTextFormat(weekday, day_format)
    view = cal.findChild(QTableView)
    if view is not None:  # selected day: filled accent, also when the popup is not focused
        pal = view.palette()
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
            pal.setColor(group, QPalette.ColorRole.Highlight, qcolor(p.accent))
            pal.setColor(group, QPalette.ColorRole.HighlightedText, qcolor(p.accent_text))
        view.setPalette(pal)
    today = QTextCharFormat()
    today.setForeground(qcolor(p.accent_hover))
    today.setFontWeight(QFont.Weight.Bold)
    today.setFontUnderline(True)
    cal.setDateTextFormat(QDate.currentDate(), today)
    for name, icon_name in (("qt_calendar_prevmonth", "chevron_left"), ("qt_calendar_nextmonth", "chevron_right")):
        button = cal.findChild(QToolButton, name)
        if button is not None:
            button.setIcon(icons.icon(icon_name, p.text, 18))
            button.setIconSize(QSize(18, 18))


class EventDialog(QDialog):
    """'+ Add Event': title, date/time, location, notes and optional invitees (FR-12)."""

    def __init__(
        self,
        day: date,
        can_invite: bool,
        palette: Optional[Palette] = None,
        parent=None,
        accounts: Optional[list[Account]] = None,
        default_account_id: Optional[int] = None,
        colors: Optional[dict[int, str]] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Add Event")
        self.setMinimumWidth(440)
        form = QFormLayout(self)
        form.setSpacing(10)
        self.title = QLineEdit()
        self.title.setPlaceholderText("Event title")
        form.addRow("Title", self.title)
        # Which account's calendar the event goes into (only asked when there is a choice).
        self.calendar = QComboBox()
        for account in accounts or []:
            self.calendar.addItem(color_dot((colors or {}).get(account.id, OTHER_COLOR)), account.email, account.id)
        if default_account_id is not None:
            self.calendar.setCurrentIndex(max(self.calendar.findData(default_account_id), 0))
        if self.calendar.count() > 1:
            form.addRow("Calendar", self.calendar)
        else:
            self.calendar.hide()
        self.date = QDateEdit(QDate(day.year, day.month, day.day))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("ddd d MMM yyyy")
        if palette is not None:
            style_date_picker(self.date.calendarWidget(), palette)
        form.addRow("Date", self.date)
        self.all_day = QCheckBox("All day")
        form.addRow("", self.all_day)
        times = QHBoxLayout()
        self.start = QTimeEdit(QTime(9, 0))
        self.end = QTimeEdit(QTime(10, 0))
        for edit in (self.start, self.end):
            edit.setDisplayFormat("HH:mm")
            edit.setButtonSymbols(QTimeEdit.ButtonSymbols.NoButtons)  # type or use arrow keys / scroll wheel
            edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
            edit.setMinimumWidth(90)
        times.addWidget(self.start)
        times.addWidget(QLabel("to"))
        times.addWidget(self.end)
        form.addRow("Time", times)
        self.all_day.toggled.connect(lambda on: (self.start.setEnabled(not on), self.end.setEnabled(not on)))
        self.location = QLineEdit()
        form.addRow("Location", self.location)
        self.description = QTextEdit()
        self.description.setFixedHeight(80)
        form.addRow("Notes", self.description)
        self.invitees = RecipientField()
        self.invitees.setEnabled(can_invite)
        if not can_invite:
            self.invitees.setToolTip("Log in to send invitations")
        form.addRow("Invite", self.invitees)
        self._error = QLabel()
        self._error.setObjectName("WarningLabel")
        self._error.hide()
        form.addRow(self._error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("PrimaryButton")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _accept(self) -> None:
        if not self.title.text().strip():
            self._show_error("Give the event a title.")
            return
        if not self.all_day.isChecked() and self.end.time() <= self.start.time():
            self._show_error("The end time must be after the start time.")
            return
        if self.invitees.invalid_text():
            self._show_error(f"'{self.invitees.invalid_text()}' is not a valid email address.")
            return
        self.accept()

    def _show_error(self, text: str) -> None:
        self._error.setText(text)
        self._error.show()

    def build_event(self) -> CalendarEvent:
        d = self.date.date().toPython()
        if self.all_day.isChecked():
            start = datetime.combine(d, time(0))
            end = start + timedelta(days=1)
        else:
            start = datetime.combine(d, self.start.time().toPython())
            end = datetime.combine(d, self.end.time().toPython())
        return CalendarEvent(
            title=self.title.text().strip(),
            start=start,
            end=end,
            all_day=self.all_day.isChecked(),
            location=self.location.text().strip(),
            description=self.description.toPlainText().strip(),
            account_id=self.calendar.currentData() if self.calendar.count() else None,
        )

    def invitee_list(self) -> list[str]:
        return self.invitees.addresses()


class DayCell(QFrame):
    clicked = Signal(object)  # date

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DayCell")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumSize(80, 74)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.day: Optional[date] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(2)
        row = QHBoxLayout()
        self.number = QLabel()
        self.number.setObjectName("DayNumber")
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.number)
        row.addStretch()
        layout.addLayout(row)
        self._pills: list[QLabel] = []
        for _ in range(MAX_PILLS):
            pill = QLabel()
            pill.setObjectName("EventPill")
            pill.hide()
            layout.addWidget(pill)
            self._pills.append(pill)
        self._more = QLabel()
        self._more.setObjectName("Faint")
        self._more.setStyleSheet("font-size: 11px;")
        self._more.hide()
        layout.addWidget(self._more)
        layout.addStretch()

    def set_day(
        self,
        day: date,
        outside: bool,
        today: bool,
        selected: bool,
        events: list[CalendarEvent],
        color_of=None,
    ) -> None:
        self.day = day
        self.number.setText(str(day.day))
        self.number.setProperty("today", today)
        self.number.setProperty("outside", outside)
        repolish(self.number)
        self.setProperty("selected", selected)
        repolish(self)
        for i, pill in enumerate(self._pills):
            if i < len(events):
                ev = events[i]
                prefix = "" if ev.all_day else ev.start.strftime("%H:%M ")
                pill.setText(self.fontMetrics().elidedText(prefix + ev.title, Qt.TextElideMode.ElideRight, 110))
                pill.setToolTip(f"{ev.title}\n{time_label(ev)}")
                # each account has its own colour
                pill.setStyleSheet(f"background: {color_of(ev)}; color: #ffffff;" if color_of else "")
                pill.show()
            else:
                pill.hide()
        extra = len(events) - MAX_PILLS
        self._more.setText(f"+{extra} more")
        self._more.setVisible(extra > 0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.day:
            self.clicked.emit(self.day)


class CalendarView(QWidget):
    month_changed = Signal(int, int)
    add_event_requested = Signal(object, list)  # CalendarEvent, invitees
    delete_event_requested = Signal(int)
    import_requested = Signal(str)
    sync_requested = Signal()
    hidden_changed = Signal(list)  # keys (account emails / "other") of calendars switched off

    def __init__(self, parent=None):
        super().__init__(parent)
        today = date.today()
        self._year, self._month = today.year, today.month
        self._selected = today
        self._events: list[CalendarEvent] = []
        self._palette: Optional[Palette] = None
        self._can_invite = False
        self._accounts: list[Account] = []
        self._active_id: Optional[int] = None
        self._colors: dict[int, str] = {}
        self._hidden: set[str] = set()
        self._chips: dict[str, QPushButton] = {}
        self._dropdown: Optional[QPushButton] = None
        self._calendar_list: Optional[QListWidget] = None
        self._dropdown_keys: list[str] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel("Calendar")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        self._sync = QPushButton("Refresh")
        self._sync.setToolTip("Get the latest events from Google / Outlook (F5)")
        self._sync.setIconSize(QSize(16, 16))
        self._sync.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync.clicked.connect(self.sync_requested.emit)
        self._sync_spinner = IconSpinner(self._sync, "refresh", 16)
        header.addWidget(self._sync)
        self._import = QPushButton("Import .ics")
        self._import.setIconSize(QSize(16, 16))
        self._import.clicked.connect(self._choose_ics)
        header.addWidget(self._import)
        self._add = QPushButton("+  Add Event")
        self._add.setObjectName("PrimaryButton")
        self._add.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add.clicked.connect(lambda: self._open_add_dialog(self._selected))
        header.addWidget(self._add)
        outer.addLayout(header)

        # Which accounts' calendars are shown; each account has its own colour.
        self._filter_host = QWidget()
        self._filter = QHBoxLayout(self._filter_host)
        self._filter.setContentsMargins(0, 0, 0, 0)
        self._filter.setSpacing(8)
        outer.addWidget(self._filter_host)
        self._filter_host.hide()

        body = QHBoxLayout()
        body.setSpacing(18)

        left = QVBoxLayout()
        nav = QHBoxLayout()
        self._month_label = QLabel()
        self._month_label.setObjectName("MonthLabel")
        nav.addWidget(self._month_label)
        nav.addStretch()
        self._today_btn = QPushButton("Today")
        self._today_btn.clicked.connect(self.go_today)
        nav.addWidget(self._today_btn)
        self._prev = QPushButton()
        self._next = QPushButton()
        for button, step, tip in ((self._prev, -1, "Previous month"), (self._next, 1, "Next month")):
            button.setObjectName("IconButton")
            button.setToolTip(tip)
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(lambda _=False, s=step: self.shift_month(s))
            nav.addWidget(button)
        left.addLayout(nav)

        grid_frame = QFrame()
        grid_frame.setObjectName("CalendarGrid")
        grid = QGridLayout(grid_frame)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        for col, name in enumerate(WEEKDAYS):
            label = QLabel(name)
            label.setObjectName("WeekdayLabel")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setFixedHeight(34)
            grid.addWidget(label, 0, col)
        self._cells: list[DayCell] = []
        for row in range(6):
            for col in range(7):
                cell = DayCell()
                cell.clicked.connect(self._select_day)
                grid.addWidget(cell, row + 1, col)
                self._cells.append(cell)
            grid.setRowStretch(row + 1, 1)
        left.addWidget(grid_frame, 1)
        body.addLayout(left, 3)

        panel = QFrame()
        panel.setObjectName("SchedulePanel")
        panel.setMinimumWidth(250)
        panel.setMaximumWidth(320)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(18, 16, 18, 16)
        self._schedule_title = QLabel("Today's Schedule")
        self._schedule_title.setObjectName("SectionTitle")
        panel_layout.addWidget(self._schedule_title)
        self._schedule_date = QLabel()
        self._schedule_date.setObjectName("Muted")
        panel_layout.addWidget(self._schedule_date)
        panel_layout.addSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._schedule_host = QWidget()
        self._schedule = QVBoxLayout(self._schedule_host)
        self._schedule.setContentsMargins(0, 0, 0, 0)
        self._schedule.setSpacing(8)
        scroll.setWidget(self._schedule_host)
        panel_layout.addWidget(scroll, 1)
        body.addWidget(panel, 1)
        outer.addLayout(body, 1)
        self._render()

    # ------------------------------------------------------------- public
    def set_can_invite(self, can: bool) -> None:
        self._can_invite = can
        self._sync.setEnabled(can and not self._sync_spinner.running)

    def set_refreshing(self, running: bool) -> None:
        self._sync.setText("Refreshing …" if running else "Refresh")
        self._sync.setEnabled(not running and self._can_invite)
        self._sync.setProperty("busy", running)
        repolish(self._sync)
        if running:
            self._sync_spinner.start(self._palette.accent if self._palette else "#2f80d8")
        else:
            self._sync_spinner.stop()
            if self._palette:
                self._sync.setIcon(icons.icon("refresh", self._palette.text, 16))

    # ------------------------------------------------------ accounts/colours
    def set_accounts(self, accounts: list[Account], active: Optional[Account] = None) -> None:
        self._accounts = list(accounts)
        self._active_id = active.id if active else None
        ordered = sorted(self._accounts, key=lambda a: a.id)
        self._colors = {a.id: account_palette_color(i) for i, a in enumerate(ordered)}
        self._build_filter()
        self._render()

    def set_hidden(self, keys: list[str]) -> None:
        self._hidden = set(keys)
        self._build_filter()
        self._render()

    def account_color(self, account_id: Optional[int]) -> str:
        return self._colors.get(account_id, OTHER_COLOR) if account_id is not None else OTHER_COLOR

    def _key(self, ev: CalendarEvent) -> str:
        account = next((a for a in self._accounts if a.id == ev.account_id), None)
        return account.email.lower() if account else OTHER_KEY

    def color_of(self, ev: CalendarEvent) -> str:
        return self.account_color(ev.account_id) if self._key(ev) != OTHER_KEY else OTHER_COLOR

    def visible_events(self) -> list[CalendarEvent]:
        return [ev for ev in self._events if self._key(ev) not in self._hidden]

    def _build_filter(self) -> None:
        while self._filter.count():
            item = self._filter.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._chips = {}
        entries = [(a.email.lower(), a.email, self.account_color(a.id)) for a in sorted(self._accounts, key=lambda a: a.id)]
        if any(self._key(ev) == OTHER_KEY for ev in self._events) or OTHER_KEY in self._hidden:
            entries.append((OTHER_KEY, "Imported / other", OTHER_COLOR))
        show = len(entries) > 1  # with a single calendar there is nothing to choose
        self._filter_host.setVisible(show)
        self._dropdown = None
        self._calendar_list = None
        if not show:
            return
        label = QLabel("Show:")
        label.setObjectName("Muted")
        self._filter.addWidget(label)
        if len(entries) > MAX_CHIPS:
            self._build_dropdown(entries)
            return
        everything = QPushButton("All calendars")
        everything.setObjectName("CalendarChip")
        everything.setCheckable(True)
        everything.setChecked(not self._hidden)
        everything.setCursor(Qt.CursorShape.PointingHandCursor)
        everything.clicked.connect(self._show_all)
        self._filter.addWidget(everything)
        for key, text, color in entries:
            chip = QPushButton(text)
            chip.setObjectName("CalendarChip")
            chip.setCheckable(True)
            chip.setChecked(key not in self._hidden)
            chip.setIcon(color_dot(color))
            chip.setToolTip("Click to show or hide this calendar")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.toggled.connect(lambda on, k=key: self._toggle(k, on))
            self._filter.addWidget(chip)
            self._chips[key] = chip
        self._filter.addStretch()

    def _build_dropdown(self, entries: list[tuple[str, str, str]]) -> None:
        """Many calendars: one 'Calendars (x of y)' button with a scrollable, checkable list,
        so the calendar page keeps its normal width."""
        self._dropdown_keys = [key for key, _text, _color in entries]
        button = QPushButton()
        button.setObjectName("CalendarChip")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(button)
        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(8, 8, 8, 8)
        column.setSpacing(6)
        actions = QHBoxLayout()
        show_all = QPushButton("Show all")
        hide_all = QPushButton("Hide all")
        show_all.clicked.connect(lambda: self._set_all(True))
        hide_all.clicked.connect(lambda: self._set_all(False))
        actions.addWidget(show_all)
        actions.addWidget(hide_all)
        column.addLayout(actions)
        listing = QListWidget()
        listing.setObjectName("CalendarList")
        listing.setMinimumWidth(280)
        for key, text, color in entries:
            item = QListWidgetItem(color_dot(color), text)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if key in self._hidden else Qt.CheckState.Checked)
            listing.addItem(item)
        row_height = max(listing.sizeHintForRow(0), 24)
        listing.setFixedHeight(min(len(entries), 10) * row_height + 6)  # scrolls beyond 10 rows
        listing.itemChanged.connect(self._on_list_item)
        column.addWidget(listing)
        holder = QWidgetAction(menu)
        holder.setDefaultWidget(panel)
        menu.addAction(holder)
        button.setMenu(menu)
        self._filter.addWidget(button)
        self._filter.addStretch()
        self._dropdown, self._calendar_list = button, listing
        self._update_dropdown_text()

    def _update_dropdown_text(self) -> None:
        if self._dropdown is None:
            return
        total = len(self._dropdown_keys)
        shown = sum(1 for k in self._dropdown_keys if k not in self._hidden)
        self._dropdown.setText("All calendars" if shown == total else f"Calendars ({shown} of {total})")

    def _on_list_item(self, item: QListWidgetItem) -> None:
        # Update in place: rebuilding would close the open dropdown.
        key = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self._hidden.discard(key)
        else:
            self._hidden.add(key)
        self.hidden_changed.emit(sorted(self._hidden))
        self._update_dropdown_text()
        self._render()

    def _set_all(self, on: bool) -> None:
        if self._calendar_list is None:
            return
        self._calendar_list.blockSignals(True)
        for row in range(self._calendar_list.count()):
            item = self._calendar_list.item(row)
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._calendar_list.blockSignals(False)
        self._hidden = set() if on else set(self._dropdown_keys)
        self.hidden_changed.emit(sorted(self._hidden))
        self._update_dropdown_text()
        self._render()

    def _toggle(self, key: str, on: bool) -> None:
        if on:
            self._hidden.discard(key)
        else:
            self._hidden.add(key)
        self.hidden_changed.emit(sorted(self._hidden))
        self._build_filter()
        self._render()

    def _show_all(self) -> None:
        self._hidden.clear()
        self.hidden_changed.emit([])
        self._build_filter()
        self._render()

    def current_month(self) -> tuple[int, int]:
        return self._year, self._month

    def set_events(self, events: list[CalendarEvent]) -> None:
        self._events = events
        self._build_filter()  # the "Imported / other" chip depends on the events
        self._render()

    def shift_month(self, step: int) -> None:
        month = self._month + step
        year = self._year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        self._year, self._month = year, month
        self._render()
        self.month_changed.emit(year, month)

    def go_today(self) -> None:
        today = date.today()
        self._selected = today
        if (today.year, today.month) != (self._year, self._month):
            self._year, self._month = today.year, today.month
            self.month_changed.emit(self._year, self._month)
        self._render()

    # ------------------------------------------------------------ private
    def _select_day(self, day: date) -> None:
        self._selected = day
        if (day.year, day.month) != (self._year, self._month):
            self._year, self._month = day.year, day.month
            self.month_changed.emit(self._year, self._month)
        self._render()

    def _render(self) -> None:
        self._month_label.setText(f"{_calendar.month_name[self._month]} {self._year}")
        start, _end = month_grid_range(self._year, self._month)
        today = date.today()
        visible = self.visible_events()
        for i, cell in enumerate(self._cells):
            day = start + timedelta(days=i)
            cell.set_day(day, day.month != self._month, day == today, day == self._selected,
                         events_on(visible, day), self.color_of)
        self._render_schedule()

    def _render_schedule(self) -> None:
        while self._schedule.count():
            item = self._schedule.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        today = date.today()
        self._schedule_title.setText("Today's Schedule" if self._selected == today else "Schedule")
        self._schedule_date.setText(self._selected.strftime("%A, %d %B %Y"))
        events = events_on(self.visible_events(), self._selected)
        if not events:
            empty = QLabel("No events scheduled for today" if self._selected == today else "No events scheduled")
            empty.setObjectName("Faint")
            empty.setWordWrap(True)
            self._schedule.addWidget(empty)
        for ev in events:
            self._schedule.addWidget(self._event_card(ev))
        self._schedule.addStretch()

    def _event_card(self, ev: CalendarEvent) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        card.setStyleSheet(f"#Card {{ border-left: 4px solid {self.color_of(ev)}; }}")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel(ev.title)
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 600;")
        head.addWidget(title, 1)
        if ev.id is not None:
            trash = QPushButton()
            trash.setObjectName("EventDelete")
            trash.setToolTip("Delete event")
            trash.setCursor(Qt.CursorShape.PointingHandCursor)
            trash.setFixedSize(24, 24)
            trash.setIconSize(QSize(15, 15))
            trash.setIcon(icons.icon("trash", self._palette.muted if self._palette else "#8aa0b8", 15))
            trash.clicked.connect(lambda _=False, e=ev: self._confirm_delete(e))
            head.addWidget(trash, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)
        when = QLabel(time_label(ev))
        when.setObjectName("Muted")
        layout.addWidget(when)
        if ev.location:
            where = QLabel(ev.location)
            where.setObjectName("Muted")
            where.setWordWrap(True)
            layout.addWidget(where)
        account = next((a for a in self._accounts if a.id == ev.account_id), None)
        source = " · ".join(t for t in (account.email if account and len(self._accounts) > 1 else "",
                                         SOURCE_LABEL.get(ev.source, "")) if t)
        if source:
            src = QLabel(source)
            src.setObjectName("Faint")
            src.setStyleSheet("font-size: 11px;")
            layout.addWidget(src)
        if ev.description:
            card.setToolTip(ev.description)
        if ev.id is not None:
            card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            card.customContextMenuRequested.connect(lambda pos, e=ev, c=card: self._event_menu(e, c, pos))
        return card

    def _event_menu(self, ev: CalendarEvent, card: QWidget, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Delete event", lambda: self._confirm_delete(ev))
        menu.exec(card.mapToGlobal(pos))

    def _confirm_delete(self, ev: CalendarEvent) -> None:
        """Every event can be deleted; Google/Outlook events are deleted in that calendar too."""
        remote = {"google": "Google Calendar", "microsoft": "Outlook Calendar"}.get(ev.source)
        text = f"Delete “{ev.title}”?"
        if remote:
            text += f"\n\nIt is also deleted from your {remote}. If you were invited, it is removed from your calendar."
        answer = QMessageBox.question(
            self, "Delete event", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_event_requested.emit(ev.id)

    def _open_add_dialog(self, day: date) -> None:
        dialog = EventDialog(day, self._can_invite, self._palette, self,
                             accounts=sorted(self._accounts, key=lambda a: a.id),
                             default_account_id=self._active_id, colors=self._colors)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            event = dialog.build_event()
            self._selected = event.start.date()
            key = self._key(event)
            if key in self._hidden:  # show the calendar the new event was added to
                self._toggle(key, True)
            self.add_event_requested.emit(event, dialog.invitee_list())

    def _choose_ics(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import calendar file", "", "iCalendar (*.ics)")
        if path:
            self.import_requested.emit(path)

    def apply_theme(self, p: Palette) -> None:
        self._palette = p
        self._prev.setIcon(icons.icon("chevron_left", p.text, 18))
        self._next.setIcon(icons.icon("chevron_right", p.text, 18))
        if not self._sync_spinner.running:
            self._sync.setIcon(icons.icon("refresh", p.text, 16))
        self._import.setIcon(icons.icon("download", p.text, 16))
        self._render()
