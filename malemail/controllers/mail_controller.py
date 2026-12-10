"""MailController: folders, list, search, reading, flags, deletion, sending (UC-02, UC-03).

Every storage or network call runs on a QThread via BaseController.run_task.
Responses that arrive after the user has moved on (stale folder loads or
searches) are dropped using a request counter.
"""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from malemail import config
from malemail.controllers.worker import BaseController, friendly_message
from malemail.models.entities import FOLDER_ROLES, Account, Attachment, Email, EmailSummary, OutgoingEmail, INBOX
from malemail.models.errors import AuthExpiredError, NetworkError
from malemail.models.inbound_sync_service import InboundSyncService
from malemail.models.local_storage import LocalStorage
from malemail.models.outbound_mime_service import OutboundMimeService

log = logging.getLogger("malemail.timing")

SYNC_INTERVAL_MS = 120_000
OFFLINE_RETRY_MS = 30_000


@dataclass
class AttachmentValidation:
    ok: bool
    total_bytes: int
    message: str = ""


def validate_attachment(sizes: Iterable[int]) -> AttachmentValidation:
    """FR-08 / UC-02 E02.1: the total size of all attachments must be <= 25 MB.

    25 MB itself is allowed; 1 MB = 1,048,576 bytes (TC-01).
    """
    total = sum(int(s) for s in sizes)
    if total > config.ATTACHMENT_LIMIT_BYTES:
        mb = total / (1024 * 1024)
        return AttachmentValidation(
            False,
            total,
            f"Attachments total {mb:.1f} MB. The limit is 25 MB - remove a file to send.",
        )
    return AttachmentValidation(True, total)


