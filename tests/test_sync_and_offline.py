"""Inbound sync with an in-memory IMAP fake: new mail, flags, deletions, spam and offline queue (NFR-07)."""

from __future__ import annotations

from email.message import EmailMessage

import pytest

from malemail.models.entities import DRAFTS, INBOX, SENT, SPAM, TRASH
from malemail.models.errors import NetworkError
from malemail.models.inbound_sync_service import InboundSyncService
from malemail.models.spam_filter import SpamFilterEngine

FOLDERS = {INBOX: "INBOX", SENT: "[Gmail]/Sent Mail", DRAFTS: "[Gmail]/Drafts", TRASH: "[Gmail]/Trash", SPAM: "[Gmail]/Spam"}


def raw_mail(subject: str, body: str = "Hello", msg_id: str = "") -> bytes:
    msg = EmailMessage()
    msg["From"] = "Anna <anna@example.com>"
    msg["To"] = "me@example.com"
    msg["Subject"] = subject
    msg["Message-ID"] = msg_id or f"<{abs(hash(subject))}@example.com>"
    msg["Date"] = "Mon, 05 Jan 2026 10:00:00 +0000"
    msg.set_content(body)
    return bytes(msg)


class FakeServer:
    def __init__(self):
        self.mailboxes = {name: {} for name in FOLDERS.values()}  # name -> uid -> [seen, flagged, raw]
        self.next_uid = 100
        self.online = True
        self.log: list[tuple] = []

    def add(self, folder: str, raw: bytes, seen=False, flagged=False) -> int:
        self.next_uid += 1
        self.mailboxes[folder][self.next_uid] = [seen, flagged, raw]
        return self.next_uid


class FakeImap:
    def __init__(self, server: FakeServer):
        self.server = server
        self.current = None

    def __enter__(self):
        if not self.server.online:
            raise NetworkError("No connection to the mail server.")
        return self

    def __exit__(self, *exc):
        return False

    def discover_folders(self):
        return dict(FOLDERS)

    def select(self, mailbox, readonly=False):
        self.current = mailbox
        return 1

    def fetch_all_flags(self):
        return {uid: (v[0], v[1]) for uid, v in self.server.mailboxes[self.current].items()}

    def fetch_messages(self, uids):
        box = self.server.mailboxes[self.current]
        return [(uid, box[uid][0], box[uid][1], box[uid][2]) for uid in uids if uid in box]

    def store_flag(self, uid, flag, enabled):
        self.server.log.append(("flag", uid, flag, enabled))
        index = 0 if flag == "\\Seen" else 1
        self.server.mailboxes[self.current][uid][index] = enabled

    def move(self, uid, target):
        self.server.log.append(("move", uid, target))
        entry = self.server.mailboxes[self.current].pop(uid)
        self.server.next_uid += 1
        self.server.mailboxes[target][self.server.next_uid] = entry
        return self.server.next_uid

    def search_message_id(self, message_id):
        return None

    def expunge_uid(self, uid):
        self.server.log.append(("expunge", uid))
        self.server.mailboxes[self.current].pop(uid, None)

    def append(self, mailbox, flags, message):
        self.server.log.append(("append", mailbox))
        self.server.add(mailbox, message, seen=True)


class FakeAuth:
    def access_token(self, account, purpose="mail"):
        return "token"


@pytest.fixture
def server():
    return FakeServer()


@pytest.fixture
def service(storage, server):
    return InboundSyncService(storage, FakeAuth(), SpamFilterEngine(), imap_factory=lambda *a: FakeImap(server))


def inbox(storage, account):
    return storage.list_emails(account.id, INBOX)


def test_initial_sync_downloads_mail(storage, account, service, server):
    server.add("INBOX", raw_mail("First"), seen=True)
    server.add("INBOX", raw_mail("Second"), flagged=True)
    report = service.sync(account)
    assert report.new_messages == 2
    rows = {r.subject: r for r in inbox(storage, account)}
    assert rows["First"].is_read and not rows["Second"].is_read
    assert rows["Second"].is_flagged
    assert [r.subject for r in storage.list_emails(account.id, "favorites")] == ["Second"]


