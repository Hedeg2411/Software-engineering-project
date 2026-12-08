"""Calendar & .ics Service (OPT-02, Architecture doc 4.1.5).

* Parses .ics attachments and stores the events locally.
* Creates local events and builds .ics invitations for outgoing mail.
* Fetches events from Google Calendar and Microsoft Graph for the logged-in
  accounts and caches them in SQLite.
* Events created in the app are written to the active account's own calendar
  (the provider sends the invitations); deleting such an event deletes it there too.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from malemail.models.auth_session_manager import PURPOSE_CALENDAR, AuthSessionManager
from malemail.models.entities import Account, CalendarEvent
from malemail.models.errors import AuthExpiredError, IcsParseError, MaleMailError, NetworkError
from malemail.models.local_storage import LocalStorage

log = logging.getLogger(__name__)

SYNC_PAST_DAYS = 31
SYNC_FUTURE_DAYS = 180


def _as_local(value: datetime | date) -> datetime | date:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value  # floating time: keep as local wall-clock time
        return value.astimezone().replace(tzinfo=None)
    return value


def parse_ics(data: bytes) -> list[CalendarEvent]:
    """Parse every VEVENT in an .ics payload. Raises IcsParseError for invalid files."""
    from icalendar import Calendar

    if not data or not data.strip():
        raise IcsParseError("The calendar file is empty.")
    try:
        calendar = Calendar.from_ical(data)
    except Exception as exc:
        raise IcsParseError("The file is not a valid calendar file (.ics).", str(exc)) from exc
    events: list[CalendarEvent] = []
    for component in calendar.walk("VEVENT"):
        dtstart = component.get("DTSTART")
        if dtstart is None:
            raise IcsParseError("The event has no start time (DTSTART).")
        start = dtstart.dt
        dtend = component.get("DTEND")
        duration = component.get("DURATION")
        if dtend is not None:
            end = dtend.dt
        elif duration is not None:
            end = start + duration.dt
        elif isinstance(start, datetime):
            end = start + timedelta(hours=1)
        else:
            end = start + timedelta(days=1)
        all_day = not isinstance(start, datetime)
        events.append(
            CalendarEvent(
                title=str(component.get("SUMMARY", "")) or "(No title)",
                start=_as_local(start),
                end=_as_local(end),
                all_day=all_day,
                location=str(component.get("LOCATION", "")),
                description=str(component.get("DESCRIPTION", "")),
                source="ics",
                external_id=str(component.get("UID", "")) or uuid.uuid4().hex,
            )
        )
    if not events:
        raise IcsParseError("The calendar file contains no events.")
    return events


def build_invite(event: CalendarEvent, organizer: str, attendees: list[str]) -> bytes:
    """Create an iCalendar REQUEST that can be attached to an outgoing mail."""
    from icalendar import Calendar, Event, vCalAddress

    cal = Calendar()
    cal.add("prodid", "-//MaleMail//Group 6//DA")
    cal.add("version", "2.0")
    cal.add("method", "REQUEST")
    vevent = Event()
    vevent.add("uid", event.external_id or f"{uuid.uuid4().hex}@malemail")
    vevent.add("dtstamp", datetime.now(timezone.utc))
    if event.all_day:
        vevent.add("dtstart", event.start if not isinstance(event.start, datetime) else event.start.date())
        vevent.add("dtend", event.end if not isinstance(event.end, datetime) else event.end.date())
    else:
        start = event.start if isinstance(event.start, datetime) else datetime.combine(event.start, time(9))
        end = event.end if isinstance(event.end, datetime) else datetime.combine(event.end, time(10))
        vevent.add("dtstart", start.astimezone(timezone.utc))
        vevent.add("dtend", end.astimezone(timezone.utc))
    vevent.add("summary", event.title)
    if event.location:
        vevent.add("location", event.location)
    if event.description:
        vevent.add("description", event.description)
    vevent.add("organizer", vCalAddress(f"mailto:{organizer}"))
    for attendee in attendees:
        address = vCalAddress(f"mailto:{attendee}")
        address.params["ROLE"] = "REQ-PARTICIPANT"
        address.params["RSVP"] = "TRUE"
        vevent.add("attendee", address, encode=0)
    cal.add_component(vevent)
    return cal.to_ical()


HttpGet = Callable[[str, dict, dict], dict]


def _http_get(url: str, headers: dict, params: dict) -> dict:
    import requests

    try:
        response = requests.get(url, headers=headers, params=params, timeout=20)
    except requests.RequestException as exc:
        raise NetworkError("No connection to the calendar service.", str(exc)) from exc
    if response.status_code in (401, 403):
        raise AuthExpiredError("Calendar access was denied. Please log in again.", response.text[:200])
    response.raise_for_status()
    return response.json()


HttpSend = Callable[[str, str, dict, dict, Optional[dict]], Optional[dict]]

WRITE_DENIED_MESSAGE = (
    "MaleMail is not allowed to change your calendar yet. Log out of this account and log in again to allow it."
)


def _http_send(method: str, url: str, headers: dict, params: dict, body: Optional[dict]) -> Optional[dict]:
    """POST/DELETE against Google Calendar or Microsoft Graph. A missing event on DELETE counts as done."""
    import requests

    try:
        response = requests.request(method, url, headers=headers, params=params, json=body, timeout=20)
    except requests.RequestException as exc:
        raise NetworkError("No connection to the calendar service.", str(exc)) from exc
    if method == "DELETE" and response.status_code in (404, 410):
        return None
    if response.status_code in (401, 403):
        raise AuthExpiredError(WRITE_DENIED_MESSAGE, response.text[:300])
    if response.status_code >= 400:
        raise MaleMailError("The calendar service rejected the event.", f"{response.status_code} {response.text[:300]}")
    return response.json() if response.content else None


def _local_aware(value: datetime | date) -> datetime:
    if not isinstance(value, datetime):
        value = datetime.combine(value, time(0))
    return value.astimezone()  # naive values are local wall-clock time


def _day(value: datetime | date) -> date:
    return value.date() if isinstance(value, datetime) else value


def google_event_body(event: CalendarEvent, invitees: list[str]) -> dict:
    body: dict = {"summary": event.title, "location": event.location, "description": event.description}
    if event.all_day:
        body["start"] = {"date": _day(event.start).isoformat()}
        body["end"] = {"date": max(_day(event.end), _day(event.start) + timedelta(days=1)).isoformat()}
    else:
        body["start"] = {"dateTime": _local_aware(event.start).isoformat()}
        body["end"] = {"dateTime": _local_aware(event.end).isoformat()}
    if invitees:
        body["attendees"] = [{"email": address} for address in invitees]
    return body


def microsoft_event_body(event: CalendarEvent, invitees: list[str]) -> dict:
    if event.all_day:
        start = datetime.combine(_day(event.start), time(0))
        end = datetime.combine(max(_day(event.end), _day(event.start) + timedelta(days=1)), time(0))
        times = {"start": {"dateTime": start.isoformat(), "timeZone": "UTC"},
                 "end": {"dateTime": end.isoformat(), "timeZone": "UTC"}}
    else:
        to_utc = lambda v: _local_aware(v).astimezone(timezone.utc).replace(tzinfo=None).isoformat()  # noqa: E731
        times = {"start": {"dateTime": to_utc(event.start), "timeZone": "UTC"},
                 "end": {"dateTime": to_utc(event.end), "timeZone": "UTC"}}
    body: dict = {
        "subject": event.title,
        "isAllDay": event.all_day,
        "body": {"contentType": "text", "content": event.description},
        **times,
    }
    if event.location:
        body["location"] = {"displayName": event.location}
    if invitees:
        body["attendees"] = [{"emailAddress": {"address": a}, "type": "required"} for a in invitees]
    return body


GOOGLE_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GRAPH_EVENTS_URL = "https://graph.microsoft.com/v1.0/me/events"


class CalendarService:
    def __init__(
        self,
        storage: LocalStorage,
        auth: AuthSessionManager,
        http_get: Optional[HttpGet] = None,
        http_send: Optional[HttpSend] = None,
    ):
        self._storage = storage
        self._auth = auth
        self._get = http_get or _http_get
        self._send = http_send or _http_send

    # ------------------------------------------------------------- local
    def import_ics_file(self, path: Path | str) -> list[CalendarEvent]:
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            raise IcsParseError("The calendar file could not be read.", str(exc)) from exc
        events = parse_ics(data)
        for event in events:
            self._storage.add_event(event)
        return events

    def add_event(self, event: CalendarEvent) -> CalendarEvent:
        if not event.external_id:
            event.external_id = f"{uuid.uuid4().hex}@malemail"
        self._storage.add_event(event)
        return event

    def events_between(self, start: date, end: date) -> list[CalendarEvent]:
        return self._storage.list_events(start, end)

    def delete_event(self, event_id: int) -> Optional[CalendarEvent]:
        """Delete locally; events that live in Google/Outlook are deleted there first."""
        event = self._storage.get_event(event_id)
        if event is None:
            return None
        if event.source in ("google", "microsoft") and event.account_id is not None and event.external_id:
            account = self._storage.get_account(event.account_id)
            if account is not None:
                headers = {"Authorization": f"Bearer {self._auth.access_token(account, PURPOSE_CALENDAR)}"}
                if event.source == "google":
                    self._send("DELETE", f"{GOOGLE_EVENTS_URL}/{event.external_id}", headers, {"sendUpdates": "all"}, None)
                else:
                    self._send("DELETE", f"{GRAPH_EVENTS_URL}/{event.external_id}", headers, {}, None)
        self._storage.delete_event(event_id)
        return event

    # ------------------------------------------------------------ remote
    def add_remote_event(self, account: Account, event: CalendarEvent, invitees: list[str]) -> CalendarEvent:
        """Create the event in the account's own calendar (Google/Outlook) and cache it.

        The provider sends the invitations to the attendees itself.
        """
        headers = {"Authorization": f"Bearer {self._auth.access_token(account, PURPOSE_CALENDAR)}"}
        if account.provider == "google":
            created = self._send("POST", GOOGLE_EVENTS_URL, headers, {"sendUpdates": "all"},
                                 google_event_body(event, invitees))
        else:
            created = self._send("POST", GRAPH_EVENTS_URL, headers, {}, microsoft_event_body(event, invitees))
        event.source = account.provider
        event.external_id = (created or {}).get("id", "")
        event.account_id = account.id
        self._storage.add_event(event)
        return event

    def sync_account(self, account: Account) -> int:
        token = self._auth.access_token(account, PURPOSE_CALENDAR)
        headers = {"Authorization": f"Bearer {token}"}
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=SYNC_PAST_DAYS)
        end = now + timedelta(days=SYNC_FUTURE_DAYS)
        if account.provider == "google":
            events = self._fetch_google(headers, start, end)
        else:
            events = self._fetch_microsoft(headers, start, end)
        for event in events:
            event.account_id = account.id
        self._storage.replace_external_events(account.id, account.provider, events)
        return len(events)

    def _fetch_google(self, headers: dict, start: datetime, end: datetime) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        params = {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "250",
        }
        url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
        while True:
            data = self._get(url, headers, params)
            for item in data.get("items", []):
                if item.get("status") == "cancelled":
                    continue
                s, e = item.get("start", {}), item.get("end", {})
                all_day = "date" in s
                if all_day:
                    ev_start = date.fromisoformat(s["date"])
                    ev_end = date.fromisoformat(e.get("date", s["date"]))
                else:
                    ev_start = _as_local(datetime.fromisoformat(s["dateTime"]))
                    ev_end = _as_local(datetime.fromisoformat(e.get("dateTime", s["dateTime"])))
                events.append(
                    CalendarEvent(
                        title=item.get("summary", "(No title)"),
                        start=ev_start,
                        end=ev_end,
                        all_day=all_day,
                        location=item.get("location", ""),
                        description=item.get("description", ""),
                        source="google",
                        external_id=item.get("id", ""),
                    )
                )
            token = data.get("nextPageToken")
            if not token:
                return events
            params = {**params, "pageToken": token}

    def _fetch_microsoft(self, headers: dict, start: datetime, end: datetime) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        url: Optional[str] = "https://graph.microsoft.com/v1.0/me/calendarView"
        params = {
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
            "$top": "200",
            "$select": "id,subject,start,end,isAllDay,location,bodyPreview,isCancelled",
        }
        headers = {**headers, "Prefer": 'outlook.timezone="UTC"'}
        while url:
            data = self._get(url, headers, params)
            for item in data.get("value", []):
                if item.get("isCancelled"):
                    continue
                all_day = bool(item.get("isAllDay"))
                raw_start = item["start"]["dateTime"][:19]
                raw_end = item["end"]["dateTime"][:19]
                if all_day:
                    ev_start: datetime | date = date.fromisoformat(raw_start[:10])
                    ev_end: datetime | date = date.fromisoformat(raw_end[:10])
                else:
                    ev_start = _as_local(datetime.fromisoformat(raw_start).replace(tzinfo=timezone.utc))
                    ev_end = _as_local(datetime.fromisoformat(raw_end).replace(tzinfo=timezone.utc))
                events.append(
                    CalendarEvent(
                        title=item.get("subject") or "(No title)",
                        start=ev_start,
                        end=ev_end,
                        all_day=all_day,
                        location=(item.get("location") or {}).get("displayName", ""),
                        description=item.get("bodyPreview", ""),
                        source="microsoft",
                        external_id=item.get("id", ""),
                    )
                )
            url = data.get("@odata.nextLink")
            params = {}
        return events
