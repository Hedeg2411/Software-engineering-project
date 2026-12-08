"""Blue themes (Requirements doc: 'General theme') rendered as Qt style sheets."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor


@dataclass(frozen=True)
class Palette:
    key: str
    name: str
    bg_top: str
    bg_bottom: str
    sidebar: str
    card: str
    card_hover: str
    card_selected: str
    border: str
    border_strong: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_hover: str
    accent_text: str
    chip: str
    danger: str
    star: str
    input_bg: str
    viewer_html_bg: str


DARK = Palette(
    key="dark",
    name="Dark blue",
    bg_top="#0f2544",
    bg_bottom="#17406a",
    sidebar="rgba(6, 20, 40, 0.35)",
    card="rgba(255, 255, 255, 0.07)",
    card_hover="rgba(255, 255, 255, 0.11)",
    card_selected="rgba(255, 255, 255, 0.17)",
    border="rgba(255, 255, 255, 0.13)",
    border_strong="rgba(255, 255, 255, 0.28)",
    text="#eaf2fb",
    muted="#a9bdd3",
    faint="#6f88a5",
    accent="#2f80d8",
    accent_hover="#3d90ea",
    accent_text="#ffffff",
    chip="rgba(255, 255, 255, 0.12)",
    danger="#ff8a8a",
    star="#f5b82e",
    input_bg="rgba(255, 255, 255, 0.10)",
    viewer_html_bg="#ffffff",
)

LIGHT = Palette(
    key="light",
    name="Light blue",
    bg_top="#e9f2fc",
    bg_bottom="#c9dff5",
    sidebar="rgba(255, 255, 255, 0.45)",
    card="rgba(255, 255, 255, 0.72)",
    card_hover="rgba(255, 255, 255, 0.88)",
    card_selected="#ffffff",
    border="rgba(30, 80, 140, 0.16)",
    border_strong="rgba(30, 80, 140, 0.38)",
    text="#13304f",
    muted="#4c6886",
    faint="#8299b2",
    accent="#2f7fd6",
    accent_hover="#2471c4",
    accent_text="#ffffff",
    chip="rgba(47, 127, 214, 0.12)",
    danger="#c62f2f",
    star="#e6a400",
    input_bg="rgba(255, 255, 255, 0.85)",
    viewer_html_bg="#ffffff",
)

THEMES = {DARK.key: DARK, LIGHT.key: LIGHT}


def qcolor(value: str) -> QColor:
    if value.startswith("rgba"):
        r, g, b, a = [float(x) for x in value[value.index("(") + 1 : -1].split(",")]
        return QColor(int(r), int(g), int(b), int(a * 255))
    return QColor(value)


def stylesheet(p: Palette) -> str:
    from malemail.views.icons import icon_file

    chevron = icon_file("chevron_down", p.muted, 14)
    return f"""
* {{
    font-family: "Segoe UI", "Roboto", sans-serif;
    color: {p.text};
}}
QMainWindow, QDialog, #AppRoot, #LoginPage, #ComposerWindow {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {p.bg_top}, stop:1 {p.bg_bottom});
}}
QToolTip {{ background: {p.bg_top}; color: {p.text}; border: 1px solid {p.border_strong}; padding: 4px; }}
QLabel {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget {{ background: transparent; border: none; }}

/* Sidebar */
#Sidebar {{ background: {p.sidebar}; border-right: 1px solid {p.border}; }}
#Wordmark {{ font-size: 21px; font-weight: 700; }}
#ComposeButton {{
    background: {p.card}; border: 1px solid {p.border_strong}; border-radius: 8px;
    padding: 8px 12px; font-size: 15px; text-align: left;
}}
#ComposeButton:hover {{ background: {p.card_hover}; }}
#ComposeButton[active="true"] {{ background: {p.card_selected}; }}
#NavButton {{
    background: transparent; border: none; border-left: 3px solid transparent; border-radius: 6px;
    padding: 7px 10px; font-size: 15px; text-align: left;
}}
#NavButton:hover {{ background: {p.card}; }}
#NavButton[active="true"] {{ background: {p.card_hover}; border-left: 3px solid {p.accent_hover}; }}
#SidebarStatus {{ color: {p.muted}; font-size: 12px; }}

