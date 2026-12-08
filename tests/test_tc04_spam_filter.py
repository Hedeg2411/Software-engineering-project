"""TC-04: spam filter, is_spam = auto_rule(mail) OR contains_blacklisted(mail) (OPT-03)."""

from __future__ import annotations

import pytest

from conftest import make_email
from malemail.models.spam_filter import AUTO_RULE_THRESHOLD, SpamFilterEngine, auto_rule, contains_blacklisted, score

engine = SpamFilterEngine()


def normal_mail(**kw):
    return make_email(1, sender="anna@uni.dk", sender_name="Anna", subject="Meeting tomorrow", body_text="See you at 10.", **kw)


def test_normal_mail_is_not_spam():
    assert not engine.is_spam(normal_mail(), blacklist=["casino"])
    assert score(normal_mail()).points == 0


def test_capital_subject_alone_is_below_threshold():
    mail = normal_mail()
    mail.subject = "MEETING TOMORROW"
    assert score(mail).points == 2 < AUTO_RULE_THRESHOLD
    assert not auto_rule(mail)


def test_combined_signals_reach_threshold():
    mail = normal_mail()
    mail.subject = "FREE OFFER!!!"
    assert score(mail).points == 3
    assert auto_rule(mail)


def test_spam_phrases():
    mail = normal_mail()
    mail.body_text = "Claim your prize now, act now!"
    assert score(mail).points == 4
    assert engine.is_spam(mail)


def test_many_links_and_numeric_sender():
    mail = make_email(2, sender="12345678@spam.biz", sender_name="", subject="Hello", body_text="")
    mail.body_html = " ".join(f"<a href='https://x{i}.biz'>x</a>" for i in range(11))
    s = score(mail)
    assert s.points == 2 and not auto_rule(mail)
    assert any("links" in r for r in s.reasons)


def test_auto_rule_can_be_disabled():
    mail = normal_mail()
    mail.subject = "FREE OFFER!!!"
    assert not engine.is_spam(mail, use_auto_rule=False)


@pytest.mark.parametrize(
    "field, value",
    [("sender", "promo@casino.example"), ("subject", "Best Casino deals"), ("body_text", "visit our CASINO today")],
)
def test_blacklist_matches_sender_subject_body_case_insensitive(field, value):
    mail = normal_mail()
    setattr(mail, field, value)
    assert contains_blacklisted(mail, ["casino"])
    assert engine.is_spam(mail, blacklist=["Casino"], use_auto_rule=False)


def test_blacklist_whole_words_only():
    mail = normal_mail()
    mail.body_text = "We discussed the classification of results"
    assert not contains_blacklisted(mail, ["ass"])


def test_blacklist_danish_letters():
    mail = normal_mail()
    mail.subject = "Billig ØL i dag"
    assert contains_blacklisted(mail, ["øl"])
    mail.subject = "Køleskab tilbud"
    assert not contains_blacklisted(mail, ["øl"])


def test_empty_blacklist_entries_are_ignored():
    assert not contains_blacklisted(normal_mail(), ["", "   "])


def test_blacklist_with_regex_characters():
    mail = normal_mail()
    mail.body_text = "Price: $100 (net)"
    assert contains_blacklisted(mail, ["$100"])
    assert not contains_blacklisted(mail, [".*"])


def test_spam_marked_during_sync_goes_to_spam_view(storage, account):
    mail = make_email(3, subject="YOU HAVE BEEN SELECTED!!!", body_text="claim your prize")
    mail.is_spam_local = engine.is_spam(mail)
    storage.save_email(account.id, mail)
    assert [r.subject for r in storage.list_emails(account.id, "spam")] == [mail.subject]
    assert storage.list_emails(account.id, "inbox") == []
