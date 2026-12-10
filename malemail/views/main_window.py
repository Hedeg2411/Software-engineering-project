"""Main window: login page vs. application, navigation and controller wiring (MVC view layer)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from malemail import APP_NAME, config
from malemail.controllers.auth_controller import AUTHENTICATING, LOGGED_IN, NO_SESSION, AuthController
from malemail.controllers.calendar_controller import CalendarController
from malemail.controllers.mail_controller import MailController
from malemail.models.entities import DRAFTS, TRASH, Account, Attachment, Email, OutgoingEmail
from malemail.models.local_storage import LocalStorage
from malemail.views.account_view import AccountView
from malemail.views.calendar_view import CalendarView
from malemail.views.composer_view import ComposerView, ComposerWindow
from malemail.views.login_view import LoginView
from malemail.views.mail_view import MailView
from malemail.views.settings_view import SettingsView
from malemail.views.sidebar import Sidebar
from malemail.views.theme import Palette, stylesheet
from malemail.views.widgets import ActivityPanel, ThemeManager, Toast

MAIL_VIEWS = ("inbox", "favorites", "sent", "spam", "drafts", "trash")


class MainWindow(QMainWindow):
    def __init__(
        self,
        storage: LocalStorage,
        auth: AuthController,
        mail: MailController,
        calendar: CalendarController,
        theme: ThemeManager,
    ):
        super().__init__()
        self._storage = storage
        self._auth = auth
        self._mail = mail
        self._calendar = calendar
        self._theme = theme
        self._page = "inbox"
        self._mail_page = "inbox"
        self._popouts: list[ComposerWindow] = []
        self._unsent: list = []  # (ActivityItem, OutgoingEmail) still sending or failed
        self._calendar_synced = False

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(config.resource_path("logo.ico"))))
        self.resize(1280, 800)
        self.setMinimumSize(980, 620)

        self._root = QStackedWidget()
        self._root.setObjectName("AppRoot")
        self.setCentralWidget(self._root)

        self.login_view = LoginView()
        self.pre_login_settings = SettingsView()
        self.pre_login_settings.set_logged_in(False)

        app_page = QWidget()
        app_page.setObjectName("AppRoot")
        app_page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(app_page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.sidebar = Sidebar()
        row.addWidget(self.sidebar)
        self._content = QStackedWidget()
        row.addWidget(self._content, 1)
        self.mail_view = MailView()
        self.calendar_view = CalendarView()
        self.composer = ComposerView()
        self.composer.set_validator(MailController.validate_attachment)
        self.account_view = AccountView()
        self.settings_view = SettingsView()
        self.settings_view.set_logged_in(True)
        self._pages = {
            "mail": self.mail_view,
            "calendar": self.calendar_view,
            "compose": self.composer,
            "account": self.account_view,
            "settings": self.settings_view,
        }
        for widget in self._pages.values():
            self._content.addWidget(widget)

        for widget in (self.login_view, app_page, self.pre_login_settings):
            self._root.addWidget(widget)
        self._app_page = app_page
        self.toast = Toast(self)
        self.activity = ActivityPanel(self)

        self._connect()
        self._shortcuts()
        self._load_settings()
        self._apply_theme(theme.palette)
        self._on_state(auth.state)

    # ------------------------------------------------------------ wiring
    def _connect(self) -> None:
        auth, mail, cal = self._auth, self._mail, self._calendar
        for controller in (auth, mail, cal):
            controller.error.connect(lambda text: self.toast.show_message(text, "error"))
        mail.info.connect(self.toast.show_message)
        cal.info.connect(self.toast.show_message)
        auth.notice.connect(self.toast.show_message)

        # authentication
        self.login_view.login_requested.connect(auth.login)
        self.login_view.settings_requested.connect(lambda: self._root.setCurrentWidget(self.pre_login_settings))
        self.login_view.back_requested.connect(lambda: self._root.setCurrentWidget(self._app_page))
        self.pre_login_settings.back_requested.connect(lambda: self._root.setCurrentWidget(self.login_view))
        auth.state_changed.connect(self._on_state)
        auth.busy_changed.connect(self._on_auth_busy)
        auth.accounts_changed.connect(self._on_accounts)
        auth.active_account_changed.connect(self._on_active_account)
        auth.offline_detected.connect(mail.mark_offline)

        # navigation
        self.sidebar.navigate.connect(self.navigate)
        self.sidebar.compose_requested.connect(self.compose_new)

        # mail
        mail.emails_loaded.connect(self._on_emails_loaded)
        mail.email_opened.connect(self.mail_view.show_email)
        mail.email_updated.connect(self.mail_view.update_email)
        mail.email_removed.connect(self.mail_view.remove_email)
        mail.sync_running.connect(self.sidebar.set_syncing)
        mail.sync_running.connect(self.mail_view.set_refreshing)
        self.mail_view.refresh_requested.connect(mail.refresh)
        mail.offline_changed.connect(self.sidebar.set_offline)
        mail.busy_changed.connect(self._on_mail_busy)
        mail.email_sent.connect(self._on_sent)
        mail.session_expired.connect(self._on_session_expired)
        self.mail_view.search_changed.connect(mail.search)
        self.mail_view.email_selected.connect(mail.open_email)
        self.mail_view.reply_requested.connect(lambda e: self._reply(e, False))
        self.mail_view.reply_all_requested.connect(lambda e: self._reply(e, True))
        self.mail_view.forward_requested.connect(self._forward)
        self.mail_view.favorite_requested.connect(mail.toggle_favorite)
        self.mail_view.read_toggle_requested.connect(lambda e: mail.set_read(e, not e.is_read))
        self.mail_view.delete_requested.connect(self._confirm_delete)
        self.mail_view.restore_requested.connect(self._mail.restore)
        self.mail_view.draft_open_requested.connect(self._open_draft)
        viewer = self.mail_view.viewer
        viewer.attachment_open.connect(self._open_attachment)
        viewer.attachment_save.connect(self._save_attachment)
        viewer.attachment_to_calendar.connect(lambda att: cal.import_ics(att.path))

        # composer
        self._connect_composer(self.composer)
        self.composer.pop_out_requested.connect(self._pop_out)

        # calendar
        cal.events_loaded.connect(self.calendar_view.set_events)
        self.calendar_view.month_changed.connect(cal.load_month)
        self.calendar_view.add_event_requested.connect(self._add_event)
        self.calendar_view.delete_event_requested.connect(cal.delete_event)
        self.calendar_view.import_requested.connect(cal.import_ics)
        self.calendar_view.sync_requested.connect(cal.refresh)
        cal.sync_running.connect(self.calendar_view.set_refreshing)
        # which calendars are shown is remembered between sessions
        hidden = self._storage.get_setting("calendar_hidden", "")
        self.calendar_view.set_hidden([k for k in hidden.split("\n") if k])
        self.calendar_view.hidden_changed.connect(
            lambda keys: self._storage.set_setting("calendar_hidden", "\n".join(keys))
        )

        # account page
        self.account_view.switch_requested.connect(self._switch_account)
        self.account_view.add_requested.connect(self._add_account)
        self.account_view.logout_requested.connect(self._confirm_logout)
        auth.busy_changed.connect(lambda busy, _msg: self.account_view.set_busy(busy))

        # settings (both instances share the same handlers)
        for view in (self.settings_view, self.pre_login_settings):
            view.theme_changed.connect(self._set_theme)
            view.signature_changed.connect(self._save_signature)
            view.auto_rule_changed.connect(lambda on: self._storage.set_setting("spam_auto_rule", "1" if on else "0"))
            view.blacklist_add.connect(self._blacklist_add)
            view.blacklist_remove.connect(self._blacklist_remove)
        self._theme.changed.connect(self._apply_theme)

    def _connect_composer(self, composer: ComposerView) -> None:
        composer.set_validator(MailController.validate_attachment)
        composer.send_requested.connect(lambda outgoing, c=composer: self._send(c, outgoing))
        composer.discard_requested.connect(lambda draft, c=composer: self._discard(c, draft))

    def _shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.compose_new)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._focus_search)
        QShortcut(QKeySequence("F5"), self, activated=self._refresh_current)

    # ------------------------------------------------------------- theme
    def _load_settings(self) -> None:
        theme = self._storage.get_setting("theme", "dark")
        self._theme.set_theme(theme)
        self._fill_settings(theme)

    def _set_theme(self, key: str) -> None:
        self._storage.set_setting("theme", key)
        self._theme.set_theme(key)
        self._fill_settings(key)

    def _fill_settings(self, theme: str) -> None:
        account = self._mail.account
        for view in (self.settings_view, self.pre_login_settings):
            view.load(
                theme,
                self._signature(),
                self._storage.get_setting("spam_auto_rule", "1") == "1",
                self._storage.get_blacklist(),
                account.email if account else "",
            )

    @staticmethod
    def _signature_key(account: Account) -> str:
        return f"signature:{account.email.lower()}"

    def _save_signature(self, text: str) -> None:
        """Signatures are stored per mail account (one per logged-in account)."""
        account = self._mail.account
        if account is not None:
            self._storage.set_setting(self._signature_key(account), text)

    def _apply_theme(self, p: Palette) -> None:
        QApplication.instance().setStyleSheet(stylesheet(p))
        self.activity.apply_theme(p)
        for view in (
            self.login_view,
            self.sidebar,
            self.mail_view,
            self.calendar_view,
            self.composer,
            self.account_view,
            self.settings_view,
            self.pre_login_settings,
        ):
            view.apply_theme(p)
        for window in self._popouts:
            window.composer.apply_theme(p)

    def _blacklist_add(self, keyword: str) -> None:
        self._storage.add_blacklist_keyword(keyword)
        self._refresh_blacklist()

    def _blacklist_remove(self, keyword: str) -> None:
        self._storage.remove_blacklist_keyword(keyword)
        self._refresh_blacklist()

    def _refresh_blacklist(self) -> None:
        keywords = self._storage.get_blacklist()
        for view in (self.settings_view, self.pre_login_settings):
            view.set_blacklist(keywords)

    # ---------------------------------------------------- authentication
    def _on_state(self, state: str) -> None:
        if state == NO_SESSION:
            self._close_popouts(save=False)
            self.login_view.set_can_go_back(False)
            self.login_view.set_busy(False)
            if self._root.currentWidget() is not self.pre_login_settings:
                self._root.setCurrentWidget(self.login_view)
        elif state == AUTHENTICATING:
            self._root.setCurrentWidget(self.login_view)
        elif state == LOGGED_IN:
            self.login_view.set_busy(False)
            self._root.setCurrentWidget(self._app_page)

    def _on_auth_busy(self, busy: bool, message: str) -> None:
        self.login_view.set_busy(busy, message)

    def _on_accounts(self, accounts: list[Account]) -> None:
        self.account_view.set_accounts(accounts)
        self.calendar_view.set_accounts(accounts, self._auth.active_account())

    def _on_active_account(self, account: Optional[Account]) -> None:
        self._calendar.set_accounts(self._auth.accounts, account)
        self.calendar_view.set_can_invite(account is not None)
        self.calendar_view.set_accounts(self._auth.accounts, account)
        self._calendar_synced = False
        if account is None:
            self._mail.set_account(None)
            self.setWindowTitle(APP_NAME)
            return
        if self._mail.account is None or self._mail.account.id != account.id:
            self.composer.reset()
            self._mail.set_account(account)
            self._show_mail("inbox", load=False)
        self._fill_settings(self._storage.get_setting("theme", "dark"))  # signature of the new account
        self.setWindowTitle(f"{APP_NAME} – {account.email}")

    def _add_account(self) -> None:
        self.login_view.set_can_go_back(True)
        self._root.setCurrentWidget(self.login_view)

    def _switch_account(self, account_id: int) -> None:
        self._autosave_composer()
        self._auth.switch_account(account_id)

    def _confirm_logout(self, account: Account) -> None:
        answer = QMessageBox.question(
            self,
            "Log out",
            f"Log out of {account.email}?\n\nThe login is revoked and the cached emails for this account "
            "are removed from this computer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            if self._mail.account and self._mail.account.id == account.id:
                self.composer.reset()
            self._auth.logout(account)

    def _on_session_expired(self) -> None:
        self.toast.show_message("Your session has expired. Please log in again.", "error")
        self.login_view.set_can_go_back(True)
        self._root.setCurrentWidget(self.login_view)

    # -------------------------------------------------------- navigation
    def navigate(self, key: str) -> None:
        if self._page == "compose" and key != "compose":
            self._autosave_composer()
        if key in MAIL_VIEWS:
            self._show_mail(key)
        elif key == "calendar":
            self._page = key
            self.sidebar.set_active(key)
            self._content.setCurrentWidget(self.calendar_view)
            self._calendar.load_month(*self.calendar_view.current_month())
            if not self._calendar_synced and self._mail.account is not None:
                self._calendar_synced = True
                self._calendar.sync_remote()  # OPT-02: read-only Google / Outlook calendar
        elif key in ("account", "settings"):
            self._page = key
            self.sidebar.set_active(key)
            if key == "settings":
                self._load_settings()
            self._content.setCurrentWidget(self._pages[key])

    def _show_mail(self, view: str, load: bool = True) -> None:
        self._page = self._mail_page = view
        self.sidebar.set_active(view)
        self._content.setCurrentWidget(self.mail_view)
        self.mail_view.set_view(view)
        if load:
            self._mail.open_view(view)

    def _on_emails_loaded(self, view: str, rows: list) -> None:
        self.mail_view.set_emails(view, rows)

    def _add_event(self, event, invitees: list) -> None:
        """Show in the activity box when the event is saved and the invitations have gone out."""
        account = next((a for a in self._auth.accounts if a.id == event.account_id), None) or self._mail.account
        calendar = {"google": "Google Calendar", "microsoft": "Outlook Calendar"}.get(account.provider if account else "")
        if account is not None and len(self._auth.accounts) > 1 and calendar:
            calendar += f" ({account.email})"
        guests = ", ".join(invitees)
        if invitees:
            item = self.activity.add(f"Sending invitation for “{event.title}” …", f"To {guests}")
        else:
            item = self.activity.add(f"Saving “{event.title}” …", f"To {calendar}" if calendar else "")

        def done(saved) -> None:
            where = f"Added to your {calendar}" if saved.source in ("google", "microsoft") else "Saved in MaleMail"
            if invitees:
                sender = calendar.split()[0] if saved.source in ("google", "microsoft") else "MaleMail"
                item.succeed(f"Invitation sent for “{saved.title}”",
                             f"{sender} has sent it to {guests}. {where}.")
            else:
                item.succeed(f"“{saved.title}” saved", where + ".")

        def failed(message: str) -> None:
            what = "invitation" if invitees else "event"
            item.fail(f"The {what} for “{event.title}” was not saved", message)

        self._calendar.add_event(event, invitees, on_done=done, on_failed=failed)

    def _refresh_current(self) -> None:
        if self._page == "calendar":
            self._calendar.refresh()
        else:
            self._mail.refresh()

    def _focus_search(self) -> None:
        if self._page in MAIL_VIEWS:
            self.mail_view.focus_search()

    def _on_mail_busy(self, busy: bool, message: str) -> None:
        if busy and message:
            self.toast.show_message(message)

    # ---------------------------------------------------------- composer
    def _signature(self) -> str:
        account = self._mail.account
        return self._storage.get_setting(self._signature_key(account), "") if account else ""

    def _show_composer(self) -> None:
        self._page = "compose"
        self.sidebar.set_active("compose")
        self._content.setCurrentWidget(self.composer)

    def _prepare_composer(self) -> bool:
        """Before reusing the inline composer, keep what was being written as a draft."""
        if self._mail.account is None:
            self.toast.show_message("Log in to write emails.", "error")
            return False
        if self._page == "compose":
            self._autosave_composer()
        return True

    def compose_new(self) -> None:
        if not self._prepare_composer():
            return
        self.composer.new_message(self._signature())
        self._show_composer()

    def _reply(self, email: Email, reply_all: bool) -> None:
        if not self._prepare_composer():
            return
        self.composer.reply(email, self._mail.account.email, self._signature(), reply_all)
        self._show_composer()

    def _forward(self, email: Email) -> None:
        if not self._prepare_composer():
            return
        self.composer.forward(email, self._signature())
        self._show_composer()

    def _open_draft(self, email: Email) -> None:
        if not self._prepare_composer():
            return
        self.composer.open_draft(email)
        self._show_composer()

    def _autosave_composer(self) -> None:
        """Leaving the composer keeps unsent work as a draft (FR-09, US-3.2)."""
        if self.composer.has_content():
            self._save_draft(self.composer)
        self.composer.reset()

    def _save_draft(self, composer: ComposerView) -> None:
        old = composer.draft
        self._mail.save_draft(composer.to_outgoing())
        if old is not None and old.uid is not None:
            self._mail.delete(old, permanent=True)  # replace the previous server copy

    def _send(self, composer: ComposerView, outgoing: OutgoingEmail) -> None:
        """Close the composer at once (so the mail cannot be sent twice) and follow it in the activity box."""
        recipients = ", ".join(outgoing.to + outgoing.cc + outgoing.bcc)
        subject = outgoing.subject or "(no subject)"
        if self._mail.offline:
            # Already offline: do not try, keep the composer open and say so in the activity box.
            item = self.activity.add(f"Sending “{subject}” …", f"To {recipients}")
            item.fail(
                f"“{subject}” was not sent",
                "No internet connection. The email is still open in the composer – send it again when you are back online.",
            )
            return
        state = composer.get_state()
        old_draft = composer.draft
        item = self.activity.add(f"Sending “{subject}” …", f"To {recipients}")
        self._unsent.append((item, outgoing))

        def sent() -> None:
            self._forget_unsent(item)
            item.succeed(f"Sent “{subject}”", f"To {recipients}")
            if old_draft is not None and old_draft.uid is not None:
                self._mail.delete(old_draft, permanent=True)  # the sent draft is no longer needed

        def failed(message: str) -> None:
            if self._mail.offline:  # the connection was lost: tell the user how to get the email back
                message += " Open it and send it again when you are back online. If you close MaleMail, it is saved in Drafts."
            item.fail(f"“{subject}” was not sent", message, "Open and try again", lambda: self._reopen(state, item))

        self._close_composer(composer)
        self._mail.send(outgoing, on_sent=sent, on_failed=failed)

    def _close_composer(self, composer: ComposerView) -> None:
        composer.reset()
        for window in list(self._popouts):
            if window.composer is composer:
                window.skip_draft = True
                window.close()
                return
        if self._page == "compose":
            self._show_mail(self._mail_page)

    def _forget_unsent(self, item) -> None:
        self._unsent = [(i, o) for i, o in self._unsent if i is not item]

    def _reopen(self, state: dict, item) -> None:
        """A failed email goes back into the composer, so nothing that was written is lost."""
        if not self._prepare_composer():
            return
        self._forget_unsent(item)
        self.composer.load_state(state)
        self._show_composer()

    def _on_sent(self) -> None:
        pass  # progress is shown per email in the activity box (see _send)

    def _discard(self, composer: ComposerView, draft: Optional[Email]) -> None:
        if draft is not None or composer.has_content():
            answer = QMessageBox.question(
                self,
                "Delete draft" if draft is not None else "Discard message",
                "Delete this draft? It cannot be recovered."
                if draft is not None
                else "Discard this message? It will not be saved as a draft.",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Discard:
                return
        if draft is not None:
            if draft.uid is not None:
                self._mail.delete(draft, permanent=True)
            else:
                self._mail.discard_draft(draft.id)
        composer.reset()
        for window in list(self._popouts):
            if window.composer is composer:
                window.skip_draft = True
                window.close()
                return
        self._show_mail(self._mail_page)

    def _pop_out(self) -> None:
        composer = ComposerView(popped_out=True)
        composer.apply_theme(self._theme.palette)
        composer.load_state(self.composer.get_state())
        self._connect_composer(composer)
        window = ComposerWindow(composer)
        window.setWindowIcon(self.windowIcon())
        window.closing.connect(self._on_popout_closing)
        self._popouts.append(window)
        self.composer.reset()
        self._show_mail(self._mail_page)
        window.show()

    def _on_popout_closing(self, window: ComposerWindow) -> None:
        if window in self._popouts:
            self._popouts.remove(window)
        if not window.skip_draft and window.composer.has_content() and self._mail.account is not None:
            self._save_draft(window.composer)

    def _close_popouts(self, save: bool) -> None:
        for window in list(self._popouts):
            window.skip_draft = not save
            window.close()

    # ------------------------------------------------------------ delete
    def _confirm_delete(self, email: Email) -> None:
        """Delete asks every time: move to Trash or delete permanently (FR-12)."""
        if email.folder == DRAFTS:
            self._confirm_delete_draft(email)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Delete email")
        box.setIcon(QMessageBox.Icon.Question)
        subject = email.subject or "(no subject)"
        box.setText(f"What do you want to do with “{subject}”?")
        trash = None
        if email.folder != TRASH:
            trash = box.addButton("Move to Trash", QMessageBox.ButtonRole.AcceptRole)
        permanent = box.addButton("Delete permanently", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(trash or permanent)
        box.exec()
        clicked = box.clickedButton()
        if clicked is trash and trash is not None:
            self._mail.delete(email, permanent=False)
        elif clicked is permanent:
            if trash is None or QMessageBox.warning(
                self,
                "Delete permanently",
                "The email will be deleted permanently and cannot be recovered. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) == QMessageBox.StandardButton.Yes:
                self._mail.delete(email, permanent=True)

    def _confirm_delete_draft(self, email: Email) -> None:
        """A draft is deleted for good (locally and on the server); it is not moved to Trash."""
        subject = email.subject or "(no subject)"
        answer = QMessageBox.question(
            self,
            "Delete draft",
            f"Delete the draft “{subject}”? It cannot be recovered.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.composer.draft is not None and self.composer.draft.id == email.id:
            self.composer.reset()  # the draft was open in the composer
        self._mail.delete(email, permanent=True)

    # ------------------------------------------------------- attachments
    def _open_attachment(self, att: Attachment) -> None:
        if att.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(att.path))

    def _save_attachment(self, att: Attachment) -> None:
        target, _ = QFileDialog.getSaveFileName(self, "Save attachment", att.filename)
        if target and att.path:
            self._mail.save_attachment(att, target)

    # ----------------------------------------------------------- closing
    def closeEvent(self, event) -> None:
        if self._page == "compose" and self.composer.has_content() and self._mail.account is not None:
            self._save_draft(self.composer)
        if self._mail.account is not None:
            for item, outgoing in self._unsent:
                if item.state == "failed":
                    self._mail.save_draft(outgoing)  # keep emails that could not be sent
        self._close_popouts(save=True)
        self._mail.stop()
        for controller in (self._auth, self._calendar):
            controller.wait_all()
        super().closeEvent(event)