class MailController(BaseController):
    emails_loaded = Signal(str, list)  # view, [EmailSummary]
    email_opened = Signal(object)  # Email
    email_updated = Signal(object)  # Email (flags changed)
    email_removed = Signal(int)  # email id
    sync_running = Signal(bool)
    offline_changed = Signal(bool)
    email_sent = Signal()
    draft_saved = Signal()
    info = Signal(str)
    session_expired = Signal()

    validate_attachment = staticmethod(validate_attachment)
    validateAttachment = staticmethod(validate_attachment)  # name used in the design/test documents

    def __init__(
        self,
        storage: LocalStorage,
        inbound: InboundSyncService,
        outbound: OutboundMimeService,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self._storage = storage
        self._inbound = inbound
        self._outbound = outbound
        self._account: Optional[Account] = None
        self._view = INBOX
        self._search = ""
        self._list_request = 0
        self._open_request = 0
        self._syncing = False
        self._manual_refresh = False
        self._offline = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.sync_all)

    # --------------------------------------------------------------- state
    @property
    def account(self) -> Optional[Account]:
        return self._account

    @property
    def current_view(self) -> str:
        return self._view

    @property
    def offline(self) -> bool:
        return self._offline

    def _set_offline(self, offline: bool) -> None:
        if offline != self._offline:
            self._offline = offline
            self.offline_changed.emit(offline)
        self._timer.start(OFFLINE_RETRY_MS if offline else SYNC_INTERVAL_MS)

    def mark_offline(self) -> None:
        self._set_offline(True)

    def set_account(self, account: Optional[Account]) -> None:
        self._account = account
        self._search = ""
        if account is None:
            self._timer.stop()
            self.emails_loaded.emit(self._view, [])
            return
        self.open_view(INBOX, sync=False)
        self.sync_all()

    # ---------------------------------------------------------------- lists
    def open_view(self, view: str, sync: bool = True) -> None:
        """Switch folder: show the cached list at once, then synchronise with the server."""
        self._view = view
        self._search = ""
        self._load_list()
        if sync and view in FOLDER_ROLES and not self._offline:
            self._sync([view])

    def reload(self) -> None:
        if self._search:
            self.search(self._search)
        else:
            self._load_list()

    def _load_list(self) -> None:
        if self._account is None:
            return
        self._list_request += 1
        request, view, account_id = self._list_request, self._view, self._account.id
        started = time.perf_counter()

        def done(rows: list[EmailSummary]) -> None:
            if request == self._list_request:
                log.info("folder '%s' loaded %d emails in %.0f ms", view, len(rows), (time.perf_counter() - started) * 1000)
                self.emails_loaded.emit(view, rows)

        self.run_task(self._storage.list_emails, account_id, view, on_success=done)

    def search(self, keyword: str) -> None:
        """A03.1: local SQLite search across sender, subject and body (works offline)."""
        if self._account is None:
            return
        self._search = keyword
        if not keyword:
            self._load_list()  # empty search shows the full list again
            return
        self._list_request += 1
        request, account_id = self._list_request, self._account.id
        started = time.perf_counter()

        def done(rows: list[EmailSummary]) -> None:
            if request == self._list_request:
                log.info("search %r returned %d emails in %.0f ms", keyword, len(rows), (time.perf_counter() - started) * 1000)
                self.emails_loaded.emit("search", rows)

        self.run_task(self._storage.search, account_id, keyword, on_success=done)

    # ----------------------------------------------------------------- sync
    def sync_all(self) -> None:
        self._sync(list(FOLDER_ROLES))

    def refresh(self) -> None:
        """Refresh button / F5: sync now and report the outcome, so the click is visibly answered."""
        if self._account is None:
            return
        self._manual_refresh = True
        if not self._syncing:  # a running sync reports when it finishes
            self.sync_all()

    def _sync(self, roles: list[str]) -> None:
        if self._account is None or self._syncing:
            return
        self._syncing = True
        self.sync_running.emit(True)
        account = self._account
        inbox_first = sorted(roles, key=lambda r: r != self._view)
        self.run_task(
            self._inbound.sync,
            account,
            tuple(inbox_first),
            on_success=lambda report: self._sync_done(account, report),
            on_error=lambda exc: self._sync_failed(account, exc),
        )

    def _sync_done(self, account: Account, report) -> None:
        self._syncing = False
        self.sync_running.emit(False)
        self._set_offline(False)
        if self._account and account.id == self._account.id:
            self.reload()
        if self._manual_refresh:
            self._manual_refresh = False
            new = getattr(report, "new_messages", 0)
            self.info.emit(f"Mail updated: {new} new email{'s' if new != 1 else ''}" if new else "Mail is up to date")

    def _sync_failed(self, account: Account, exc: BaseException) -> None:
        self._syncing = False
        self.sync_running.emit(False)
        manual, self._manual_refresh = self._manual_refresh, False
        if isinstance(exc, NetworkError):
            self._set_offline(True)  # R6: stop syncing, keep cached mail browsable
            if manual:
                self.error.emit("Could not refresh: no connection to the mail server.")
            return
        if isinstance(exc, AuthExpiredError):
            self.session_expired.emit()
        self.error.emit(friendly_message(exc))

    # -------------------------------------------------------------- reading
    def open_email(self, email_id: int) -> None:
        self._open_request += 1
        request = self._open_request
        started = time.perf_counter()

        def done(email: Optional[Email]) -> None:
            if request != self._open_request or email is None:
                return
            log.info("opened email %s in %.0f ms", email_id, (time.perf_counter() - started) * 1000)
            self.email_opened.emit(email)
            if not email.is_read:
                self.set_read(email, True)

        self.run_task(self._storage.get_email, email_id, on_success=done)

    def get_email_blocking(self, email_id: int) -> Optional[Email]:
        return self._storage.get_email(email_id)

    # ---------------------------------------------------------------- flags
    def _flag(self, email: Email, *, read: Optional[bool] = None, flagged: Optional[bool] = None) -> None:
        if self._account is None:
            return
        if read is not None:
            email.is_read = read
        if flagged is not None:
            email.is_flagged = flagged
        self.email_updated.emit(email)
        account = self._account

        def done(ok: bool) -> None:
            if not ok:
                self._set_offline(True)
            self.reload()

        self.run_task(self._inbound.set_flag, account, email, read=read, flagged=flagged, on_success=done)

    def set_read(self, email: Email, read: bool) -> None:
        self._flag(email, read=read)

    def toggle_favorite(self, email: Email) -> None:
        self._flag(email, flagged=not email.is_flagged)

    # -------------------------------------------------------------- delete
    def delete(self, email: Email, permanent: bool) -> None:
        """FR-12: move to trash or delete permanently."""
        if self._account is None:
            return
        account = self._account
        fn = self._inbound.delete_permanently if permanent else self._inbound.move_to_trash
        self.email_removed.emit(email.id)

        def done(ok: bool) -> None:
            if not ok:
                self._set_offline(True)
                self.info.emit("Offline: the change will be synchronised when the connection is back.")
            self.reload()

        self.run_task(fn, account, email, on_success=done)

    def restore(self, email: Email) -> None:
        """Move an email from Trash back to the Inbox."""
        if self._account is None:
            return
        account = self._account
        self.email_removed.emit(email.id)

        def done(ok: bool) -> None:
            if ok:
                self.info.emit("Moved back to Inbox")
            else:
                self._set_offline(True)
                self.info.emit("Moved back to Inbox. Offline: the change will be synchronised when the connection is back.")
            self.reload()

        self.run_task(self._inbound.restore_to_inbox, account, email, on_success=done)

    # ---------------------------------------------------------- attachments
    def save_attachment(self, attachment: Attachment, target: str) -> None:
        def copy() -> str:
            shutil.copyfile(attachment.path, target)
            return target

        self.run_task(copy, on_success=lambda path: self.info.emit(f"Saved {Path(path).name}"))

    # -------------------------------------------------------------- sending
    def send(
        self,
        outgoing: OutgoingEmail,
        on_sent: Optional[Callable[[], None]] = None,
        on_failed: Optional[Callable[[str], None]] = None,
    ) -> bool:
        """Send in the background. The caller follows progress through on_sent / on_failed."""
        def fail(message: str) -> bool:
            if on_failed:
                on_failed(message)
            else:
                self.error.emit(message)
            return False

        if self._account is None:
            return fail("You are not logged in.")
        from malemail.models.outbound_mime_service import attachment_sizes

        check = validate_attachment(attachment_sizes(outgoing))
        if not check.ok:
            return fail(check.message)
        account = self._account

        def done(_email: Email) -> None:
            self.email_sent.emit()
            if on_sent:
                on_sent()
            else:
                self.info.emit("Email sent")
            if self._view in ("sent", "drafts"):
                self.reload()

        def failed(exc: BaseException) -> None:
            if isinstance(exc, AuthExpiredError):
                self.session_expired.emit()
            elif isinstance(exc, NetworkError):
                self._set_offline(True)  # retry the connection every 30 s, like a failed sync
            fail(friendly_message(exc))

        self.run_task(self._outbound.send, account, outgoing, on_success=done, on_error=failed)
        return True

    def save_draft(self, outgoing: OutgoingEmail) -> None:
        if self._account is None:
            return
        account = self._account

        def save():
            _draft, raw = self._outbound.save_draft(account, outgoing)
            return self._inbound.save_draft_remote(account, raw)

        def done(ok: bool) -> None:
            self.draft_saved.emit()
            self.info.emit("Draft saved" if ok else "Draft saved locally (offline)")
            if self._view == "drafts":
                self.reload()

        self.run_task(save, on_success=done)

    def discard_draft(self, draft_id: Optional[int]) -> None:
        if draft_id is not None:
            self.run_task(self._storage.delete_email_local, draft_id, on_success=lambda _: self.reload())

    def stop(self) -> None:
        self._timer.stop()
        self.wait_all()
