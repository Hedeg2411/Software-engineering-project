"""AuthController: login/logout/session restore and the active account (UC-01, TC-02).

Session states (TC-02):
    S0 NO_SESSION      - login page
    S1 AUTHENTICATING  - browser login in progress
    S2 LOGGED_IN       - main page
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal

from malemail.controllers.worker import BaseController, friendly_message
from malemail.models.auth_session_manager import AuthSessionManager, RestoreResult
from malemail.models.entities import Account
from malemail.models.local_storage import LocalStorage

NO_SESSION = "S0"
AUTHENTICATING = "S1"
LOGGED_IN = "S2"


class AuthController(BaseController):
    state_changed = Signal(str)
    accounts_changed = Signal(list)
    active_account_changed = Signal(object)  # Account | None
    notice = Signal(str)  # informational message (e.g. session expired, offline)
    offline_detected = Signal()

    def __init__(self, auth: AuthSessionManager, storage: LocalStorage, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._auth = auth
        self._storage = storage
        self._state = NO_SESSION
        self._accounts: list[Account] = []
        self._state_before_login = NO_SESSION

    # ---------------------------------------------------------------- state
    @property
    def state(self) -> str:
        return self._state

    @property
    def accounts(self) -> list[Account]:
        return list(self._accounts)

    def active_account(self) -> Optional[Account]:
        for account in self._accounts:
            if account.is_active:
                return account
        return self._accounts[0] if self._accounts else None

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.state_changed.emit(state)

    def _set_accounts(self, accounts: list[Account]) -> None:
        self._accounts = accounts
        self.accounts_changed.emit(self.accounts)
        self.active_account_changed.emit(self.active_account())
        self._set_state(LOGGED_IN if accounts else NO_SESSION)

    # ------------------------------------------------------------- restore
    def restore(self) -> None:
        """A01.1: skip the login page when a valid encrypted refresh token exists."""
        self.run_task(self._auth.restore_sessions, on_success=self._on_restored, busy_message="Restoring session …")

    def _on_restored(self, result: RestoreResult) -> None:
        if result.expired:
            self.notice.emit("Your session has expired. Please log in again.")
        if result.offline and result.accounts:
            self.offline_detected.emit()
        self._set_accounts(result.accounts)

    # --------------------------------------------------------------- login
    def login(self, provider: str) -> None:
        if self._state == AUTHENTICATING:
            return
        self._state_before_login = self._state
        self._set_state(AUTHENTICATING)
        self.run_task(
            self._auth.login,
            provider,
            on_success=self._on_login,
            on_error=self._on_login_failed,
            busy_message="Waiting for login in your browser …",
        )

    def _on_login(self, account: Account) -> None:
        self._set_accounts(self._storage.list_accounts())

    def _on_login_failed(self, exc: BaseException) -> None:
        self._set_state(self._state_before_login)
        self.error.emit(friendly_message(exc))  # E01.1: notice + user can retry

    # -------------------------------------------------------------- logout
    def logout(self, account: Optional[Account] = None) -> None:
        if self._state != LOGGED_IN:
            return  # invalid transition: nothing to log out of (TC-02 #8)
        account = account or self.active_account()
        if account is None:
            return
        self.run_task(
            self._auth.logout, account, on_success=self._on_logged_out, busy_message="Logging out …"
        )

    def _on_logged_out(self, revoked: bool) -> None:
        if not revoked:
            self.notice.emit("You are logged out locally. The provider could not be reached to revoke the login.")
        self._set_accounts(self._storage.list_accounts())

    # ------------------------------------------------------------- switch
    def switch_account(self, account_id: int) -> None:
        self._storage.set_active_account(account_id)
        self._set_accounts(self._storage.list_accounts())
