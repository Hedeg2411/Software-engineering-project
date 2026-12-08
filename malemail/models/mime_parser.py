"""Parse raw RFC 822 messages into Email objects (FR-06 'automatically parse body and attachments')."""

from __future__ import annotations

import html
import re
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from typing import Optional

from malemail.models.entities import Attachment, Email

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"(?i)<\s*(br|/p|/div|/tr|/li|/h\d)\s*/?>")
_HIDDEN = re.compile(r"(?is)<(script|style|head)[^>]*>.*?</\1>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def html_to_text(markup: str) -> str:
    """Rough plain-text version of an HTML body, used for search and quoting."""
    text = _HIDDEN.sub(" ", markup)
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    text = "\n".join(_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return _BLANK_LINES.sub("\n\n", text).strip()


def _decode_part(part: EmailMessage) -> str:
    try:
        content = part.get_content()
        if isinstance(content, bytes):
            return content.decode("utf-8", errors="replace")
        return content
    except (LookupError, UnicodeError, AssertionError, KeyError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode(part.get_content_charset() or "utf-8", errors="replace")


def _parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return parsedate_to_datetime(str(value))
    except (TypeError, ValueError, IndexError):
        return None


def _header(msg: EmailMessage, name: str) -> str:
    try:
        value = msg.get(name)
    except (IndexError, ValueError):  # malformed header
        value = msg.get_all(name, [""])[0] if hasattr(msg, "get_all") else ""
    return str(value or "").strip()


def parse_message(raw: bytes) -> Email:
    msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw)  # type: ignore[assignment]

    sender_name, sender = parseaddr(_header(msg, "From"))
    _, reply_to = parseaddr(_header(msg, "Reply-To"))
    to = [addr for _, addr in getaddresses([_header(msg, "To")]) if addr]
    cc = [addr for _, addr in getaddresses([_header(msg, "Cc")]) if addr]

    body_text = ""
    body_html = ""
    try:
        plain = msg.get_body(preferencelist=("plain",))
        rich = msg.get_body(preferencelist=("html",))
    except (KeyError, IndexError):
        plain = rich = None
    if plain is not None:
        body_text = _decode_part(plain)
    if rich is not None:
        body_html = _decode_part(rich)
    if not body_text and not body_html and not msg.is_multipart():
        body_text = _decode_part(msg)
    if not body_text and body_html:
        body_text = html_to_text(body_html)

    attachments: list[Attachment] = []
    for part in msg.walk():
        if part.is_multipart() or part is plain or part is rich:
            continue
        disposition = part.get_content_disposition()
        filename = part.get_filename()
        content_id = (part.get("Content-ID") or "").strip().strip("<>")
        if disposition != "attachment" and not filename and not content_id:
            continue
        data = part.get_payload(decode=True) or b""
        ctype = part.get_content_type()
        is_inline = disposition != "attachment" and bool(content_id) and ctype.startswith("image/")
        if not filename:
            ext = ctype.split("/")[-1] if "/" in ctype else "bin"
            filename = f"{'inline' if is_inline else 'attachment'}.{ext}"
        attachments.append(
            Attachment(
                filename=filename,
                content_type=ctype,
                size=len(data),
                content_id=content_id,
                is_inline=is_inline,
                data=data,
            )
        )

    return Email(
        sender=sender,
        sender_name=sender_name,
        reply_to=reply_to,
        to=to,
        cc=cc,
        subject=_header(msg, "Subject"),
        date=_parse_date(_header(msg, "Date")),
        body_text=body_text,
        body_html=body_html,
        message_id=_header(msg, "Message-ID"),
        in_reply_to=_header(msg, "In-Reply-To"),
        references=_header(msg, "References"),
        attachments=attachments,
    )
