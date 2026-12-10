"""MIME building/parsing, .ics import/invites, token encryption and IMAP helpers."""

from __future__ import annotations

import base64
import sys
from datetime import date, datetime

import pytest

from malemail.models.calendar_service import CalendarService, build_invite, parse_ics
from malemail.models.entities import Account, CalendarEvent, OutgoingEmail
from malemail.models.errors import IcsParseError
from malemail.models.imap_client import quote_mailbox, xoauth2_string
from malemail.models.mime_parser import html_to_text, parse_message
from malemail.models.outbound_mime_service import OutboundMimeService, build_mime
from malemail.models.token_store import TokenStore

ACCOUNT = Account(id=1, email="me@example.com", provider="google", display_name="Me Myself")


def test_mime_round_trip_with_attachment_and_unicode(tmp_path):
    attachment = tmp_path / "rapport æøå.pdf"
    attachment.write_bytes(b"%PDF-1.4 test")
    outgoing = OutgoingEmail(
        to=["a@example.com"],
        cc=["c@example.com"],
        bcc=["hidden@example.com"],
        subject="Hej – æøå",
        body_html="<p>Hej <b>verden</b></p>",
        body_text="Hej verden",
        attachment_paths=[str(attachment)],
    )
    raw = bytes(build_mime(ACCOUNT, outgoing))
    assert b"hidden@example.com" not in raw  # Bcc never appears in the headers
    parsed = parse_message(raw)
    assert parsed.subject == "Hej – æøå"
    assert parsed.to == ["a@example.com"] and parsed.cc == ["c@example.com"]
    assert parsed.sender == "me@example.com"
    assert "verden" in parsed.body_text and "<b>verden</b>" in parsed.body_html
    assert [a.filename for a in parsed.attachments] == ["rapport æøå.pdf"]
    assert parsed.attachments[0].data == b"%PDF-1.4 test"


def test_reply_headers(tmp_path):
    outgoing = OutgoingEmail(to=["a@example.com"], subject="Re: x", body_text="ok", in_reply_to="<1@x>", references="<0@x> <1@x>")
    msg = build_mime(ACCOUNT, outgoing)
    assert msg["In-Reply-To"] == "<1@x>"
    assert "<0@x>" in msg["References"]


def test_html_to_text():
    assert html_to_text("<p>Hello<br>world</p><script>x()</script>").split() == ["Hello", "world"]


def test_malformed_message_does_not_crash():
    parsed = parse_message(b"garbage without headers")
    assert parsed is not None


