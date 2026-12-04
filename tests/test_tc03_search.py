"""TC-03: local search (FR-13, A03.1) incl. special characters and SQL injection attempts."""

from __future__ import annotations

import time

import pytest

from conftest import make_email


@pytest.fixture
def seeded(storage, account):
    mails = [
        make_email(1, sender="anna@uni.dk", sender_name="Anna Jensen", subject="Project meeting", body_text="See you at 10"),
        make_email(2, subject="50% discount today", body_text="Only today"),
        make_email(3, subject="file_name.txt attached", body_text="underscore test"),
        make_email(4, subject="Rødgrød med fløde", body_text="Æble og Øl på Ålborg"),
        make_email(5, subject="O'Brien's report", body_text='quote " and backslash \\ test'),
        make_email(6, subject="Weekly status", body_text="The PROJECT is on track"),
    ]
    for mail in mails:
        storage.save_email(account.id, mail)
    return account


def subjects(rows):
    return sorted(r.subject for r in rows)


def test_finds_by_sender_subject_and_body(storage, seeded):
    assert subjects(storage.search(seeded.id, "anna@uni.dk")) == ["Project meeting"]
    assert subjects(storage.search(seeded.id, "Anna Jensen")) == ["Project meeting"]
    assert subjects(storage.search(seeded.id, "project")) == ["Project meeting", "Weekly status"]  # case-insensitive
    assert subjects(storage.search(seeded.id, "on track")) == ["Weekly status"]


def test_no_match_returns_empty(storage, seeded):
    assert storage.search(seeded.id, "nothing-matches-this") == []


@pytest.mark.parametrize("keyword, expected", [("%", ["50% discount today"]), ("_", ["file_name.txt attached"])])
def test_like_wildcards_are_literal(storage, seeded, keyword, expected):
    assert subjects(storage.search(seeded.id, keyword)) == expected


def test_quotes_and_backslash(storage, seeded):
    assert subjects(storage.search(seeded.id, "O'Brien")) == ["O'Brien's report"]
    assert subjects(storage.search(seeded.id, '"')) == ["O'Brien's report"]
    assert subjects(storage.search(seeded.id, "\\")) == ["O'Brien's report"]


def test_danish_letters(storage, seeded):
    assert subjects(storage.search(seeded.id, "fløde")) == ["Rødgrød med fløde"]
    assert subjects(storage.search(seeded.id, "Ålborg")) == ["Rødgrød med fløde"]


@pytest.mark.parametrize(
    "attack",
    ["' OR 1=1 --", "'; DROP TABLE emails; --", "\" OR \"\"=\"", "1; DELETE FROM emails", "') UNION SELECT * FROM accounts --"],
)
def test_sql_injection_is_harmless(storage, seeded, attack):
    before = storage.count_emails()
    assert storage.search(seeded.id, attack) == []
    assert storage.count_emails() == before
    assert len(storage.list_accounts()) == 1


def test_search_is_scoped_to_account(storage, seeded):
    other = storage.add_account("other@example.com", "microsoft", make_active=False)
    storage.save_email(other.id, make_email(50, subject="Project secret"))
    assert "Project secret" not in subjects(storage.search(seeded.id, "project"))


def test_search_performance_10000_emails(storage, account):
    """NFR: a search over 10,000 cached emails answers well within one second."""
    for i in range(10_000):
        storage.save_email(account.id, make_email(i, subject=f"Mail {i}", body_text=f"text {i} lorem ipsum"))
    started = time.perf_counter()
    rows = storage.search(account.id, "Mail 9999")
    elapsed = time.perf_counter() - started
    assert [r.subject for r in rows] == ["Mail 9999"]
    assert elapsed < 1.0
