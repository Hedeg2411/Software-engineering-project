"""Plain data objects passed between layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

# Folder roles used throughout the app. Server folder names differ per
# provider; the Inbound & Sync Service maps them onto these roles.
INBOX = "inbox"
SENT = "sent"
DRAFTS = "drafts"
TRASH = "trash"
SPAM = "spam"
FAVORITES = "favorites"  # virtual view: starred emails
FOLDER_ROLES = (INBOX, SENT, DRAFTS, TRASH, SPAM)


@dataclass
class Account:
    id: int
    email: str
    provider: str  # "google" | "microsoft"
    display_name: str = ""
    is_active: bool = False


@dataclass
class Attachment:
    filename: str
    content_type: str
    size: int
    path: str = ""
    content_id: str = ""
    is_inline: bool = False
    id: Optional[int] = None
    data: Optional[bytes] = None  # only set before the file is written to disk


@dataclass
class EmailSummary:
    """A row in the email list (US-2.1)."""

    id: int
    sender: str
    sender_name: str
    subject: str
    date: Optional[datetime]
    is_read: bool
    is_flagged: bool
    has_attachments: bool
    folder: str


@dataclass
class Email:
    sender: str
    subject: str
    sender_name: str = ""
    to: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    reply_to: str = ""
    date: Optional[datetime] = None
    body_text: str = ""
    body_html: str = ""
    message_id: str = ""
    in_reply_to: str = ""
    references: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    is_read: bool = False
    is_flagged: bool = False
    is_spam_local: bool = False
    folder: str = INBOX
    server_folder: str = ""
    uid: Optional[int] = None
    id: Optional[int] = None
    account_id: Optional[int] = None


@dataclass
class OutgoingEmail:
    to: list[str]
    subject: str
    body_html: str = ""
    body_text: str = ""
    cc: list[str] = field(default_factory=list)
    bcc: list[str] = field(default_factory=list)
    attachment_paths: list[str] = field(default_factory=list)
    extra_attachments: list[Attachment] = field(default_factory=list)  # e.g. forwarded files
    in_reply_to: str = ""
    references: str = ""
    calendar_invite: Optional[bytes] = None  # .ics payload (OPT-02)
    draft_id: Optional[int] = None


@dataclass
class CalendarEvent:
    title: str
    start: datetime | date
    end: datetime | date
    all_day: bool = False
    location: str = ""
    description: str = ""
    source: str = "local"  # local | ics | google | microsoft
    external_id: str = ""
    account_id: Optional[int] = None
    id: Optional[int] = None