def test_send_uses_starttls_and_xoauth2(storage, account):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port):
            calls.append(("connect", host, port))

        def ehlo(self):
            calls.append(("ehlo",))

        def starttls(self, context=None):
            calls.append(("starttls",))

        def has_extn(self, name):
            return True

        def docmd(self, cmd, arg=""):
            mechanism, _, blob = arg.partition(" ")
            calls.append(("auth", mechanism, base64.b64decode(blob).startswith(b"user=me@example.com")))
            return 235, b"ok"

        def send_message(self, msg, from_addr=None, to_addrs=None):
            calls.append(("send", sorted(to_addrs)))
            return {}

        def quit(self):
            calls.append(("quit",))

        def close(self):
            pass

    class Auth:
        def access_token(self, acc, purpose="mail"):
            return "tok"

    service = OutboundMimeService(storage, Auth(), smtp_factory=FakeSMTP)
    sent = service.send(account, OutgoingEmail(to=["a@example.com"], bcc=["b@example.com"], subject="Hi", body_text="x"))
    names = [c[0] for c in calls]
    assert names.index("starttls") < names.index("auth") < names.index("send")
    assert ("auth", "XOAUTH2", True) in calls
    assert ["a@example.com", "b@example.com"] in [c[1] for c in calls if c[0] == "send"]
    assert [r.subject for r in storage.list_emails(account.id, "sent")] == ["Hi"]
    assert sent.folder == "sent"


ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:abc-1
DTSTART:20261210T090000
DTEND:20261210T100000
SUMMARY:Exam
LOCATION:Aula
END:VEVENT
BEGIN:VEVENT
UID:abc-2
DTSTART;VALUE=DATE:20261224
SUMMARY:Christmas
END:VEVENT
END:VCALENDAR
"""


def test_parse_ics():
    events = parse_ics(ICS)
    assert [e.title for e in events] == ["Exam", "Christmas"]
    assert events[0].start == datetime(2026, 12, 10, 9, 0) and events[0].location == "Aula"
    assert events[1].all_day and events[1].start == date(2026, 12, 24)


@pytest.mark.parametrize(
    "data",
    [b"", b"   ", b"not a calendar", b"BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR\n",
     b"BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:x\nEND:VEVENT\nEND:VCALENDAR\n"],
)
def test_invalid_ics_raises_friendly_error(data):
    with pytest.raises(IcsParseError) as info:
        parse_ics(data)
    assert info.value.user_message


def test_import_ics_file_and_query_month(storage, tmp_path):
    path = tmp_path / "events.ics"
    path.write_bytes(ICS)
    service = CalendarService(storage, auth=None)
    assert len(service.import_ics_file(path)) == 2
    assert len(service.import_ics_file(path)) == 2  # importing again does not duplicate (UID)
    events = service.events_between(date(2026, 11, 30), date(2027, 1, 3))
    assert sorted(e.title for e in events) == ["Christmas", "Exam"]


def test_invite_round_trip():
    event = CalendarEvent("Review", datetime(2026, 12, 4, 13), datetime(2026, 12, 4, 14), location="2.14")
    invite = build_invite(event, "me@example.com", ["a@example.com"])
    assert b"METHOD:REQUEST" in invite and b"mailto:a@example.com" in invite.replace(b"MAILTO", b"mailto")
    parsed = parse_ics(invite)[0]
    assert parsed.title == "Review" and parsed.location == "2.14"


def test_calendar_view_events_on_handles_dates_and_datetimes():
    from malemail.views.calendar_view import events_on

    events = parse_ics(ICS)
    assert [e.title for e in events_on(events, date(2026, 12, 24))] == ["Christmas"]
    assert [e.title for e in events_on(events, date(2026, 12, 10))] == ["Exam"]
    assert events_on(events, date(2026, 12, 25)) == []


def test_token_store_round_trip_and_delete(token_store):
    token_store.save("me@example.com", "google", '{"refresh_token": "secret"}')
    assert token_store.load("me@example.com")["token"] == '{"refresh_token": "secret"}'
    assert b"secret" not in token_store.path_for("me@example.com").read_bytes()
    token_store.delete("me@example.com")
    assert token_store.load("me@example.com") is None


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows only")
def test_dpapi_encrypts(tmp_path):
    store = TokenStore(tmp_path / "dpapi")
    store.save("x@example.com", "microsoft", "refresh-token-value")
    assert b"refresh-token-value" not in store.path_for("x@example.com").read_bytes()
    assert store.load("x@example.com")["token"] == "refresh-token-value"


def test_imap_helpers():
    assert xoauth2_string("u@x.dk", "t") == b"user=u@x.dk\x01auth=Bearer t\x01\x01"
    assert quote_mailbox("[Gmail]/Sent Mail") == '"[Gmail]/Sent Mail"'
    assert quote_mailbox('a"b') == '"a\\"b"'


def test_microsoft_client_file_with_bom_and_errors(tmp_path):
    from malemail.models.auth_session_manager import MicrosoftProvider
    from malemail.models.errors import ConfigError

    path = tmp_path / "microsoft_client.json"
    path.write_bytes(b'\xef\xbb\xbf{ "client_id": "abc-123" }')  # BOM from PowerShell 5.1
    assert MicrosoftProvider(path)._client_id() == "abc-123"
    for content, text in ((b"not json", "could not be read"), (b"{}", "no \"client_id\"")):
        path.write_bytes(content)
        with pytest.raises(ConfigError) as info:
            MicrosoftProvider(path)._client_id()
        assert text in info.value.user_message
    with pytest.raises(ConfigError) as info:
        MicrosoftProvider(tmp_path / "missing.json")._client_id()
    assert "missing" in info.value.user_message


def _smtp_that_fails(error):
    class FakeSMTP:
        closed = []

        def __init__(self, host, port):
            pass

        def ehlo(self):
            pass

        def starttls(self, context=None):
            pass

        def has_extn(self, name):
            return True

        def docmd(self, cmd, arg=""):
            return 235, b"ok"

        def send_message(self, msg, from_addr=None, to_addrs=None):
            raise error

        def quit(self):
            FakeSMTP.closed.append("quit")

        def close(self):
            FakeSMTP.closed.append("close")

    return FakeSMTP


class _Auth:
    def access_token(self, acc, purpose="mail"):
        return "tok"


def test_send_connection_lost_is_a_network_error(storage, account):
    import smtplib

    import pytest

    from malemail.models.errors import NetworkError

    for error in (smtplib.SMTPServerDisconnected("gone"), ConnectionResetError("reset"), TimeoutError("timed out")):
        smtp = _smtp_that_fails(error)
        service = OutboundMimeService(storage, _Auth(), smtp_factory=smtp)
        with pytest.raises(NetworkError) as info:
            service.send(account, OutgoingEmail(to=["a@example.com"], subject="Hi", body_text="x"))
        assert "connection was lost" in info.value.user_message and "not sent" in info.value.user_message
        assert smtp.closed == ["close"]  # no waiting for QUIT on a dead connection
    assert storage.list_emails(account.id, "sent") == []


def test_send_refused_by_server_is_not_a_network_error(storage, account):
    import smtplib

    import pytest

    from malemail.models.errors import MaleMailError, NetworkError

    smtp = _smtp_that_fails(smtplib.SMTPRecipientsRefused({"a@example.com": (550, b"no such user")}))
    service = OutboundMimeService(storage, _Auth(), smtp_factory=smtp)
    with pytest.raises(MaleMailError) as info:
        service.send(account, OutgoingEmail(to=["a@example.com"], subject="Hi", body_text="x"))
    assert not isinstance(info.value, NetworkError)
    assert "rejected" in info.value.user_message


def test_send_without_internet_when_token_cannot_refresh(storage, account):
    import pytest

    from malemail.models.errors import NetworkError

    class OfflineAuth:
        def access_token(self, acc, purpose="mail"):
            raise NetworkError("No connection to Google.")

    service = OutboundMimeService(storage, OfflineAuth(), smtp_factory=_smtp_that_fails(None))
    with pytest.raises(NetworkError) as info:
        service.send(account, OutgoingEmail(to=["a@example.com"], subject="Hi", body_text="x"))
    assert info.value.user_message == "No internet connection. The email was not sent."
