"""Local Data & Storage Controller (Architecture doc 3.2.3 / 3.3).

The only component that touches the SQLite database. Python's sqlite3 module
does not allow sharing a connection across threads, so every transaction is
pushed onto a queue and executed by one dedicated database thread. The
database runs in WAL mode. Attachments are stored as files with pathlib
(NFR-04).
"""

from __future__ import annotations

import json
import queue
import re
import shutil
import sqlite3
import threading
from concurrent.futures import Future
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from malemail.models.entities import (
    DRAFTS,
    FAVORITES,
    INBOX,
    SPAM,
    TRASH,
    Account,
    Attachment,
    CalendarEvent,
    Email,
    EmailSummary,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS folders (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    server_name TEXT NOT NULL,
    uidvalidity INTEGER,
    PRIMARY KEY (account_id, role)
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    folder TEXT NOT NULL,
    server_folder TEXT NOT NULL DEFAULT '',
    uid INTEGER,
    message_id TEXT NOT NULL DEFAULT '',
    sender TEXT NOT NULL DEFAULT '',
    sender_name TEXT NOT NULL DEFAULT '',
    reply_to TEXT NOT NULL DEFAULT '',
    recipients TEXT NOT NULL DEFAULT '[]',
    cc TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL DEFAULT '',
    date TEXT,
    body_text TEXT NOT NULL DEFAULT '',
    body_html TEXT NOT NULL DEFAULT '',
    in_reply_to TEXT NOT NULL DEFAULT '',
    references_hdr TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    is_flagged INTEGER NOT NULL DEFAULT 0,
    is_spam_local INTEGER NOT NULL DEFAULT 0,
    has_attachments INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_emails_uid
    ON emails(account_id, server_folder, uid) WHERE uid IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_emails_list ON emails(account_id, folder, date DESC);
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY,
    email_id INTEGER NOT NULL REFERENCES emails(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size INTEGER NOT NULL DEFAULT 0,
    path TEXT NOT NULL DEFAULT '',
    content_id TEXT NOT NULL DEFAULT '',
    is_inline INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY,
    account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'local',
    external_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    all_day INTEGER NOT NULL DEFAULT 0,
    location TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_events_start ON calendar_events(start);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spam_blacklist (
    keyword TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS pending_ops (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    op TEXT NOT NULL,
    payload TEXT NOT NULL
);
"""

_SAFE_NAME = re.compile(r"[^\w.\- ()æøåÆØÅ]+", re.UNICODE)


def _safe_filename(name: str) -> str:
    cleaned = _SAFE_NAME.sub("_", name).strip(" .") or "attachment"
    return cleaned[:150]


def _to_iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _from_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def escape_like(keyword: str) -> str:
    """Escape LIKE wildcards so % and _ are searched literally (TC-03 #2)."""
    return keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class LocalStorage:
    """Thread-safe facade over SQLite and the attachment folder."""

    def __init__(self, db_path: Path | str, attachments_root: Path | str):
        self._db_path = str(db_path)
        self._attachments_root = Path(attachments_root)
        self._attachments_root.mkdir(parents=True, exist_ok=True)
        self._queue: "queue.Queue[tuple[Callable[[sqlite3.Connection], Any], Future] | None]" = queue.Queue()
        self._ready = threading.Event()
        self._init_error: Optional[BaseException] = None
        self._thread = threading.Thread(target=self._db_loop, name="sqlite-db", daemon=True)
        self._thread.start()
        self._ready.wait()
        if self._init_error:
            raise self._init_error

    # ------------------------------------------------------------------ queue
    def _db_loop(self) -> None:
        try:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(SCHEMA)
            conn.commit()
        except BaseException as exc:  # pragma: no cover - surfaced to caller
            self._init_error = exc
            self._ready.set()
            return
        self._ready.set()
        while True:
            item = self._queue.get()
            if item is None:
                break
            fn, future = item
            if not future.set_running_or_notify_cancel():
                continue
            try:
                result = fn(conn)
                conn.commit()
                future.set_result(result)
            except BaseException as exc:
                conn.rollback()
                future.set_exception(exc)
        conn.close()

    def _run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        if threading.current_thread() is self._thread:
            raise RuntimeError("Nested storage call from the database thread")
        future: Future = Future()
        self._queue.put((fn, future))
        return future.result()

    def close(self) -> None:
        if self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=5)

    # --------------------------------------------------------------- accounts
    @staticmethod
    def _account(row: sqlite3.Row) -> Account:
        return Account(row["id"], row["email"], row["provider"], row["display_name"], bool(row["is_active"]))

    def add_account(self, email: str, provider: str, display_name: str = "", make_active: bool = True) -> Account:
        def op(c: sqlite3.Connection) -> Account:
            c.execute(
                "INSERT INTO accounts(email, provider, display_name) VALUES (?, ?, ?) "
                "ON CONFLICT(email) DO UPDATE SET provider=excluded.provider, display_name=excluded.display_name",
                (email, provider, display_name),
            )
            row = c.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
            if make_active:
                c.execute("UPDATE accounts SET is_active = (id = ?)", (row["id"],))
                row = c.execute("SELECT * FROM accounts WHERE id=?", (row["id"],)).fetchone()
            return self._account(row)

        return self._run(op)

    def list_accounts(self) -> list[Account]:
        return self._run(lambda c: [self._account(r) for r in c.execute("SELECT * FROM accounts ORDER BY id")])

    def get_account(self, account_id: int) -> Optional[Account]:
        def op(c: sqlite3.Connection) -> Optional[Account]:
            row = c.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            return self._account(row) if row else None

        return self._run(op)

    def get_active_account(self) -> Optional[Account]:
        def op(c: sqlite3.Connection) -> Optional[Account]:
            row = c.execute("SELECT * FROM accounts ORDER BY is_active DESC, id LIMIT 1").fetchone()
            return self._account(row) if row else None

        return self._run(op)

    def set_active_account(self, account_id: int) -> None:
        self._run(lambda c: c.execute("UPDATE accounts SET is_active = (id = ?)", (account_id,)))

    def remove_account(self, account_id: int) -> None:
        """Remove an account and everything cached for it (multi-account isolation)."""
        self._run(lambda c: c.execute("DELETE FROM accounts WHERE id=?", (account_id,)))
        shutil.rmtree(self._attachments_root / str(account_id), ignore_errors=True)

    # ---------------------------------------------------------------- folders
    def save_folder_map(self, account_id: int, mapping: dict[str, str]) -> None:
        def op(c: sqlite3.Connection) -> None:
            for role, name in mapping.items():
                c.execute(
                    "INSERT INTO folders(account_id, role, server_name) VALUES (?, ?, ?) "
                    "ON CONFLICT(account_id, role) DO UPDATE SET server_name=excluded.server_name",
                    (account_id, role, name),
                )

        self._run(op)

    def get_folder_map(self, account_id: int) -> dict[str, str]:
        return self._run(
            lambda c: {
                r["role"]: r["server_name"]
                for r in c.execute("SELECT role, server_name FROM folders WHERE account_id=?", (account_id,))
            }
        )

    def get_uidvalidity(self, account_id: int, role: str) -> Optional[int]:
        def op(c: sqlite3.Connection) -> Optional[int]:
            row = c.execute(
                "SELECT uidvalidity FROM folders WHERE account_id=? AND role=?", (account_id, role)
            ).fetchone()
            return row["uidvalidity"] if row else None

        return self._run(op)

    def set_uidvalidity(self, account_id: int, role: str, value: int) -> None:
        self._run(
            lambda c: c.execute(
                "UPDATE folders SET uidvalidity=? WHERE account_id=? AND role=?", (value, account_id, role)
            )
        )

    def clear_folder(self, account_id: int, role: str) -> None:
        self._run(
            lambda c: c.execute(
                "DELETE FROM emails WHERE account_id=? AND folder=? AND uid IS NOT NULL", (account_id, role)
            )
        )

    # ----------------------------------------------------------------- emails
    def save_email(self, account_id: int, email: Email) -> int:
        """Insert or update an email and write its attachments to disk."""

        def op(c: sqlite3.Connection) -> int:
            values = (
                account_id,
                email.folder,
                email.server_folder,
                email.uid,
                email.message_id,
                email.sender,
                email.sender_name,
                email.reply_to,
                json.dumps(email.to),
                json.dumps(email.cc),
                email.subject,
                _to_iso(email.date),
                email.body_text,
                email.body_html,
                email.in_reply_to,
                email.references,
                int(email.is_read),
                int(email.is_flagged),
                int(email.is_spam_local),
                int(any(not a.is_inline for a in email.attachments)),
            )
            existing = None
            if email.id is not None:
                existing = email.id
            elif email.uid is not None:
                row = c.execute(
                    "SELECT id FROM emails WHERE account_id=? AND server_folder=? AND uid=?",
                    (account_id, email.server_folder, email.uid),
                ).fetchone()
                existing = row["id"] if row else None
            if existing is not None:
                c.execute(
                    "UPDATE emails SET account_id=?, folder=?, server_folder=?, uid=?, message_id=?, sender=?,"
                    " sender_name=?, reply_to=?, recipients=?, cc=?, subject=?, date=?, body_text=?, body_html=?,"
                    " in_reply_to=?, references_hdr=?, is_read=?, is_flagged=?, is_spam_local=?, has_attachments=?"
                    " WHERE id=?",
                    values + (existing,),
                )
                email_id = existing
                c.execute("DELETE FROM attachments WHERE email_id=?", (email_id,))
            else:
                cur = c.execute(
                    "INSERT INTO emails(account_id, folder, server_folder, uid, message_id, sender, sender_name,"
                    " reply_to, recipients, cc, subject, date, body_text, body_html, in_reply_to, references_hdr,"
                    " is_read, is_flagged, is_spam_local, has_attachments)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    values,
                )
                email_id = cur.lastrowid
            folder = self._attachments_root / str(account_id) / str(email_id)
            for index, att in enumerate(email.attachments):
                path = att.path
                if att.data is not None:
                    folder.mkdir(parents=True, exist_ok=True)
                    target = folder / f"{index}_{_safe_filename(att.filename)}"
                    target.write_bytes(att.data)
                    path = str(target)
                c.execute(
                    "INSERT INTO attachments(email_id, filename, content_type, size, path, content_id, is_inline)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (email_id, att.filename, att.content_type, att.size, path, att.content_id, int(att.is_inline)),
                )
            email.id = email_id
            return email_id

        return self._run(op)

    @staticmethod
    def _summary(row: sqlite3.Row) -> EmailSummary:
        return EmailSummary(
            id=row["id"],
            sender=row["sender"],
            sender_name=row["sender_name"],
            subject=row["subject"],
            date=_from_iso(row["date"]),
            is_read=bool(row["is_read"]),
            is_flagged=bool(row["is_flagged"]),
            has_attachments=bool(row["has_attachments"]),
            folder=row["folder"],
        )

    _SUMMARY_COLUMNS = "id, sender, sender_name, subject, date, is_read, is_flagged, has_attachments, folder"

    @staticmethod
    def _view_filter(view: str) -> tuple[str, tuple]:
        if view == INBOX:
            return "folder=? AND is_spam_local=0", (INBOX,)
        if view == SPAM:
            return "(folder=? OR (folder=? AND is_spam_local=1))", (SPAM, INBOX)
        if view == FAVORITES:
            return "is_flagged=1 AND is_spam_local=0 AND folder NOT IN (?, ?)", (TRASH, SPAM)
        return "folder=?", (view,)

    def list_emails(self, account_id: int, view: str, limit: int = 5000) -> list[EmailSummary]:
        where, params = self._view_filter(view)

        def op(c: sqlite3.Connection) -> list[EmailSummary]:
            rows = c.execute(
                f"SELECT {self._SUMMARY_COLUMNS} FROM emails WHERE account_id=? AND {where}"
                " ORDER BY date DESC, id DESC LIMIT ?",
                (account_id, *params, limit),
            )
            return [self._summary(r) for r in rows]

        return self._run(op)

    def search(self, account_id: int, keyword: str, limit: int = 500) -> list[EmailSummary]:
        """FR-13: keyword search across sender, subject and body. Parameterised (no SQL injection)."""
        pattern = f"%{escape_like(keyword)}%"

        def op(c: sqlite3.Connection) -> list[EmailSummary]:
            rows = c.execute(
                f"SELECT {self._SUMMARY_COLUMNS} FROM emails WHERE account_id=? AND ("
                " sender LIKE ? ESCAPE '\\' OR sender_name LIKE ? ESCAPE '\\'"
                " OR subject LIKE ? ESCAPE '\\' OR body_text LIKE ? ESCAPE '\\')"
                " ORDER BY date DESC, id DESC LIMIT ?",
                (account_id, pattern, pattern, pattern, pattern, limit),
            )
            return [self._summary(r) for r in rows]

        return self._run(op)

    def count_emails(self) -> int:
        return self._run(lambda c: c.execute("SELECT COUNT(*) FROM emails").fetchone()[0])

    def get_email(self, email_id: int) -> Optional[Email]:
        def op(c: sqlite3.Connection) -> Optional[Email]:
            row = c.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()
            if not row:
                return None
            atts = [
                Attachment(
                    filename=a["filename"],
                    content_type=a["content_type"],
                    size=a["size"],
                    path=a["path"],
                    content_id=a["content_id"],
                    is_inline=bool(a["is_inline"]),
                    id=a["id"],
                )
                for a in c.execute("SELECT * FROM attachments WHERE email_id=? ORDER BY id", (email_id,))
            ]
            return Email(
                id=row["id"],
                account_id=row["account_id"],
                sender=row["sender"],
                sender_name=row["sender_name"],
                reply_to=row["reply_to"],
                to=json.loads(row["recipients"]),
                cc=json.loads(row["cc"]),
                subject=row["subject"],
                date=_from_iso(row["date"]),
                body_text=row["body_text"],
                body_html=row["body_html"],
                message_id=row["message_id"],
                in_reply_to=row["in_reply_to"],
                references=row["references_hdr"],
                attachments=atts,
                is_read=bool(row["is_read"]),
                is_flagged=bool(row["is_flagged"]),
                is_spam_local=bool(row["is_spam_local"]),
                folder=row["folder"],
                server_folder=row["server_folder"],
                uid=row["uid"],
            )

        return self._run(op)

    def set_flags(self, email_id: int, *, read: Optional[bool] = None, flagged: Optional[bool] = None) -> None:
        def op(c: sqlite3.Connection) -> None:
            if read is not None:
                c.execute("UPDATE emails SET is_read=? WHERE id=?", (int(read), email_id))
            if flagged is not None:
                c.execute("UPDATE emails SET is_flagged=? WHERE id=?", (int(flagged), email_id))

        self._run(op)

    def move_email_local(self, email_id: int, role: str, server_folder: str, uid: Optional[int] = None) -> None:
        self._run(
            lambda c: c.execute(
                "UPDATE emails SET folder=?, server_folder=?, uid=?, is_spam_local=0 WHERE id=?",
                (role, server_folder, uid, email_id),
            )
        )

    def delete_email_local(self, email_id: int) -> None:
        def op(c: sqlite3.Connection) -> Optional[int]:
            row = c.execute("SELECT account_id FROM emails WHERE id=?", (email_id,)).fetchone()
            c.execute("DELETE FROM emails WHERE id=?", (email_id,))
            return row["account_id"] if row else None

        account_id = self._run(op)
        if account_id is not None:
            shutil.rmtree(self._attachments_root / str(account_id) / str(email_id), ignore_errors=True)

    def known_uids(self, account_id: int, server_folder: str) -> dict[int, tuple[bool, bool]]:
        """uid -> (is_read, is_flagged) for every cached email of a server folder."""
        return self._run(
            lambda c: {
                r["uid"]: (bool(r["is_read"]), bool(r["is_flagged"]))
                for r in c.execute(
                    "SELECT uid, is_read, is_flagged FROM emails WHERE account_id=? AND server_folder=?"
                    " AND uid IS NOT NULL",
                    (account_id, server_folder),
                )
            }
        )

    def apply_server_state(
        self,
        account_id: int,
        server_folder: str,
        flags: dict[int, tuple[bool, bool]],
        removed_uids: Iterable[int],
    ) -> None:
        def op(c: sqlite3.Connection) -> list[int]:
            for uid, (seen, flagged) in flags.items():
                c.execute(
                    "UPDATE emails SET is_read=?, is_flagged=? WHERE account_id=? AND server_folder=? AND uid=?",
                    (int(seen), int(flagged), account_id, server_folder, uid),
                )
            removed_ids = []
            for uid in removed_uids:
                row = c.execute(
                    "SELECT id FROM emails WHERE account_id=? AND server_folder=? AND uid=?",
                    (account_id, server_folder, uid),
                ).fetchone()
                if row:
                    removed_ids.append(row["id"])
                    c.execute("DELETE FROM emails WHERE id=?", (row["id"],))
            return removed_ids

        for email_id in self._run(op):
            shutil.rmtree(self._attachments_root / str(account_id) / str(email_id), ignore_errors=True)

    def find_by_message_id(self, account_id: int, folder: str, message_id: str) -> Optional[int]:
        def op(c: sqlite3.Connection) -> Optional[int]:
            row = c.execute(
                "SELECT id FROM emails WHERE account_id=? AND folder=? AND message_id=? LIMIT 1",
                (account_id, folder, message_id),
            ).fetchone()
            return row["id"] if row else None

        return self._run(op)

    # --------------------------------------------------------------- settings
    def get_setting(self, key: str, default: str = "") -> str:
        def op(c: sqlite3.Connection) -> str:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

        return self._run(op)

    def set_setting(self, key: str, value: str) -> None:
        self._run(
            lambda c: c.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
        )

    def get_blacklist(self) -> list[str]:
        return self._run(lambda c: [r["keyword"] for r in c.execute("SELECT keyword FROM spam_blacklist ORDER BY keyword")])

    def add_blacklist_keyword(self, keyword: str) -> None:
        keyword = keyword.strip()
        if keyword:
            self._run(lambda c: c.execute("INSERT OR IGNORE INTO spam_blacklist(keyword) VALUES (?)", (keyword,)))

    def remove_blacklist_keyword(self, keyword: str) -> None:
        self._run(lambda c: c.execute("DELETE FROM spam_blacklist WHERE keyword=?", (keyword,)))

    # --------------------------------------------------------------- calendar
    @staticmethod
    def _event_value(value: datetime | date) -> str:
        """Events are stored as local wall-clock time so day-grid queries stay simple."""
        if isinstance(value, datetime):
            if value.tzinfo is not None:
                value = value.astimezone().replace(tzinfo=None)
            return value.isoformat(timespec="seconds")
        return value.isoformat()

    @staticmethod
    def _event_parse(value: str, all_day: bool) -> datetime | date:
        if all_day:
            return date.fromisoformat(value[:10])
        return datetime.fromisoformat(value)

    def _event(self, row: sqlite3.Row) -> CalendarEvent:
        all_day = bool(row["all_day"])
        return CalendarEvent(
            id=row["id"],
            account_id=row["account_id"],
            source=row["source"],
            external_id=row["external_id"],
            title=row["title"],
            start=self._event_parse(row["start"], all_day),
            end=self._event_parse(row["end"], all_day),
            all_day=all_day,
            location=row["location"],
            description=row["description"],
        )

    def add_event(self, event: CalendarEvent) -> int:
        def op(c: sqlite3.Connection) -> int:
            if event.external_id:
                row = c.execute(
                    "SELECT id FROM calendar_events WHERE source=? AND external_id=?",
                    (event.source, event.external_id),
                ).fetchone()
                if row:
                    c.execute("DELETE FROM calendar_events WHERE id=?", (row["id"],))
            cur = c.execute(
                "INSERT INTO calendar_events(account_id, source, external_id, title, start, end, all_day, location,"
                " description) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    event.account_id,
                    event.source,
                    event.external_id,
                    event.title,
                    self._event_value(event.start),
                    self._event_value(event.end),
                    int(event.all_day),
                    event.location,
                    event.description,
                ),
            )
            event.id = cur.lastrowid
            return cur.lastrowid

        return self._run(op)

    def replace_external_events(self, account_id: int, source: str, events: list[CalendarEvent]) -> None:
        def op(c: sqlite3.Connection) -> None:
            c.execute("DELETE FROM calendar_events WHERE account_id=? AND source=?", (account_id, source))
            for ev in events:
                c.execute(
                    "INSERT INTO calendar_events(account_id, source, external_id, title, start, end, all_day,"
                    " location, description) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        account_id,
                        source,
                        ev.external_id,
                        ev.title,
                        self._event_value(ev.start),
                        self._event_value(ev.end),
                        int(ev.all_day),
                        ev.location,
                        ev.description,
                    ),
                )

        self._run(op)

    def list_events(self, start: date, end: date) -> list[CalendarEvent]:
        """Events overlapping [start, end) (dates, local)."""

        def op(c: sqlite3.Connection) -> list[CalendarEvent]:
            rows = c.execute(
                "SELECT * FROM calendar_events WHERE start < ? AND end >= ? ORDER BY start",
                (end.isoformat() + "T23:59:59", start.isoformat()),
            )
            return [self._event(r) for r in rows]

        return self._run(op)

    def get_event(self, event_id: int) -> Optional[CalendarEvent]:
        def op(c: sqlite3.Connection) -> Optional[CalendarEvent]:
            row = c.execute("SELECT * FROM calendar_events WHERE id=?", (event_id,)).fetchone()
            return self._event(row) if row else None

        return self._run(op)

    def delete_event(self, event_id: int) -> None:
        self._run(lambda c: c.execute("DELETE FROM calendar_events WHERE id=?", (event_id,)))

    # ------------------------------------------------------------ pending ops
    def add_pending_op(self, account_id: int, op_name: str, payload: dict) -> None:
        self._run(
            lambda c: c.execute(
                "INSERT INTO pending_ops(account_id, op, payload) VALUES (?, ?, ?)",
                (account_id, op_name, json.dumps(payload)),
            )
        )

    def list_pending_ops(self, account_id: int) -> list[tuple[int, str, dict]]:
        return self._run(
            lambda c: [
                (r["id"], r["op"], json.loads(r["payload"]))
                for r in c.execute("SELECT * FROM pending_ops WHERE account_id=? ORDER BY id", (account_id,))
            ]
        )

    def remove_pending_op(self, op_id: int) -> None:
        self._run(lambda c: c.execute("DELETE FROM pending_ops WHERE id=?", (op_id,)))
