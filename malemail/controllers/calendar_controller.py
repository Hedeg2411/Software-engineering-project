"""CalendarController: month view, manual events, .ics import, invites, remote sync (OPT-02)."""

from __future__ import annotations

import calendar as _calendar
from datetime import date, timedelta
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal

from malemail.controllers.worker import BaseController, friendly_message
from malemail.models.calendar_service import CalendarService, build_invite
from malemail.models.entities import Account, CalendarEvent, OutgoingEmail
from malemail.models.errors import NetworkError
from malemail.models.outbound_mime_service import OutboundMimeService


def month_grid_range(year: int, month: int) -> tuple[date, date]:
    """First and last day shown in a Monday-first 6-week month grid."""
    first = date(year, month, 1)
    start = first - timedelta(days=first.weekday())
    last_day = _calendar.monthrange(year, month)[1]
    last = date(year, month, last_day)
    end = last + timedelta(days=6 - last.weekday())
    return start, end


class CalendarController(BaseController):
    events_loaded = Signal(list)
    event_added = Signal(object)
    info = Signal(str)
    sync_running = Signal(bool)

    def __init__(self, service: CalendarService, outbound: OutboundMimeService, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._service = service
        self._outbound = outbound
        self._range: tuple[date, date] = month_grid_range(date.today().year, date.today().month)
        self._accounts: list[Account] = []
        self._active: Optional[Account] = None
        self._syncing = False
        self._report = False

    def set_accounts(self, accounts: list[Account], active: Optional[Account]) -> None:
        self._accounts = accounts
        self._active = active

    def load_month(self, year: int, month: int) -> None:
        self._range = month_grid_range(year, month)
        self.reload()

    def reload(self) -> None:
        start, end = self._range
        self.run_task(self._service.events_between, start, end, on_success=self.events_loaded.emit)

    def add_event(
        self,
        event: CalendarEvent,
        invitees: list[str],
        on_done: Optional[Callable[[CalendarEvent], None]] = None,
        on_failed: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Save the event (and send invitations). on_done / on_failed let the view follow the progress.

        The event goes into the calendar of event.account_id when set (chosen in the dialog),
        otherwise into the active account's calendar.
        """
        account = next((a for a in self._accounts if a.id == event.account_id), None) or self._active

        def work() -> CalendarEvent:
            if account is not None and account.provider in ("google", "microsoft"):
                # Goes straight into the account's Google/Outlook calendar; the provider invites.
                return self._service.add_remote_event(account, event, invitees)
            event.account_id = account.id if account else None
            saved = self._service.add_event(event)
            if invitees and account is not None:
                invite = build_invite(saved, account.email, invitees)
                body = f"<p>You are invited to <b>{saved.title}</b>.</p>"
                if saved.location:
                    body += f"<p>Location: {saved.location}</p>"
                self._outbound.send(
                    account,
                    OutgoingEmail(to=invitees, subject=f"Invitation: {saved.title}", body_html=body, calendar_invite=invite),
                )
            return saved

        def done(saved: CalendarEvent) -> None:
            self.event_added.emit(saved)
            if on_done:
                on_done(saved)
            else:
                where = {"google": " to Google Calendar", "microsoft": " to Outlook Calendar"}.get(saved.source, "")
                self.info.emit(f"Event added{where}" + (" and invitation sent" if invitees else ""))
            self.reload()

        def failed(exc: BaseException) -> None:
            self.reload()  # the event may be saved even if the invitation failed
            if on_failed:
                on_failed(friendly_message(exc))
            else:
                self.error.emit(friendly_message(exc))

        self.run_task(work, on_success=done, on_error=failed)

    def delete_event(self, event_id: int) -> None:
        def failed(exc: BaseException) -> None:
            self.reload()
            self.error.emit(friendly_message(exc))

        def done(event: Optional[CalendarEvent]) -> None:
            where = {"google": " from Google Calendar", "microsoft": " from Outlook Calendar"}.get(
                event.source if event else "", ""
            )
            self.info.emit(f"Event deleted{where}")
            self.reload()

        self.run_task(self._service.delete_event, event_id, on_success=done, on_error=failed,
                      busy_message="Deleting event …")

    def import_ics(self, path: str, on_done: Optional[Callable[[list], None]] = None) -> None:
        """Sequence diagram 4.1.5: 'Add to calendar' on a .ics attachment."""

        def done(events: list[CalendarEvent]) -> None:
            self.info.emit(f"Added {len(events)} event(s) to the calendar")
            self.reload()
            if on_done:
                on_done(events)

        self.run_task(self._service.import_ics_file, path, on_success=done)

    def refresh(self) -> None:
        """Refresh button: sync now and say how it went."""
        self.sync_remote(report=True)

    def sync_remote(self, report: bool = False) -> None:
        if self._syncing:
            self._report = self._report or report
            return
        accounts = list(self._accounts)
        if not accounts:
            if report:
                self.error.emit("Log in to refresh the calendar.")
            return
        self._syncing, self._report = True, report
        self.sync_running.emit(True)

        def work() -> int:
            total = 0
            errors: list[BaseException] = []
            for account in accounts:
                try:
                    total += self._service.sync_account(account)
                except NetworkError:
                    raise
                except Exception as exc:  # one failing account must not block the others
                    errors.append(exc)
            if errors and not total:
                raise errors[0]
            return total

        def finish() -> bool:
            self._syncing = False
            self.sync_running.emit(False)
            report, self._report = self._report, False
            return report

        def done(_total: int) -> None:
            if finish():
                self.info.emit("Calendar updated")
            self.reload()

        def failed(exc: BaseException) -> None:
            report = finish()
            if isinstance(exc, NetworkError):
                if report:
                    self.error.emit("Could not refresh: no connection to the calendar service.")
            else:
                self.error.emit(friendly_message(exc))

        self.run_task(work, on_success=done, on_error=failed)
