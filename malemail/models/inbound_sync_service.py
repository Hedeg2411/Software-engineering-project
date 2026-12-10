"""Inbound & Sync Service (FR-06, FR-10, FR-11, FR-12, Architecture doc 4.1.2).

Fetches mail over IMAP (imaplib), runs new inbox mail through the Spam Filter
Engine and caches everything through the Local Data & Storage Controller.
Flag changes, moves and deletions are written to the server; when the server
cannot be reached they are queued as pending operations and replayed on the
next successful sync, so the app keeps working offline (NFR-07).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

from malemail import config
from malemail.models.auth_session_manager import AuthSessionManager
from malemail.models.entities import DRAFTS, FOLDER_ROLES, INBOX, SPAM, TRASH, Account, Email
from malemail.models.errors import MaleMailError, NetworkError
from malemail.models.imap_client import ImapSession
from malemail.models.local_storage import LocalStorage
from malemail.models.mime_parser import parse_message
from malemail.models.spam_filter import SpamFilterEngine

log = logging.getLogger(__name__)

INITIAL_FETCH_LIMIT = 200  # newest messages fetched per folder on first sync
FETCH_BATCH = 20

ImapFactory = Callable[[str, int, str, str], ImapSession]


@dataclass
class SyncReport:
    new_messages: int = 0
    folders: list[str] = field(default_factory=list)


class InboundSyncService:
    def __init__(
        self,
        storage: LocalStorage,
        auth: AuthSessionManager,
        spam_filter: SpamFilterEngine,
        imap_factory: Optional[ImapFactory] = None,
    ):
        self._storage = storage
        self._auth = auth
        self._spam = spam_filter
        self._imap_factory = imap_factory or ImapSession

    # ------------------------------------------------------------- sessions
    def _session(self, account: Account) -> ImapSession:
        servers = config.SERVERS[account.provider]
        token = self._auth.access_token(account)
        return self._imap_factory(servers.imap_host, servers.imap_port, account.email, token)

    def _folders(self, imap: ImapSession, account: Account) -> dict[str, str]:
        mapping = self._storage.get_folder_map(account.id)
        if not all(role in mapping for role in FOLDER_ROLES):
            mapping = imap.discover_folders()
            self._storage.save_folder_map(account.id, mapping)
        return mapping

    # ----------------------------------------------------------------- sync
    def sync(
        self,
        account: Account,
        roles: tuple[str, ...] = FOLDER_ROLES,
        progress: Optional[Callable[[str], None]] = None,
    ) -> SyncReport:
        report = SyncReport()
        with self._session(account) as imap:
            folders = self._folders(imap, account)
            self._replay_pending(imap, account, folders)
            for role in roles:
                server_name = folders.get(role)
                if not server_name:
                    continue
                if progress:
                    progress(role)
                report.new_messages += self._sync_folder(imap, account, role, server_name)
                report.folders.append(role)
        return report

    def _sync_folder(self, imap: ImapSession, account: Account, role: str, server_name: str) -> int:
        validity = imap.select(server_name, readonly=True)
        if validity and self._storage.get_uidvalidity(account.id, role) not in (None, validity):
            self._storage.clear_folder(account.id, role)  # UIDs were reset by the server
        if validity:
            self._storage.set_uidvalidity(account.id, role, validity)

        server_flags = imap.fetch_all_flags()
        known = self._storage.known_uids(account.id, server_name)
        removed = [uid for uid in known if uid not in server_flags]
        changed = {uid: state for uid, state in server_flags.items() if uid in known and known[uid] != state}
        if removed or changed:
            self._storage.apply_server_state(account.id, server_name, changed, removed)

        new_uids = sorted(uid for uid in server_flags if uid not in known)
        new_uids = new_uids[-INITIAL_FETCH_LIMIT:] if not known else new_uids[-1000:]
        blacklist = self._storage.get_blacklist() if role == INBOX else []
        auto_rule = self._storage.get_setting("spam_auto_rule", "1") == "1"
        count = 0
        for start in range(0, len(new_uids), FETCH_BATCH):
            for uid, seen, flagged, raw in imap.fetch_messages(new_uids[start : start + FETCH_BATCH]):
                try:
                    email = parse_message(raw)
                except Exception as exc:  # a malformed mail must never stop the sync
                    log.warning("could not parse uid=%s: %s", uid, exc)
                    continue
                email.uid = uid
                email.folder = role
                email.server_folder = server_name
                email.is_read = seen
                email.is_flagged = flagged
                if role == INBOX:
                    email.is_spam_local = self._spam.is_spam(email, blacklist, use_auto_rule=auto_rule)
                if email.message_id:
                    existing = self._storage.find_by_message_id(account.id, role, email.message_id)
                    if existing is not None:
                        current = self._storage.get_email(existing)
                        if current is not None and current.uid is None:
                            email.id = existing  # local placeholder after a move: attach the real UID
                self._storage.save_email(account.id, email)
                count += 1
        return count

    # ------------------------------------------------------------ operations
    def _with_server(self, account: Account, op: str, payload: dict) -> bool:
        """Run one write operation on the server, or queue it when offline."""
        try:
            with self._session(account) as imap:
                folders = self._folders(imap, account)
                self._apply_op(imap, folders, op, payload)
            return True
        except NetworkError:
            self._storage.add_pending_op(account.id, op, payload)
            return False

    def _replay_pending(self, imap: ImapSession, account: Account, folders: dict[str, str]) -> None:
        for op_id, op, payload in self._storage.list_pending_ops(account.id):
            try:
                self._apply_op(imap, folders, op, payload)
            except NetworkError:
                raise
            except MaleMailError as exc:
                log.warning("dropping pending op %s: %s", op, exc)
            self._storage.remove_pending_op(op_id)

    def _apply_op(self, imap: ImapSession, folders: dict[str, str], op: str, payload: dict) -> None:
        server_folder = payload.get("server_folder", "")
        uid = payload.get("uid")
        if op == "flag":
            if uid is None:
                return
            imap.select(server_folder)
            imap.store_flag(uid, payload["flag"], payload["enabled"])
        elif op == "move":
            if uid is None:
                return
            imap.select(server_folder)
            payload["new_uid"] = imap.move(uid, folders[payload["target_role"]])
        elif op == "delete":
            trash = folders.get(TRASH)
            if uid is not None:
                imap.select(server_folder)
                if server_folder != trash and trash:
                    new_uid = imap.move(uid, trash)
                    imap.select(trash)
                    uid = new_uid or imap.search_message_id(payload.get("message_id", ""))
                    if uid is None:
                        return
                imap.expunge_uid(uid)
        elif op == "append_draft":
            imap.append(folders[DRAFTS], "(\\Draft \\Seen)", payload["raw"].encode("latin-1"))

    def set_flag(self, account: Account, email: Email, *, read: Optional[bool] = None, flagged: Optional[bool] = None) -> bool:
        self._storage.set_flags(email.id, read=read, flagged=flagged)
        if email.uid is None:
            return True
        ok = True
        if read is not None:
            ok &= self._with_server(
                account, "flag", {"server_folder": email.server_folder, "uid": email.uid, "flag": "\\Seen", "enabled": read}
            )
        if flagged is not None:
            ok &= self._with_server(
                account,
                "flag",
                {"server_folder": email.server_folder, "uid": email.uid, "flag": "\\Flagged", "enabled": flagged},
            )
        return ok

    def _move(self, account: Account, email: Email, target_role: str) -> bool:
        """Move an email to another standard folder, locally at once and on the server (or queued)."""
        folders = self._storage.get_folder_map(account.id)
        target = folders.get(target_role, "")
        payload = {"server_folder": email.server_folder, "uid": email.uid, "target_role": target_role}
        ok = True
        if email.uid is not None:
            ok = self._with_server(account, "move", payload)
        self._storage.move_email_local(email.id, target_role, target, payload.get("new_uid"))
        return ok

    def move_to_trash(self, account: Account, email: Email) -> bool:
        return self._move(account, email, TRASH)

    def restore_to_inbox(self, account: Account, email: Email) -> bool:
        """Move an email from Trash back to the Inbox (undo of move_to_trash)."""
        return self._move(account, email, INBOX)

    def delete_permanently(self, account: Account, email: Email) -> bool:
        payload = {"server_folder": email.server_folder, "uid": email.uid, "message_id": email.message_id}
        ok = True
        if email.uid is not None:
            ok = self._with_server(account, "delete", payload)
        self._storage.delete_email_local(email.id)
        return ok

    def save_draft_remote(self, account: Account, raw: bytes) -> bool:
        return self._with_server(account, "append_draft", {"raw": raw.decode("latin-1")})

    @staticmethod
    def is_spam_view(role: str) -> bool:
        return role == SPAM