/* Cards and panels */
#Card, #ViewerCard, #ComposerCard, #LoginCard, #SchedulePanel, #SettingsCard, #AccountCard {{
    background: {p.card}; border: 1px solid {p.border}; border-radius: 12px;
}}
#LoginCard {{ border: 1px solid {p.border_strong}; border-radius: 18px; }}
#PageTitle {{ font-size: 26px; font-weight: 600; }}
#SectionTitle {{ font-size: 16px; font-weight: 600; }}
#Muted {{ color: {p.muted}; }}
#Faint {{ color: {p.faint}; }}
#Separator {{ background: {p.border_strong}; max-height: 1px; min-height: 1px; border: none; }}
#WarningLabel {{ color: {p.danger}; font-weight: 600; }}
#SavedLabel {{ color: #3fb27f; font-weight: 600; }}

/* Inputs */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDateEdit, QTimeEdit, QSpinBox {{
    background: {p.input_bg}; border: 1px solid {p.border}; border-radius: 8px; padding: 6px 8px;
    selection-background-color: {p.accent};
}}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QDateEdit:focus, QTimeEdit:focus {{ border: 1px solid {p.accent_hover}; }}
#SearchField {{ border-radius: 20px; padding: 8px 14px 8px 38px; font-size: 16px; border: 1px solid {p.border_strong}; }}
#BareField, #BareEditor {{ background: transparent; border: none; padding: 2px; }}
QComboBox QAbstractItemView {{ background: {p.bg_top}; border: 1px solid {p.border_strong}; selection-background-color: {p.accent}; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QListWidget {{ background: {p.input_bg}; border: 1px solid {p.border}; border-radius: 8px; padding: 4px; outline: none; }}
QListWidget::item {{ padding: 5px 8px; border-radius: 4px; }}
QListWidget::item:selected {{ background: {p.accent}; color: {p.accent_text}; }}

/* Buttons */
QPushButton {{
    background: {p.card}; border: 1px solid {p.border_strong}; border-radius: 8px; padding: 7px 14px;
}}
QPushButton:hover {{ background: {p.card_hover}; }}
QPushButton:disabled {{ color: {p.faint}; border-color: {p.border}; }}
#PrimaryButton {{ background: {p.accent}; color: {p.accent_text}; border: 1px solid {p.accent_hover}; font-weight: 600; padding: 9px 22px; }}
#PrimaryButton:hover {{ background: {p.accent_hover}; }}
#PrimaryButton:disabled {{ background: {p.card}; color: {p.faint}; }}
#DangerButton {{ color: {p.danger}; }}
#LinkButton {{ background: transparent; border: none; color: {p.accent_hover}; padding: 2px 4px; }}
#LinkButton:hover {{ text-decoration: underline; }}
#IconButton {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 8px; padding: 6px; }}
#IconButton:hover {{ background: {p.card_hover}; }}
#FormatButton {{ background: transparent; border: none; border-radius: 6px; padding: 4px 7px; font-size: 14px; }}
#FormatButton:hover, #FormatButton:checked {{ background: {p.card_hover}; }}
#ToolbarAction {{ background: transparent; border: none; border-radius: 8px; padding: 4px 6px; font-size: 13px; color: {p.muted}; }}
#ToolbarAction:hover {{ background: {p.card}; color: {p.text}; }}
#ToolbarAction:disabled {{ color: {p.faint}; }}
#ToolbarAction[busy="true"], QPushButton[busy="true"] {{ background: {p.card}; color: {p.accent}; font-weight: 600; }}
#CalendarChip {{ background: transparent; border: 1px solid {p.border}; border-radius: 14px; padding: 4px 12px; color: {p.faint}; }}
#CalendarChip:checked {{ background: {p.card}; border: 1px solid {p.border_strong}; color: {p.text}; }}
#CalendarChip:hover {{ background: {p.card_hover}; }}
#EventDelete {{ background: transparent; border: none; border-radius: 6px; padding: 0; }}
#EventDelete:hover {{ background: {p.card_hover}; }}
#ToolbarDivider {{ color: {p.border}; background: {p.border}; max-width: 1px; margin: 0 4px; }}
#GmailButton {{
    background: #ffffff; color: #1f1f1f; border: 1px solid #dadce0; border-radius: 8px;
    font-size: 16px; font-weight: 500; padding: 10px 18px; text-align: left;
}}
#GmailButton:hover {{ background: #f1f5fb; }}
#OutlookButton {{
    background: #1f5d94; color: #ffffff; border: 1px solid #2c74b5; border-radius: 8px;
    font-size: 16px; font-weight: 500; padding: 10px 18px; text-align: left;
}}
#OutlookButton:hover {{ background: #256aa7; }}
#GmailButton:disabled, #OutlookButton:disabled {{ color: #8a9bb0; }}

