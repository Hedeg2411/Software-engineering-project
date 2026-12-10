"""Outbound & MIME Service (FR-05, FR-07, FR-08, FR-09, Architecture doc 4.1.3).

Builds a MIME message with Python's email package and sends it over SMTP with
STARTTLS (TLS is required, NFR-05) and OAuth2 XOAUTH2 authentication. After a
successful send a copy is stored in the local Sent folder.
"""

from __future__ import annotations

import base64
import mimetypes
import smtplib
import socket
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path
from typing import Callable, Optional

from malemail import config
from malemail.models.auth_session_manager import AuthSessionManager
from malemail.models.entities import DRAFTS, SENT, Account, Attachment, Email, OutgoingEmail
from malemail.models.errors import AttachmentTooLargeError, AuthExpiredError, MaleMailError, NetworkError
from malemail.models.imap_client import IMAP_DISABLED_MESSAGE, xoauth2_string
from malemail.models.local_storage import LocalStorage
from malemail.models.mime_parser import html_to_text

SmtpFactory = Callable[[str, int], smtplib.SMTP]

NO_CONNECTION_MESSAGE = "No internet connection. The email was not sent."
CONNECTION_LOST_MESSAGE = "The internet connection was lost while sending. The email was not sent."


def attachment_sizes(outgoing: OutgoingEmail) -> list[int]:
    sizes = [Path(p).stat().st_size for p in outgoing.attachment_paths]
    sizes += [a.size for a in outgoing.extra_attachments]
    return sizes


def build_mime(account: Account, outgoing: OutgoingEmail) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((account.display_name, account.email)) if account.display_name else account.email
    msg["To"] = ", ".join(outgoing.to)
    if outgoing.cc:
        msg["Cc"] = ", ".join(outgoing.cc)
    msg["Subject"] = outgoing.subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=account.email.split("@")[-1] or None)
    if outgoing.in_reply_to:
        msg["In-Reply-To"] = outgoing.in_reply_to
    if outgoing.references:
        msg["References"] = outgoing.references

    text = outgoing.body_text or html_to_text(outgoing.body_html)
    msg.set_content(text)
    if outgoing.body_html:
        msg.add_alternative(outgoing.body_html, subtype="html")

    for path_str in outgoing.attachment_paths:
        path = Path(path_str)
        ctype, _ = mimetypes.guess_type(path.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    for att in outgoing.extra_attachments:
        data = att.data if att.data is not None else Path(att.path).read_bytes()
        maintype, subtype = (att.content_type or "application/octet-stream").split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=att.filename)
    if outgoing.calendar_invite:
        msg.add_attachment(
            outgoing.calendar_invite,
            maintype="text",
            subtype="calendar",
            filename="invite.ics",
            params={"method": "REQUEST"},
        )
    return msg


def _default_smtp(host: str, port: int) -> smtplib.SMTP:
    return smtplib.SMTP(host, port, timeout=30)


class OutboundMimeService:
    def __init__(
        self,
        storage: LocalStorage,
        auth: AuthSessionManager,
        smtp_factory: Optional[SmtpFactory] = None,
    ):
        self._storage = storage
        self._auth = auth
        self._smtp_factory = smtp_factory or _default_smtp

    def send(self, account: Account, outgoing: OutgoingEmail) -> Email:
        if sum(attachment_sizes(outgoing)) > config.ATTACHMENT_LIMIT_BYTES:
            raise AttachmentTooLargeError("Attachments exceed 25 MB.")
        msg = build_mime(account, outgoing)
        recipients = list(dict.fromkeys(outgoing.to + outgoing.cc + outgoing.bcc))
        if not recipients:
            raise MaleMailError("Add at least one recipient.")
        try:
            token = self._auth.access_token(account)
        except NetworkError as exc:  # the login token could not be refreshed: no internet
            raise NetworkError(NO_CONNECTION_MESSAGE, exc.detail or str(exc)) from exc
        servers = config.SERVERS[account.provider]
        try:
            smtp = self._smtp_factory(servers.smtp_host, servers.smtp_port)
        except (OSError, socket.timeout) as exc:
            raise NetworkError(NO_CONNECTION_MESSAGE, str(exc)) from exc
        connection_lost = False
        try:
            smtp.ehlo()
            if not smtp.has_extn("starttls"):
                raise MaleMailError("The server does not support encryption (TLS). The email was not sent.")
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            auth = base64.b64encode(xoauth2_string(account.email, token)).decode("ascii")
            code, response = smtp.docmd("AUTH", f"XOAUTH2 {auth}")
            if code != 235 and b"disabled" in (response or b"").lower():
                raise MaleMailError(IMAP_DISABLED_MESSAGE, f"{code} {response!r}")
            if code != 235:
                raise AuthExpiredError("The mail server rejected the login. Please log in again.", f"{code} {response!r}")
            smtp.send_message(msg, from_addr=account.email, to_addrs=recipients)
        # SMTPException is a subclass of OSError, so the order of these handlers matters:
        # a dropped connection is a network error, a refusal from the server is not.
        except smtplib.SMTPServerDisconnected as exc:
            connection_lost = True
            raise NetworkError(CONNECTION_LOST_MESSAGE, str(exc)) from exc
        except smtplib.SMTPException as exc:
            raise MaleMailError("The mail server rejected the email.", str(exc)) from exc
        except (OSError, socket.timeout) as exc:
            connection_lost = True
            raise NetworkError(CONNECTION_LOST_MESSAGE, str(exc)) from exc
        finally:
            try:
                if connection_lost:
                    smtp.close()  # do not wait for a reply to QUIT on a dead connection
                else:
                    smtp.quit()
            except Exception:
                pass

        sent = self._as_local_email(account, outgoing, msg, SENT)
        sent.is_read = True
        self._storage.save_email(account.id, sent)
        if outgoing.draft_id is not None:
            self._storage.delete_email_local(outgoing.draft_id)
        return sent

    def save_draft(self, account: Account, outgoing: OutgoingEmail) -> tuple[Email, bytes]:
        msg = build_mime(account, outgoing)
        draft = self._as_local_email(account, outgoing, msg, DRAFTS)
        draft.is_read = True
        draft.id = outgoing.draft_id
        self._storage.save_email(account.id, draft)
        return draft, bytes(msg)

    def _as_local_email(self, account: Account, outgoing: OutgoingEmail, msg: EmailMessage, folder: str) -> Email:
        attachments = []
        for path_str in outgoing.attachment_paths:
            path = Path(path_str)
            ctype, _ = mimetypes.guess_type(path.name)
            attachments.append(
                Attachment(path.name, ctype or "application/octet-stream", path.stat().st_size, data=path.read_bytes())
            )
        for att in outgoing.extra_attachments:
            data = att.data if att.data is not None else Path(att.path).read_bytes()
            attachments.append(Attachment(att.filename, att.content_type, att.size, data=data))
        folder_map = self._storage.get_folder_map(account.id)
        return Email(
            sender=account.email,
            sender_name=account.display_name,
            to=outgoing.to,
            cc=outgoing.cc,
            subject=outgoing.subject,
            date=datetime.now(timezone.utc),
            body_text=outgoing.body_text or html_to_text(outgoing.body_html),
            body_html=outgoing.body_html,
            message_id=str(msg["Message-ID"]),
            in_reply_to=outgoing.in_reply_to,
            references=outgoing.references,
            attachments=attachments,
            folder=folder,
            server_folder=folder_map.get(folder, ""),
        )
