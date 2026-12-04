"""Thin imaplib wrapper: TLS-only connection (NFR-05) with OAuth2 XOAUTH2 login."""

from __future__ import annotations

import imaplib
import re
import socket
import ssl
import time
from typing import Iterable, Optional

from malemail.models.entities import DRAFTS, INBOX, SENT, SPAM, TRASH
from malemail.models.errors import AuthExpiredError, MaleMailError, NetworkError

_LIST_LINE = re.compile(rb'\((?P<flags>[^)]*)\)\s+(?P<delim>"[^"]*"|NIL)\s+(?P<name>.+)$')
_UID = re.compile(rb"UID (\d+)")
_FLAGS = re.compile(rb"FLAGS \(([^)]*)\)")

SPECIAL_USE = {b"\\sent": SENT, b"\\drafts": DRAFTS, b"\\trash": TRASH, b"\\junk": SPAM}
FALLBACK_NAMES = {
    SENT: ["[Gmail]/Sent Mail", "Sent Items", "Sent", "Sendt post"],
    DRAFTS: ["[Gmail]/Drafts", "Drafts", "Kladder"],
    TRASH: ["[Gmail]/Trash", "[Gmail]/Bin", "Deleted Items", "Trash", "Slettet post"],
    SPAM: ["[Gmail]/Spam", "Junk Email", "Junk", "Spam"],
}


IMAP_DISABLED_MESSAGE = (
    "The login worked, but the mail server does not allow IMAP/SMTP access for this mailbox yet. "
    "Turn on 'Let devices and apps use IMAP' in Outlook.com settings (Mail > Forwarding and IMAP). "
    "It can take a while before the change is active."
)


def xoauth2_string(user: str, access_token: str) -> bytes:
    return f"user={user}\x01auth=Bearer {access_token}\x01\x01".encode("ascii")