/* Chips */
#Chip {{ background: {p.chip}; border: 1px solid {p.border}; border-radius: 13px; }}
#ChipClose {{ background: transparent; border: none; padding: 0 2px; color: {p.muted}; font-size: 13px; }}
#ChipClose:hover {{ color: {p.text}; }}
#AttachmentChip {{ background: {p.chip}; border: 1px solid {p.border}; border-radius: 8px; padding: 6px 10px; text-align: left; }}
#AttachmentChip:hover {{ background: {p.card_hover}; }}

/* Email list */
#EmailList {{ background: transparent; border: none; outline: none; }}

/* Calendar */
#MonthLabel {{ font-size: 22px; font-weight: 500; }}
#CalendarGrid {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 12px; }}
#DayCell {{ background: transparent; border-right: 1px solid {p.border}; border-bottom: 1px solid {p.border}; }}
#DayCell:hover {{ background: {p.card}; }}
#DayCell[selected="true"] {{ background: {p.card_hover}; border: 1px solid {p.accent_hover}; border-radius: 8px; }}
#DayNumber {{ font-size: 13px; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; border-radius: 13px; padding: 0; }}
#DayNumber[today="true"] {{ background: {p.accent}; color: {p.accent_text}; font-weight: 700; border: 2px solid {p.accent_hover}; }}
#DayNumber[outside="true"] {{ color: {p.faint}; }}
#EventPill {{ background: {p.accent}; color: {p.accent_text}; border-radius: 6px; padding: 1px 6px; font-size: 11px; }}
#WeekdayLabel {{ color: {p.muted}; font-size: 14px; }}

/* Toast */
#Toast {{ background: {p.bg_top}; border: 1px solid {p.border_strong}; border-radius: 10px; }}
#Toast[kind="error"] {{ border: 1px solid {p.danger}; }}
#ActivityItem {{ background: {p.bg_top}; border: 1px solid {p.border_strong}; border-left: 4px solid {p.accent}; border-radius: 10px; }}
#ActivityItem[state="done"] {{ border-left: 4px solid #3fb27f; }}
#ActivityItem[state="failed"] {{ border-left: 4px solid {p.danger}; }}
#ActivityTitle {{ font-weight: 600; }}
#ActivityClose {{ background: transparent; border: none; color: {p.muted}; padding: 0; font-size: 12px; }}
#ActivityClose:hover {{ color: {p.text}; }}
#OfflineBadge {{ background: {p.chip}; border: 1px solid {p.danger}; border-radius: 10px; padding: 2px 10px; color: {p.danger}; font-size: 12px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border_strong}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QMenu {{ background: {p.bg_top}; border: 1px solid {p.border_strong}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {p.card_hover}; }}
QMessageBox {{ background: {p.bg_top}; }}

/* Date / time inputs and the date-picker popup (Add Event) */
QDateEdit::drop-down, QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 28px; border: none; background: transparent;
}}
QDateEdit::down-arrow, QComboBox::down-arrow {{ image: url("{chevron}"); width: 14px; height: 14px; }}
QCalendarWidget {{ background: {p.bg_top}; border: 1px solid {p.border_strong}; border-radius: 10px; }}
QCalendarWidget QWidget {{ alternate-background-color: {p.bg_top}; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background: {p.bg_top}; border-bottom: 1px solid {p.border}; padding: 4px;
}}
QCalendarWidget QToolButton {{
    background: transparent; border: none; border-radius: 6px; padding: 4px 8px;
    color: {p.text}; font-size: 14px; font-weight: 600;
}}
QCalendarWidget QToolButton:hover {{ background: {p.card_hover}; }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; width: 0; }}
QCalendarWidget QSpinBox {{
    background: {p.input_bg}; border: 1px solid {p.border}; border-radius: 6px; padding: 2px 4px; color: {p.text};
}}
QCalendarWidget QAbstractItemView {{
    background: {p.bg_top}; color: {p.text}; outline: none; border: none;
    selection-background-color: {p.accent}; selection-color: {p.accent_text};
}}
QCalendarWidget QAbstractItemView:disabled {{ color: {p.faint}; }}
QCalendarWidget QAbstractItemView::item {{ border-radius: 6px; }}
QCalendarWidget QAbstractItemView::item:hover {{ background: {p.card_hover}; }}
QCalendarWidget QAbstractItemView::item:selected {{ background: {p.accent}; color: {p.accent_text}; font-weight: 700; }}
"""
