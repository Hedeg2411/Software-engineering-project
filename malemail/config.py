"""Paths and provider constants.

Runtime data (SQLite cache, attachments, encrypted tokens, logs) lives in
%LOCALAPPDATA%\\MaleMail. OAuth client configuration (credentials.json from
Google Cloud Console and the Microsoft Entra client ID) is read from a config
folder that is excluded from git (NFR-06).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from malemail import APP_NAME

ATTACHMENT_LIMIT_BYTES = 25 * 1024 * 1024  # FR-08: 25 MB, 1 MB = 1,048,576 bytes


def _project_root() -> Path:
    if getattr(sys, "frozen", False):  # PyInstaller bundle
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    override = os.environ.get("MALEMAIL_DATA_DIR")
    if override:
        base = Path(override)
    else:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_dir() -> Path:
    """Folder holding credentials.json and microsoft_client.json.

    Lookup order: MALEMAIL_CONFIG_DIR, <project or exe folder>/config,
    %APPDATA%/MaleMail/config.
    """
    override = os.environ.get("MALEMAIL_CONFIG_DIR")
    if override:
        return Path(override)
    local = _project_root() / "config"
    if local.exists():
        return local
    return Path(os.environ.get("APPDATA", Path.home())) / APP_NAME / "config"


def resource_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    candidate = base / "resources" / name
    if candidate.exists():
        return candidate
    return Path(__file__).resolve().parent / "resources" / name


def database_path() -> Path:
    return data_dir() / "malemail.sqlite3"


def attachments_dir() -> Path:
    path = data_dir() / "attachments"
    path.mkdir(parents=True, exist_ok=True)
    return path


def tokens_dir() -> Path:
    path = data_dir() / "tokens"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass(frozen=True)
class ProviderServers:
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int


SERVERS = {
    "google": ProviderServers("imap.gmail.com", 993, "smtp.gmail.com", 587),
    "microsoft": ProviderServers("outlook.office365.com", 993, "smtp.office365.com", 587),
}

GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://mail.google.com/",
    "https://www.googleapis.com/auth/calendar.events",  # read + create/delete events
]

MICROSOFT_AUTHORITY = "https://login.microsoftonline.com/common"
MICROSOFT_MAIL_SCOPES = [
    "https://outlook.office.com/IMAP.AccessAsUser.All",
    "https://outlook.office.com/SMTP.Send",
]
MICROSOFT_CALENDAR_SCOPES = ["https://graph.microsoft.com/Calendars.ReadWrite"]