def test_resync_is_incremental_and_applies_server_changes(storage, account, service, server):
    uid = server.add("INBOX", raw_mail("Keep"))
    gone = server.add("INBOX", raw_mail("Gone"))
    service.sync(account)
    server.mailboxes["INBOX"][uid][0] = True  # read in another client
    del server.mailboxes["INBOX"][gone]  # deleted in another client
    server.add("INBOX", raw_mail("New"))
    assert service.sync(account).new_messages == 1
    rows = {r.subject: r for r in inbox(storage, account)}
    assert set(rows) == {"Keep", "New"}
    assert rows["Keep"].is_read


def test_spam_is_detected_on_arrival(storage, account, service, server):
    storage.add_blacklist_keyword("casino")
    server.add("INBOX", raw_mail("Casino night", "Win big"))
    server.add("INBOX", raw_mail("Lunch?"))
    service.sync(account)
    assert [r.subject for r in inbox(storage, account)] == ["Lunch?"]
    assert [r.subject for r in storage.list_emails(account.id, SPAM)] == ["Casino night"]


def test_flag_and_trash_reach_server(storage, account, service, server):
    uid = server.add("INBOX", raw_mail("Hello"))
    service.sync(account)
    email = storage.get_email(inbox(storage, account)[0].id)
    assert service.set_flag(account, email, read=True)
    assert server.mailboxes["INBOX"][uid][0] is True
    assert service.move_to_trash(account, email)
    assert uid not in server.mailboxes["INBOX"]
    assert [r.subject for r in storage.list_emails(account.id, TRASH)] == ["Hello"]


def test_delete_permanently(storage, account, service, server):
    server.add("INBOX", raw_mail("Bye"))
    service.sync(account)
    email = storage.get_email(inbox(storage, account)[0].id)
    assert service.delete_permanently(account, email)
    assert all(not box for box in server.mailboxes.values())
    assert inbox(storage, account) == []


def test_offline_changes_are_queued_and_replayed(storage, account, service, server):
    uid = server.add("INBOX", raw_mail("Offline"))
    service.sync(account)
    email = storage.get_email(inbox(storage, account)[0].id)
    server.online = False
    assert service.set_flag(account, email, flagged=True) is False  # queued, not lost
    assert storage.get_email(email.id).is_flagged  # visible locally at once
    with pytest.raises(NetworkError):
        service.sync(account)
    assert inbox(storage, account)  # cached mail still readable offline
    server.online = True
    service.sync(account)
    assert server.mailboxes["INBOX"][uid][1] is True
    assert storage.list_pending_ops(account.id) == []


def test_draft_is_appended_to_server(storage, account, service, server):
    assert service.save_draft_remote(account, raw_mail("Draft"))
    assert ("append", "[Gmail]/Drafts") in server.log


def test_restore_from_trash_moves_back_to_inbox(storage, account, service, server):
    uid = server.add("INBOX", raw_mail("Oops"))
    service.sync(account)
    email = storage.get_email(inbox(storage, account)[0].id)
    assert service.move_to_trash(account, email)
    trashed = storage.get_email(storage.list_emails(account.id, TRASH)[0].id)
    assert service.restore_to_inbox(account, trashed)
    assert uid not in server.mailboxes["INBOX"] and len(server.mailboxes["INBOX"]) == 1  # back with a new UID
    assert server.mailboxes["[Gmail]/Trash"] == {}
    assert [r.subject for r in inbox(storage, account)] == ["Oops"]
    assert storage.list_emails(account.id, TRASH) == []
    service.sync(account)  # a later sync keeps it in the Inbox, once
    assert [r.subject for r in inbox(storage, account)] == ["Oops"]


def test_restore_from_trash_offline_is_queued(storage, account, service, server):
    server.add("[Gmail]/Trash", raw_mail("Old"))
    service.sync(account)
    trashed = storage.get_email(storage.list_emails(account.id, TRASH)[0].id)
    server.online = False
    assert service.restore_to_inbox(account, trashed) is False  # queued, not lost
    assert [r.subject for r in inbox(storage, account)] == ["Old"]  # visible in the Inbox at once
    server.online = True
    service.sync(account)
    assert server.mailboxes["[Gmail]/Trash"] == {} and len(server.mailboxes["INBOX"]) == 1
    assert [r.subject for r in inbox(storage, account)] == ["Old"]
    assert storage.list_pending_ops(account.id) == []
