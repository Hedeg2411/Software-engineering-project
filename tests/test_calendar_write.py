"""Events created in the app go to the active account's Google/Outlook calendar."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from malemail.models.calendar_service import (
    GOOGLE_EVENTS_URL,
    GRAPH_EVENTS_URL,
    CalendarService,
    google_event_body,
    microsoft_event_body,
)
from malemail.models.entities import CalendarEvent
from malemail.models.errors import AuthExpiredError


class FakeAuth:
    def access_token(self, account, purpose):
        return "tok"


class FakeHttp:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, params, body):
        self.calls.append((method, url, params, body))
        return {"id": "remote-1"} if method == "POST" else None


@pytest.fixture
def http():
    return FakeHttp()


def service(storage, http):
    return CalendarService(storage, FakeAuth(), http_get=lambda *a: {}, http_send=http)


@pytest.mark.parametrize("provider,url", [("google", GOOGLE_EVENTS_URL), ("microsoft", GRAPH_EVENTS_URL)])
def test_new_event_is_created_in_provider_calendar_and_cached(storage, http, provider, url):
    account = storage.add_account(f"me@{provider}.test", provider, "Me")
    event = CalendarEvent("Train", datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11), location="Gym")
    saved = service(storage, http).add_remote_event(account, event, ["a@example.com"])

    method, called_url, params, body = http.calls[0]
    assert (method, called_url) == ("POST", url)
    assert saved.source == provider and saved.external_id == "remote-1" and saved.account_id == account.id
    cached = storage.list_events(date(2026, 12, 1), date(2026, 12, 31))
    assert [(e.title, e.source, e.external_id) for e in cached] == [("Train", provider, "remote-1")]
    if provider == "google":
        assert params == {"sendUpdates": "all"}
        assert body["attendees"] == [{"email": "a@example.com"}]
    else:
        assert body["attendees"][0]["emailAddress"]["address"] == "a@example.com"


@pytest.mark.parametrize("provider,url", [("google", GOOGLE_EVENTS_URL), ("microsoft", GRAPH_EVENTS_URL)])
def test_deleting_a_provider_event_deletes_it_remotely(storage, http, provider, url):
    account = storage.add_account(f"me@{provider}.test", provider, "Me")
    svc = service(storage, http)
    saved = svc.add_remote_event(account, CalendarEvent("X", datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11)), [])
    svc.delete_event(saved.id)
    assert http.calls[-1][:2] == ("DELETE", f"{url}/remote-1")
    assert storage.get_event(saved.id) is None


def test_local_and_ics_events_are_deleted_only_locally(storage, http):
    svc = service(storage, http)
    ev = svc.add_event(CalendarEvent("Local", datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11)))
    svc.delete_event(ev.id)
    assert http.calls == [] and storage.get_event(ev.id) is None


def test_remote_failure_keeps_event_out_of_cache(storage):
    account = storage.add_account("me@gmail.test", "google", "Me")

    def denied(*_a):
        raise AuthExpiredError("not allowed")

    svc = CalendarService(storage, FakeAuth(), http_get=lambda *a: {}, http_send=denied)
    with pytest.raises(AuthExpiredError):
        svc.add_remote_event(account, CalendarEvent("X", datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11)), [])
    assert storage.list_events(date(2026, 12, 1), date(2026, 12, 31)) == []


def test_all_day_bodies_use_whole_days():
    ev = CalendarEvent("Holiday", datetime(2026, 12, 24), datetime(2026, 12, 25), all_day=True)
    g = google_event_body(ev, [])
    assert g["start"] == {"date": "2026-12-24"} and g["end"] == {"date": "2026-12-25"}
    m = microsoft_event_body(ev, [])
    assert m["isAllDay"] is True
    assert m["start"]["dateTime"] == "2026-12-24T00:00:00" and m["end"]["dateTime"] == "2026-12-25T00:00:00"


def test_timed_bodies_carry_timezone():
    ev = CalendarEvent("Meet", datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11))
    start = datetime.fromisoformat(google_event_body(ev, [])["start"]["dateTime"])
    assert start.tzinfo is not None and start.replace(tzinfo=None) == datetime(2026, 12, 8, 10)
    assert microsoft_event_body(ev, [])["start"]["timeZone"] == "UTC"
