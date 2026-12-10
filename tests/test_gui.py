"""GUI smoke tests with pytest-qt: navigation, delete dialog, composer auto-draft, settings."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMessageBox

from conftest import make_email
from malemail.controllers.auth_controller import LOGGED_IN, NO_SESSION, AuthController
from malemail.controllers.calendar_controller import CalendarController
from malemail.controllers.mail_controller import MailController
from malemail.models.auth_session_manager import AuthSessionManager
from malemail.models.calendar_service import CalendarService
from malemail.models.errors import NetworkError
from malemail.models.inbound_sync_service import InboundSyncService
from malemail.models.outbound_mime_service import OutboundMimeService
from malemail.models.spam_filter import SpamFilterEngine
from malemail.views.widgets import ThemeManager


def offline(*_a, **_k):
    raise NetworkError("No connection to the mail server.")


class Provider:
    def get_access_token(self, token, purpose):
        return "t", token


@pytest.fixture
def window(qtbot, storage, token_store):
    from malemail.views.main_window import MainWindow

    manager = AuthSessionManager(storage, token_store, {"google": Provider(), "microsoft": Provider()})
    inbound = InboundSyncService(storage, manager, SpamFilterEngine(), imap_factory=offline)
    outbound = OutboundMimeService(storage, manager)
    auth = AuthController(manager, storage)
    mail = MailController(storage, inbound, outbound)
    cal = CalendarController(CalendarService(storage, manager, http_get=offline), outbound)
    win = MainWindow(storage, auth, mail, cal, ThemeManager("dark"))
    qtbot.addWidget(win)
    win.show()
    yield win
    mail.stop()
    for c in (auth, cal):
        c.wait_all()


def log_in(qtbot, window, storage, token_store):
    account = storage.add_account("me@example.com", "google", "Me")
    token_store.save(account.email, "google", "token")
    storage.save_email(account.id, make_email(1, subject="Hello there"))
    window._auth._set_accounts(storage.list_accounts())
    qtbot.waitUntil(lambda: window.mail_view._model.rowCount() == 1, timeout=5000)
    return account


def test_starts_on_login_page(window):
    assert window._auth.state == NO_SESSION
    assert window._root.currentWidget() is window.login_view


def test_login_shows_inbox_and_navigation(qtbot, window, storage, token_store):
    log_in(qtbot, window, storage, token_store)
    assert window._auth.state == LOGGED_IN
    assert window._root.currentWidget() is window._app_page
    for key, page in (("calendar", window.calendar_view), ("account", window.account_view),
                      ("settings", window.settings_view), ("trash", window.mail_view)):
        window.navigate(key)
        assert window._content.currentWidget() is page


def test_open_and_delete_asks_every_time(qtbot, window, storage, token_store, monkeypatch):
    log_in(qtbot, window, storage, token_store)
    window.mail_view._list.setCurrentIndex(window.mail_view._model.index(0))
    qtbot.waitUntil(lambda: window.mail_view.viewer.current() is not None, timeout=5000)
    email = window.mail_view.viewer.current()
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: asked.append(self.text()) or 0)
    window._confirm_delete(email)
    assert asked  # a dialog was shown; nothing clicked -> nothing deleted
    assert window.mail_view._model.rowCount() == 1


def test_leaving_composer_saves_draft(qtbot, window, storage, token_store):
    account = log_in(qtbot, window, storage, token_store)
    window.compose_new()
    window.composer.to_field.set_addresses(["a@example.com"])
    window.composer.subject.setText("Unfinished")
    window.navigate("inbox")
    qtbot.waitUntil(lambda: bool(storage.list_emails(account.id, "drafts")), timeout=5000)
    assert storage.list_emails(account.id, "drafts")[0].subject == "Unfinished"


def test_settings_persist(qtbot, window, storage, token_store):
    log_in(qtbot, window, storage, token_store)
    window._set_theme("light")
    assert storage.get_setting("theme") == "light"
    window.settings_view.blacklist_add.emit("casino")
    assert storage.get_blacklist() == ["casino"]
    window.settings_view.signature.setPlainText("Best regards")
    window.settings_view._save_signature()
    assert storage.get_setting("signature:me@example.com") == "Best regards"
    window.compose_new()
    assert "Best regards" in window.composer.editor.toPlainText()


def test_signature_is_per_account(qtbot, window, storage, token_store):
    first = log_in(qtbot, window, storage, token_store)
    window.settings_view.signature.setPlainText("Sig one")
    window.settings_view._save_signature()

    second = storage.add_account("two@example.com", "google", "Two", make_active=True)
    token_store.save(second.email, "google", "token")
    window._auth._set_accounts(storage.list_accounts())
    qtbot.waitUntil(lambda: window._mail.account is not None and window._mail.account.id == second.id, timeout=5000)
    assert window.settings_view.signature.toPlainText() == ""
    window.compose_new()
    assert "Sig one" not in window.composer.editor.toPlainText()
    window.settings_view.signature.setPlainText("Sig two")
    window.settings_view._save_signature()

    assert storage.get_setting(f"signature:{first.email}") == "Sig one"
    assert storage.get_setting("signature:two@example.com") == "Sig two"


def test_signature_shows_not_saved_until_saved(qtbot, window, storage, token_store):
    log_in(qtbot, window, storage, token_store)
    window.navigate("settings")
    view = window.settings_view
    view.signature.setPlainText("Best")
    view._save_signature()
    assert view._sig_saved.text() == "Saved ✓"
    view.signature.setPlainText("Best regards")
    assert view._sig_saved.text() == "Not saved"
    view.signature.setPlainText("Best")  # back to the saved text
    assert view._sig_saved.text() == ""
    view.signature.setPlainText("Kind regards")
    view._save_signature()
    assert view._sig_saved.text() == "Saved ✓"


def _compose(window, subject):
    window.compose_new()
    window.composer.to_field.set_addresses(["a@example.com"])
    window.composer.subject.setText(subject)


def test_send_closes_composer_and_reports_in_activity_box(qtbot, window, storage, token_store, monkeypatch):
    log_in(qtbot, window, storage, token_store)
    window._mail._set_offline(False)
    calls = []
    monkeypatch.setattr(window._mail._outbound, "send", lambda account, outgoing: calls.append(outgoing) or object())
    _compose(window, "Hello Bob")
    window.composer._on_send()
    # closed at once: a second click cannot send the mail again
    assert window._content.currentWidget() is window.mail_view
    assert window.composer.subject.text() == ""
    item = window.activity.items[-1]
    assert "Sending" in item.title.text()
    qtbot.waitUntil(lambda: item.state == "done", timeout=5000)
    assert item.title.text() == "Sent “Hello Bob”" and len(calls) == 1


def test_failed_send_can_be_reopened(qtbot, window, storage, token_store, monkeypatch):
    from malemail.models.errors import MaleMailError

    log_in(qtbot, window, storage, token_store)
    window._mail._set_offline(False)

    def boom(account, outgoing):
        raise MaleMailError("The mail server refused the email.")

    monkeypatch.setattr(window._mail._outbound, "send", boom)
    _compose(window, "Important")
    window.composer._on_send()
    item = window.activity.items[-1]
    qtbot.waitUntil(lambda: item.state == "failed", timeout=5000)
    assert "was not sent" in item.title.text() and "refused" in item.detail.text()
    from PySide6.QtWidgets import QPushButton

    retry = [b for b in item.findChildren(QPushButton) if b.text() == "Open and try again"]
    assert retry
    retry[0].click()  # the email goes back into the composer
    assert window._content.currentWidget() is window.composer
    assert window.composer.to_field.addresses() == ["a@example.com"]
    assert window.composer.subject.text() == "Important"


def test_calendar_invite_reports_when_sent(qtbot, window, storage, token_store):
    from datetime import datetime

    from malemail.models.entities import CalendarEvent

    log_in(qtbot, window, storage, token_store)
    window._calendar.set_accounts(storage.list_accounts(), window._mail.account)
    window._calendar._service._send = lambda method, url, headers, params, body: {"id": "g9"}
    event = CalendarEvent("Train", datetime(2026, 12, 9, 10), datetime(2026, 12, 9, 11))
    window.calendar_view.add_event_requested.emit(event, ["guest@example.com"])
    item = window.activity.items[-1]
    assert "Sending invitation" in item.title.text()
    qtbot.waitUntil(lambda: item.state == "done", timeout=5000)
    assert "Invitation sent" in item.title.text()
    assert "Google has sent it to guest@example.com" in item.detail.text()


def test_calendar_shows_accounts_with_colours_and_filters(qtbot, window, storage, token_store):
    from datetime import datetime

    from malemail.models.entities import CalendarEvent

    first = log_in(qtbot, window, storage, token_store)
    second = storage.add_account("work@example.com", "microsoft", "Work")
    token_store.save(second.email, "microsoft", "token")
    window._auth._set_accounts(storage.list_accounts())
    view = window.calendar_view
    a = CalendarEvent("Mine", datetime(2026, 12, 9, 9), datetime(2026, 12, 9, 10), account_id=first.id, id=1)
    b = CalendarEvent("Work", datetime(2026, 12, 9, 11), datetime(2026, 12, 9, 12), account_id=second.id, id=2)
    view.set_events([a, b])

    assert view.color_of(a) != view.color_of(b)  # automatic colour per account
    assert set(view._chips) == {first.email, second.email}
    assert [e.title for e in view.visible_events()] == ["Mine", "Work"]  # all calendars together

    view._chips[second.email].setChecked(False)  # switch the work calendar off
    assert [e.title for e in view.visible_events()] == ["Mine"]
    assert storage.get_setting("calendar_hidden") == second.email  # remembered

    view._show_all()
    assert len(view.visible_events()) == 2


def test_calendar_with_20_accounts_stays_narrow_and_colourful(qtbot):
    from PySide6.QtCore import Qt

    from malemail.models.entities import Account
    from malemail.views.calendar_view import CalendarView

    view = CalendarView()
    qtbot.addWidget(view)
    narrow = view.minimumSizeHint().width()
    accounts = [Account(i, f"person{i}@example.com", "google") for i in range(1, 21)]
    view.set_accounts(accounts, accounts[0])

    assert view.minimumSizeHint().width() <= narrow + 50  # a dropdown instead of 20 buttons
    assert view._dropdown is not None and view._dropdown.text() == "All calendars"
    assert len({view.account_color(a.id) for a in accounts}) == 20  # every account its own colour

    hidden = []
    view.hidden_changed.connect(hidden.append)
    view._calendar_list.item(2).setCheckState(Qt.CheckState.Unchecked)
    assert view._dropdown.text() == "Calendars (19 of 20)"
    assert hidden[-1] == ["person3@example.com"]
    view._set_all(False)
    assert view._dropdown.text() == "Calendars (0 of 20)"
    view._set_all(True)
    assert view._dropdown.text() == "All calendars"


def test_refresh_button_shows_progress_and_result(qtbot, window, storage, token_store):
    log_in(qtbot, window, storage, token_store)
    qtbot.waitUntil(lambda: not window._mail._syncing, timeout=5000)
    messages = []
    window._mail.error.connect(messages.append)
    window.mail_view.set_refreshing(True)
    assert window.mail_view.refresh_action.text() == "Refreshing …"
    assert not window.mail_view.refresh_action.isEnabled()
    window.mail_view.set_refreshing(False)
    window.mail_view.refresh_action.click()  # the fake server is offline
    qtbot.waitUntil(lambda: bool(messages), timeout=5000)
    assert "Could not refresh" in messages[0]
    assert window.mail_view.refresh_action.text() == "Refresh" and window.mail_view.refresh_action.isEnabled()


def test_drafts_toolbar_only_offers_edit_and_delete(qtbot, window, storage, token_store):
    log_in(qtbot, window, storage, token_store)
    window.navigate("drafts")
    visible = [k for k, a in window.mail_view.actions.items() if not a.isHidden()]
    assert visible == ["edit", "delete"]
    window.navigate("inbox")
    visible = [k for k, a in window.mail_view.actions.items() if not a.isHidden()]
    assert "edit" not in visible and {"reply", "forward", "delete"} <= set(visible)


def test_google_events_can_be_deleted_from_the_calendar(qtbot, window, storage, token_store, monkeypatch):
    from datetime import datetime

    from malemail.models.entities import CalendarEvent

    account = log_in(qtbot, window, storage, token_store)
    event = CalendarEvent("Invite", datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11),
                          source="google", external_id="g1", account_id=account.id)
    storage.add_event(event)
    deleted = []
    window._calendar._service._send = lambda method, url, *a: deleted.append((method, url))
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    window.calendar_view._confirm_delete(event)
    qtbot.waitUntil(lambda: storage.get_event(event.id) is None, timeout=5000)
    assert "Google Calendar" in asked[0]
    assert deleted and deleted[0][0] == "DELETE" and deleted[0][1].endswith("/g1")


def test_delete_draft_from_drafts_folder_and_composer(qtbot, window, storage, token_store, monkeypatch):
    account = log_in(qtbot, window, storage, token_store)
    for subject in ("Draft one", "Draft two"):
        window.compose_new()
        window.composer.subject.setText(subject)
        window.navigate("drafts")
        qtbot.waitUntil(lambda s=subject: s in [r.subject for r in storage.list_emails(account.id, "drafts")], timeout=5000)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    draft = storage.get_email(storage.list_emails(account.id, "drafts")[0].id)
    window._confirm_delete(draft)  # toolbar Delete in the Drafts folder
    qtbot.waitUntil(lambda: len(storage.list_emails(account.id, "drafts")) == 1, timeout=5000)

    remaining = storage.get_email(storage.list_emails(account.id, "drafts")[0].id)
    window._open_draft(remaining)
    assert window.composer._discard.toolTip() == "Delete draft"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    window.composer.discard_requested.emit(window.composer.draft)  # trash icon in the composer
    qtbot.waitUntil(lambda: storage.list_emails(account.id, "drafts") == [], timeout=5000)
    assert window._content.currentWidget() is window.mail_view


def test_email_in_trash_can_be_moved_back_to_inbox(qtbot, window, storage, token_store):
    account = log_in(qtbot, window, storage, token_store)
    storage.save_email(account.id, make_email(2, subject="Deleted by mistake", folder="trash", server_folder="Trash"))
    assert not window.mail_view.actions["restore"].isVisibleTo(window)  # not offered outside Trash
    window.navigate("trash")
    model = window.mail_view._model
    qtbot.waitUntil(
        lambda: model.rowCount() == 1 and model.index(0).data(model.SummaryRole).subject == "Deleted by mistake",
        timeout=5000,
    )
    window.mail_view._list.setCurrentIndex(model.index(0))
    viewer = window.mail_view.viewer
    qtbot.waitUntil(lambda: bool(viewer.current() is not None and viewer.current().folder == "trash"), timeout=5000)
    restore = window.mail_view.actions["restore"]
    assert restore.isVisibleTo(window) and restore.isEnabled()
    restore.click()
    qtbot.waitUntil(lambda: not storage.list_emails(account.id, "trash"), timeout=5000)
    assert "Deleted by mistake" in [r.subject for r in storage.list_emails(account.id, "inbox")]
    # The test server is offline, so the move is queued for the next sync.
    ops = storage.list_pending_ops(account.id)
    assert [(op, p["target_role"]) for _id, op, p in ops if op == "move"] == [("move", "inbox")]


def test_send_while_offline_is_reported_in_activity_box(qtbot, window, storage, token_store):
    log_in(qtbot, window, storage, token_store)
    window._mail._set_offline(True)
    _compose(window, "Offline mail")
    window.composer._on_send()
    item = window.activity.items[-1]
    assert item.state == "failed"
    assert "“Offline mail” was not sent" in item.title.text()
    assert "No internet connection" in item.detail.text()
    assert window._content.currentWidget() is window.composer  # nothing written is lost
    assert window.composer.subject.text() == "Offline mail"


def test_connection_lost_while_sending_is_reported_in_activity_box(qtbot, window, storage, token_store, monkeypatch):
    from malemail.models.outbound_mime_service import CONNECTION_LOST_MESSAGE

    log_in(qtbot, window, storage, token_store)
    window._mail._set_offline(False)

    def lost(account, outgoing):
        raise NetworkError(CONNECTION_LOST_MESSAGE)

    monkeypatch.setattr(window._mail._outbound, "send", lost)
    _compose(window, "Big report")
    window.composer._on_send()
    item = window.activity.items[-1]
    qtbot.waitUntil(lambda: item.state == "failed", timeout=5000)
    assert "“Big report” was not sent" in item.title.text()
    assert "connection was lost" in item.detail.text() and "back online" in item.detail.text()
    assert window._mail.offline  # the app now knows it is offline and retries every 30 s
    from PySide6.QtWidgets import QPushButton

    assert [b for b in item.findChildren(QPushButton) if b.text() == "Open and try again"]
