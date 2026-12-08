"""TC-02: session lifecycle S0 (no session) -> S1 (authenticating) -> S2 (logged in) (FR-01..03, UC-01).

The OAuth providers are mocked so no browser or network is used.
"""

from __future__ import annotations

import json

import pytest

from malemail.controllers.auth_controller import AUTHENTICATING, LOGGED_IN, NO_SESSION, AuthController
from malemail.models.auth_session_manager import AuthSessionManager, LoginResult
from malemail.models.errors import AuthDeniedError, AuthExpiredError, NetworkError


class FakeProvider:
    name = "google"

    def __init__(self, email="me@example.com"):
        self.email = email
        self.login_error: Exception | None = None
        self.token_error: Exception | None = None
        self.revoke_error: Exception | None = None
        self.revoked: list[str] = []
        self.logins = 0

    def interactive_login(self) -> LoginResult:
        self.logins += 1
        if self.login_error:
            raise self.login_error
        return LoginResult(self.email, "Me", json.dumps({"refresh_token": "r-" + self.email}))

    def get_access_token(self, token_data: str, purpose: str):
        if self.token_error:
            raise self.token_error
        return "access-token", token_data

    def revoke(self, token_data: str) -> None:
        if self.revoke_error:
            raise self.revoke_error
        self.revoked.append(token_data)


@pytest.fixture
def provider():
    return FakeProvider()


@pytest.fixture
def manager(storage, token_store, provider):
    return AuthSessionManager(storage, token_store, {"google": provider, "microsoft": FakeProvider("o@example.com")})


@pytest.fixture
def controller(manager, storage, qtbot):
    ctrl = AuthController(manager, storage)
    yield ctrl
    ctrl.wait_all()


def login(qtbot, controller, provider_name="google"):
    with qtbot.waitSignal(controller.busy_changed, check_params_cb=lambda busy, _m: not busy, timeout=5000):
        controller.login(provider_name)


def test_initial_state_is_no_session(controller):
    assert controller.state == NO_SESSION


def test_successful_login_goes_s0_s1_s2(qtbot, controller, token_store, provider):
    states = []
    controller.state_changed.connect(states.append)
    login(qtbot, controller)
    assert states == [AUTHENTICATING, LOGGED_IN]
    assert controller.active_account().email == provider.email
    # the token is stored encrypted, never as plain text
    raw = token_store.path_for(provider.email).read_bytes()
    assert b"refresh_token" not in raw


def test_denied_login_returns_to_s0_with_message(qtbot, controller, provider):
    provider.login_error = AuthDeniedError("Login was cancelled.")
    errors = []
    controller.error.connect(errors.append)
    login(qtbot, controller)
    assert controller.state == NO_SESSION
    assert errors == ["Login was cancelled."]
    provider.login_error = None  # E01.1: the user can retry
    login(qtbot, controller)
    assert controller.state == LOGGED_IN


def test_network_error_during_login(qtbot, controller, provider):
    provider.login_error = NetworkError("No connection.")
    login(qtbot, controller)
    assert controller.state == NO_SESSION


def test_second_login_while_authenticating_is_ignored(qtbot, controller, provider):
    controller.login("google")
    controller.login("google")
    qtbot.waitUntil(lambda: controller.state == LOGGED_IN, timeout=5000)
    controller.wait_all()
    assert provider.logins == 1


def test_restore_valid_session_skips_login(qtbot, manager, storage, token_store, provider):
    manager.login("google")
    fresh = AuthController(manager, storage)
    with qtbot.waitSignal(fresh.state_changed, timeout=5000) as blocker:
        fresh.restore()
    assert blocker.args == [LOGGED_IN]
    fresh.wait_all()


def test_restore_expired_session_shows_login_with_notice(qtbot, manager, storage, token_store, provider):
    manager.login("google")
    provider.token_error = AuthExpiredError("expired")
    fresh = AuthController(manager, storage)
    notices = []
    fresh.notice.connect(notices.append)
    with qtbot.waitSignal(fresh.accounts_changed, timeout=5000):
        fresh.restore()
    fresh.wait_all()
    assert fresh.state == NO_SESSION
    assert notices and "expired" in notices[0]
    assert token_store.load(provider.email) is None
    assert storage.list_accounts() == []


def test_restore_offline_keeps_session(qtbot, manager, storage, provider):
    manager.login("google")
    provider.token_error = NetworkError("offline")
    fresh = AuthController(manager, storage)
    with qtbot.waitSignal(fresh.offline_detected, timeout=5000):
        fresh.restore()
    fresh.wait_all()
    assert fresh.state == LOGGED_IN  # NFR-07: cached mail stays available


def test_logout_revokes_and_returns_to_s0(qtbot, controller, token_store, storage, provider):
    login(qtbot, controller)
    with qtbot.waitSignal(controller.state_changed, timeout=5000) as blocker:
        controller.logout()
    assert blocker.args == [NO_SESSION]
    assert provider.revoked
    assert token_store.load(provider.email) is None
    assert storage.list_accounts() == []


def test_logout_offline_still_clears_local_session(qtbot, controller, token_store, provider):
    login(qtbot, controller)
    provider.revoke_error = NetworkError("offline")
    notices = []
    controller.notice.connect(notices.append)
    with qtbot.waitSignal(controller.state_changed, timeout=5000):
        controller.logout()
    assert controller.state == NO_SESSION
    assert token_store.load(provider.email) is None
    assert notices


def test_logout_without_session_is_ignored(qtbot, controller, provider):
    """TC-02 #8: invalid transition S0 -> logout does nothing."""
    states = []
    controller.state_changed.connect(states.append)
    controller.logout()
    controller.wait_all()
    assert states == [] and controller.state == NO_SESSION
    assert provider.revoked == []


def test_multi_account_switch_and_logout_keeps_other(qtbot, controller, storage):
    login(qtbot, controller, "google")
    login(qtbot, controller, "microsoft")
    assert controller.active_account().email == "o@example.com"
    google = next(a for a in controller.accounts if a.provider == "google")
    controller.switch_account(google.id)
    assert controller.active_account().email == "me@example.com"
    with qtbot.waitSignal(controller.accounts_changed, timeout=5000):
        controller.logout(google)
    assert controller.state == LOGGED_IN
    assert [a.email for a in controller.accounts] == ["o@example.com"]
    assert controller.active_account().is_active