def quote_mailbox(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


class ImapSession:
    """Context manager around an authenticated IMAP4_SSL connection."""

    def __init__(self, host: str, port: int, user: str, access_token: str, timeout: float = 30.0):
        self._host = host
        self._port = port
        self._user = user
        self._token = access_token
        self._timeout = timeout
        self.conn: Optional[imaplib.IMAP4_SSL] = None
        self.selected: Optional[str] = None

    def __enter__(self) -> "ImapSession":
        try:
            self.conn = imaplib.IMAP4_SSL(
                self._host, self._port, ssl_context=ssl.create_default_context(), timeout=self._timeout
            )
        except (OSError, socket.timeout) as exc:
            raise NetworkError("No connection to the mail server.", str(exc)) from exc
        try:
            self.conn.authenticate("XOAUTH2", lambda _: xoauth2_string(self._user, self._token))
        except imaplib.IMAP4.error as exc:
            self._safe_logout()
            if "not connected" in str(exc).lower():
                # Outlook: the token is valid, but IMAP access is not (yet) enabled for the mailbox
                raise MaleMailError(IMAP_DISABLED_MESSAGE, str(exc)) from exc
            raise AuthExpiredError("The mail server rejected the login. Please log in again.", str(exc)) from exc
        return self

    def __exit__(self, *exc_info) -> None:
        self._safe_logout()

    def _safe_logout(self) -> None:
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:
                pass
            self.conn = None

    def _check(self, typ: str, data, what: str):
        if typ != "OK":
            raise MaleMailError(f"The mail server could not {what}.", f"{typ} {data!r}")
        return data

    def call(self, fn, *args):
        """Run an imaplib call and translate socket problems to NetworkError."""
        try:
            return fn(*args)
        except (OSError, socket.timeout, imaplib.IMAP4.abort) as exc:
            raise NetworkError("The connection to the mail server was lost.", str(exc)) from exc

    @property
    def capabilities(self) -> tuple:
        return tuple(c.upper() for c in (self.conn.capabilities if self.conn else ()))

    # ----------------------------------------------------------------- folders
    def discover_folders(self) -> dict[str, str]:
        typ, data = self.call(self.conn.list)
        self._check(typ, data, "list folders")
        found: dict[str, str] = {INBOX: "INBOX"}
        names: list[str] = []
        for line in data:
            if isinstance(line, tuple):
                line = line[0] + line[1]
            if not line:
                continue
            match = _LIST_LINE.match(line)
            if not match:
                continue
            name = match.group("name").strip()
            if name.startswith(b'"') and name.endswith(b'"'):
                name = name[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
            decoded = name.decode("utf-8", errors="replace")
            names.append(decoded)
            for flag in match.group("flags").lower().split():
                role = SPECIAL_USE.get(flag)
                if role and role not in found:
                    found[role] = decoded
        lowered = {n.lower(): n for n in names}
        for role, candidates in FALLBACK_NAMES.items():
            if role in found:
                continue
            for candidate in candidates:
                if candidate.lower() in lowered:
                    found[role] = lowered[candidate.lower()]
                    break
        return found

    def select(self, mailbox: str, readonly: bool = False) -> int:
        typ, data = self.call(self.conn.select, quote_mailbox(mailbox), readonly)
        self._check(typ, data, f"open the folder {mailbox}")
        self.selected = mailbox
        _, validity = self.conn.response("UIDVALIDITY")
        try:
            return int(validity[0]) if validity and validity[0] else 0
        except (TypeError, ValueError):
            return 0

    # ---------------------------------------------------------------- messages
    def fetch_all_flags(self) -> dict[int, tuple[bool, bool]]:
        typ, data = self.call(self.conn.uid, "FETCH", "1:*", "(UID FLAGS)")
        if typ != "OK":
            return {}
        result: dict[int, tuple[bool, bool]] = {}
        for item in data:
            if isinstance(item, tuple):
                item = item[0]
            if not item:
                continue
            uid = _UID.search(item)
            flags = _FLAGS.search(item)
            if uid:
                flag_text = flags.group(1).lower() if flags else b""
                result[int(uid.group(1))] = (b"\\seen" in flag_text, b"\\flagged" in flag_text)
        return result

    def fetch_messages(self, uids: Iterable[int]) -> list[tuple[int, bool, bool, bytes]]:
        uid_list = ",".join(str(u) for u in uids)
        if not uid_list:
            return []
        typ, data = self.call(self.conn.uid, "FETCH", uid_list, "(UID FLAGS BODY.PEEK[])")
        self._check(typ, data, "fetch emails")
        messages = []
        for item in data:
            if not isinstance(item, tuple) or len(item) < 2:
                continue
            header, raw = item[0], item[1]
            uid = _UID.search(header)
            flags = _FLAGS.search(header)
            if not uid:
                continue
            flag_text = flags.group(1).lower() if flags else b""
            messages.append((int(uid.group(1)), b"\\seen" in flag_text, b"\\flagged" in flag_text, raw))
        return messages

    def store_flag(self, uid: int, flag: str, enabled: bool) -> None:
        typ, data = self.call(self.conn.uid, "STORE", str(uid), "+FLAGS" if enabled else "-FLAGS", f"({flag})")
        self._check(typ, data, "update flags")

    def search_message_id(self, message_id: str) -> Optional[int]:
        if not message_id:
            return None
        typ, data = self.call(self.conn.uid, "SEARCH", None, "HEADER", "Message-ID", f'"{message_id}"')
        if typ != "OK" or not data or not data[0]:
            return None
        return int(data[0].split()[-1])

    def move(self, uid: int, target: str) -> Optional[int]:
        """Move a message; returns its UID in the target folder when the server tells us."""
        if "MOVE" in self.capabilities:
            typ, data = self.call(self.conn.uid, "MOVE", str(uid), quote_mailbox(target))
            self._check(typ, data, "move the email")
        else:
            typ, data = self.call(self.conn.uid, "COPY", str(uid), quote_mailbox(target))
            self._check(typ, data, "copy the email")
            self.store_flag(uid, "\\Deleted", True)
            self.call(self.conn.expunge)
        _, copyuid = self.conn.response("COPYUID")
        if copyuid and copyuid[-1]:
            parts = copyuid[-1].split()
            if len(parts) >= 3:
                try:
                    return int(parts[2].split(b",")[-1].split(b":")[-1])
                except ValueError:
                    return None
        return None

    def expunge_uid(self, uid: int) -> None:
        self.store_flag(uid, "\\Deleted", True)
        if "UIDPLUS" in self.capabilities:
            self.call(self.conn.uid, "EXPUNGE", str(uid))
        else:
            self.call(self.conn.expunge)

    def append(self, mailbox: str, flags: str, message: bytes) -> None:
        typ, data = self.call(
            self.conn.append, quote_mailbox(mailbox), flags, imaplib.Time2Internaldate(time.time()), message
        )
        self._check(typ, data, "save the draft")
