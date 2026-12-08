"""Spam Filter Engine (OPT-03, TC-04).

is_spam = auto_rule(mail) OR contains_blacklisted(mail)

* auto_rule: a simple point score built from common spam signals. A mail is
  spam when it reaches AUTO_RULE_THRESHOLD points.
* contains_blacklisted: user-defined keywords, matched as whole words,
  case-insensitive, in sender, subject and body (handles æ, ø, å).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from malemail.models.entities import Email

AUTO_RULE_THRESHOLD = 3

SPAM_PHRASES = (
    "claim your prize",
    "you have been selected",
    "act now",
    "100% free",
    "risk-free",
    "click here to claim",
    "verify your account immediately",
    "urgent action required",
    "free money",
    "double your income",
    "no credit check",
    "earn money fast",
    "limited time offer",
    "congratulations you won",
)

_LINK = re.compile(r"https?://", re.IGNORECASE)
_LETTERS = re.compile(r"[^\W\d_]", re.UNICODE)
_DIGIT_HEAVY_SENDER = re.compile(r"\d{5,}")


@dataclass
class SpamScore:
    points: int
    reasons: list[str]


def score(mail: Email) -> SpamScore:
    points = 0
    reasons: list[str] = []
    subject = mail.subject or ""
    body = (mail.body_text or "").lower()
    text = f"{subject.lower()}\n{body}"

    letters = _LETTERS.findall(subject)
    if len(letters) >= 6 and sum(ch.isupper() for ch in letters) / len(letters) >= 0.8:
        points += 2
        reasons.append("subject in capitals")
    if subject.count("!") >= 3:
        points += 1
        reasons.append("many exclamation marks")
    phrase_hits = [p for p in SPAM_PHRASES if p in text]
    if phrase_hits:
        points += 2 * min(len(phrase_hits), 2)
        reasons.append("spam phrases: " + ", ".join(phrase_hits))
    if len(_LINK.findall(mail.body_text or "") + _LINK.findall(mail.body_html or "")) > 10:
        points += 1
        reasons.append("many links")
    local_part = (mail.sender or "").split("@")[0]
    if not mail.sender_name and _DIGIT_HEAVY_SENDER.search(local_part):
        points += 1
        reasons.append("anonymous numeric sender")
    return SpamScore(points, reasons)


def auto_rule(mail: Email) -> bool:
    return score(mail).points >= AUTO_RULE_THRESHOLD


def contains_blacklisted(mail: Email, blacklist: Iterable[str]) -> bool:
    haystack = "\n".join([mail.sender or "", mail.sender_name or "", mail.subject or "", mail.body_text or ""])
    for keyword in blacklist:
        keyword = keyword.strip()
        if not keyword:
            continue
        pattern = r"(?<!\w)" + re.escape(keyword) + r"(?!\w)"
        if re.search(pattern, haystack, re.IGNORECASE | re.UNICODE):
            return True
    return False


class SpamFilterEngine:
    def is_spam(self, mail: Email, blacklist: Iterable[str] = (), use_auto_rule: bool = True) -> bool:
        if use_auto_rule and auto_rule(mail):
            return True
        return contains_blacklisted(mail, blacklist)
