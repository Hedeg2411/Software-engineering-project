"""Generate test data (Test Plan, test data section).

Creates in tests/data/generated/ (git-ignored):
  * seed.sqlite3   - a database with 10,000 emails for search/performance tests
  * attachments/   - boundary files of 0 B, 25 MB - 1 B, 25 MB and 25 MB + 1 B (sparse files)
  * calendar/      - valid and invalid .ics files

Usage:  python scripts/generate_test_data.py [--emails 10000]
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from malemail.models.entities import Email  # noqa: E402
from malemail.models.local_storage import LocalStorage  # noqa: E402

OUT = ROOT / "tests" / "data" / "generated"
MB = 1024 * 1024
WORDS = "meeting report project exam deadline lunch invoice sprint review budget æble øl ålborg".split()


def make_database(count: int) -> Path:
    path = OUT / "seed.sqlite3"
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    storage = LocalStorage(path, OUT / "seed_attachments")
    account = storage.add_account("test@example.com", "google", "Test User")
    rng = random.Random(42)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    folders = ["inbox"] * 7 + ["sent", "trash", "spam"]
    for i in range(count):
        folder = rng.choice(folders)
        words = " ".join(rng.choice(WORDS) for _ in range(30))
        storage.save_email(
            account.id,
            Email(
                sender=f"user{rng.randint(1, 500)}@example.com",
                sender_name=f"User {i % 500}",
                subject=f"{rng.choice(WORDS).title()} #{i}",
                to=["test@example.com"],
                date=start + timedelta(minutes=i * 7),
                body_text=words,
                folder=folder,
                server_folder=folder.upper(),
                uid=i + 1,
                message_id=f"<gen{i}@example.com>",
                is_read=rng.random() < 0.7,
                is_flagged=rng.random() < 0.05,
            ),
        )
    storage.close()
    return path


def make_attachments() -> None:
    folder = OUT / "attachments"
    folder.mkdir(parents=True, exist_ok=True)
    for name, size in {"empty.bin": 0, "below_25mb.bin": 25 * MB - 1, "exactly_25mb.bin": 25 * MB,
                       "above_25mb.bin": 25 * MB + 1, "small_report.pdf": 1_250_000}.items():
        with open(folder / name, "wb") as fh:
            fh.truncate(size)


def make_calendars() -> None:
    folder = OUT / "calendar"
    folder.mkdir(parents=True, exist_ok=True)
    valid = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//MaleMail tests//EN\r\n"
        "BEGIN:VEVENT\r\nUID:valid-1@test\r\nDTSTART:20261210T090000\r\nDTEND:20261210T100000\r\n"
        "SUMMARY:Exam\r\nLOCATION:Aula\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    (folder / "valid.ics").write_text(valid, encoding="utf-8")
    (folder / "empty.ics").write_text("", encoding="utf-8")
    (folder / "garbage.ics").write_text("this is not a calendar", encoding="utf-8")
    (folder / "no_dtstart.ics").write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:x\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--emails", type=int, default=10_000)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    print("database:", make_database(args.emails))
    make_attachments()
    make_calendars()
    print("done:", OUT)


if __name__ == "__main__":
    main()
