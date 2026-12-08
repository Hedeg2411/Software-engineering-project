"""Shared fixtures. Every test runs against a temporary data folder, never the real one."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from malemail.models.entities import Email  # noqa: E402
from malemail.models.local_storage import LocalStorage  # noqa: E402
from malemail.models.token_store import TokenStore  # noqa: E402


class PlainProtector:
    """Stand-in for DPAPI so the session tests run identically on any CI machine."""

    def protect(self, data: bytes) -> bytes:
        return b"P" + data[::-1]

    def unprotect(self, data: bytes) -> bytes:
        if not data.startswith(b"P"):
            raise ValueError("corrupt")
        return data[1:][::-1]


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("MALEMAIL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MALEMAIL_CONFIG_DIR", str(tmp_path / "config"))
    yield


@pytest.fixture
def storage(tmp_path):
    store = LocalStorage(tmp_path / "test.sqlite3", tmp_path / "attachments")
    yield store
    store.close()


@pytest.fixture
def token_store(tmp_path):
    return TokenStore(tmp_path / "tokens", protector=PlainProtector())


@pytest.fixture
def account(storage):
    return storage.add_account("me@example.com", "google", "Me")


def make_email(i: int = 0, **overrides) -> Email:
    values = dict(
        sender=f"sender{i}@example.com",
        sender_name=f"Sender {i}",
        subject=f"Subject {i}",
        to=["me@example.com"],
        date=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=i),
        body_text=f"Body text number {i}",
        folder="inbox",
        server_folder="INBOX",
        uid=1000 + i,
        message_id=f"<msg{i}@example.com>",
    )
    values.update(overrides)
    return Email(**values)
