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
    assert storage.get_setting("signature") == "Best regards"
    window.compose_new()
    assert "Best regards" in window.composer.editor.toPlainText()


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
