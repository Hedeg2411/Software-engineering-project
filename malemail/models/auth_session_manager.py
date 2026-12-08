"""Auth & Session Manager (FR-01 - FR-04, UC-01).

Wraps google-auth-oauthlib (Google) and msal (Microsoft) behind a common
provider interface so the session logic can be tested with mocks (TC-02).
Only OAuth2 tokens are handled; raw passwords never pass through the app.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol

from malemail import config
from malemail.models.entities import Account
from malemail.models.errors import AuthDeniedError, AuthExpiredError, ConfigError, NetworkError
from malemail.models.local_storage import LocalStorage
from malemail.models.token_store import TokenStore

log = logging.getLogger(__name__)

PURPOSE_MAIL = "mail"
PURPOSE_CALENDAR = "calendar"


@dataclass
class LoginResult:
    email: str
    display_name: str
    token_data: str


class OAuthProvider(Protocol):
    name: str

    def interactive_login(self) -> LoginResult: ...

    def get_access_token(self, token_data: str, purpose: str) -> tuple[str, str]:
        """Return (access_token, possibly updated token_data)."""
        ...

    def revoke(self, token_data: str) -> None: ...


# --------------------------------------------------------------------- Google
class GoogleProvider:
    name = "google"

    def __init__(self, credentials_file: Optional[Path] = None):
        self._credentials_file = credentials_file

    def _secrets_path(self) -> Path:
        path = self._credentials_file or (config.config_dir() / "credentials.json")
        if not path.exists():
            raise ConfigError(
                "Gmail login is not set up yet: credentials.json is missing. See the README.",
                f"missing {path}",
            )
        return path

    def interactive_login(self) -> LoginResult:
        import requests
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(self._secrets_path()), scopes=config.GOOGLE_SCOPES)
        try:
            creds = flow.run_local_server(
                port=0,
                open_browser=True,
                authorization_prompt_message="",
                success_message="You are logged in to MaleMail. You can close this window.",
                timeout_seconds=300,
                prompt="consent",
            )
        except Exception as exc:  # oauthlib raises several types for denied/cancelled logins
            raise AuthDeniedError("Google denied the login. Please try again.", str(exc)) from exc
        if creds is None or not creds.refresh_token:
            raise AuthDeniedError("The login was cancelled. Please try again.")
        try:
            info = requests.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {creds.token}"},
                timeout=15,
            ).json()
        except requests.RequestException as exc:
            raise NetworkError("No connection to Google.", str(exc)) from exc
        email = info.get("email")
        if not email:
            raise AuthDeniedError("Google did not return an email address.")
        return LoginResult(email=email, display_name=info.get("name", ""), token_data=creds.to_json())

    def get_access_token(self, token_data: str, purpose: str) -> tuple[str, str]:
        from google.auth.exceptions import RefreshError, TransportError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        # Refresh with the scopes the user actually granted, so a login made before the
        # scope list grew keeps working for mail (calendar writes then ask for a new login).
        info = json.loads(token_data)
        creds = Credentials.from_authorized_user_info(info, info.get("scopes") or config.GOOGLE_SCOPES)
        if not creds.valid:
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                raise AuthExpiredError("Your Gmail login has expired. Please log in again.", str(exc)) from exc
            except TransportError as exc:
                raise NetworkError("No connection to Google.", str(exc)) from exc
        return creds.token, creds.to_json()

    def revoke(self, token_data: str) -> None:
        import requests

        data = json.loads(token_data)
        token = data.get("refresh_token") or data.get("token")
        if not token:
            return
        try:
            requests.post(
                "https://oauth2.googleapis.com/revoke",
                params={"token": token},
                headers={"content-type": "application/x-www-form-urlencoded"},
                timeout=15,
            )
        except requests.RequestException as exc:
            raise NetworkError("Could not reach Google to revoke the login.", str(exc)) from exc


# ------------------------------------------------------------------ Microsoft
class MicrosoftProvider:
    name = "microsoft"

    def __init__(self, client_file: Optional[Path] = None):
        self._client_file = client_file

    def _client_id(self) -> str:
        path = self._client_file or (config.config_dir() / "microsoft_client.json")
        if not path.exists():
            raise ConfigError(
                "Outlook login is not set up yet: microsoft_client.json is missing. See the README.",
                f"missing {path}",
            )
        try:
            # utf-8-sig: Windows PowerShell 5.1 writes a BOM with "Set-Content -Encoding utf8"
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            client_id = str(data.get("client_id", "")).strip() if isinstance(data, dict) else ""
        except (OSError, ValueError) as exc:
            raise ConfigError(
                'microsoft_client.json could not be read. It must contain { "client_id": "..." }.',
                f"invalid {path}: {exc}",
            ) from exc
        if not client_id:
            raise ConfigError(
                'microsoft_client.json has no "client_id". See the README.',
                f"empty client_id in {path}",
            )
        return client_id

    def _app(self, cache):
        import msal

        return msal.PublicClientApplication(
            self._client_id(), authority=config.MICROSOFT_AUTHORITY, token_cache=cache
        )

    def interactive_login(self) -> LoginResult:
        import msal

        cache = msal.SerializableTokenCache()
        app = self._app(cache)
        try:
            result = app.acquire_token_interactive(
                scopes=config.MICROSOFT_MAIL_SCOPES,
                extra_scopes_to_consent=config.MICROSOFT_CALENDAR_SCOPES,
                prompt="select_account",
                timeout=300,
            )
        except Exception as exc:
            raise AuthDeniedError("Microsoft login failed. Please try again.", str(exc)) from exc
        if not result or "error" in result:
            detail = (result or {}).get("error_description", "")
            raise AuthDeniedError("Microsoft denied the login. Please try again.", detail)
        claims = result.get("id_token_claims", {})
        email = claims.get("preferred_username") or claims.get("email")
        if not email:
            raise AuthDeniedError("Microsoft did not return an email address.")
        token_data = json.dumps({"cache": cache.serialize(), "username": email})
        return LoginResult(email=email, display_name=claims.get("name", ""), token_data=token_data)

    def get_access_token(self, token_data: str, purpose: str) -> tuple[str, str]:
        import msal
        import requests

        data = json.loads(token_data)
        cache = msal.SerializableTokenCache()
        cache.deserialize(data.get("cache"))
        app = self._app(cache)
        accounts = app.get_accounts(username=data.get("username"))
        if not accounts:
            raise AuthExpiredError("Your Outlook login has expired. Please log in again.")
        scopes = config.MICROSOFT_CALENDAR_SCOPES if purpose == PURPOSE_CALENDAR else config.MICROSOFT_MAIL_SCOPES
        try:
            result = app.acquire_token_silent_with_error(scopes, account=accounts[0])
        except requests.RequestException as exc:
            raise NetworkError("No connection to Microsoft.", str(exc)) from exc
        if not result or "error" in result:
            raise AuthExpiredError(
                "Your Outlook login has expired. Please log in again.", (result or {}).get("error_description", "")
            )
        if cache.has_state_changed:
            data["cache"] = cache.serialize()
        return result["access_token"], json.dumps(data)

    def revoke(self, token_data: str) -> None:
        # Microsoft offers no per-token revoke endpoint for public clients; signing the
        # account out of the MSAL cache and deleting the encrypted cache file is the
        # strongest local revocation available.
        import msal

        data = json.loads(token_data)
        cache = msal.SerializableTokenCache()
        cache.deserialize(data.get("cache"))
        try:
            app = self._app(cache)
        except ConfigError:
            return
        for account in app.get_accounts(username=data.get("username")):
            app.remove_account(account)


# -------------------------------------------------------------------- manager
@dataclass
class RestoreResult:
    accounts: list[Account] = field(default_factory=list)
    expired: list[str] = field(default_factory=list)
    offline: bool = False


class AuthSessionManager:
    def __init__(
        self,
        storage: LocalStorage,
        token_store: TokenStore,
        providers: Optional[dict[str, OAuthProvider]] = None,
    ):
        self._storage = storage
        self._tokens = token_store
        self._providers = providers or {"google": GoogleProvider(), "microsoft": MicrosoftProvider()}
        self._lock = threading.Lock()

    def provider(self, name: str) -> OAuthProvider:
        if name not in self._providers:
            raise ConfigError(f"Unknown provider: {name}")
        return self._providers[name]

    # UC-01 basic flow
    def login(self, provider_name: str) -> Account:
        result = self.provider(provider_name).interactive_login()
        self._tokens.save(result.email, provider_name, result.token_data)
        log.info("login succeeded provider=%s", provider_name)
        return self._storage.add_account(result.email, provider_name, result.display_name, make_active=True)

    # UC-01 A01.1 automatic session restore
    def restore_sessions(self) -> RestoreResult:
        outcome = RestoreResult()
        stored = {t["email"]: t for t in self._tokens.all()}
        for account in self._storage.list_accounts():
            if account.email not in stored:
                self._storage.remove_account(account.id)  # stale: no token any more
        for email, entry in stored.items():
            provider = self.provider(entry["provider"])
            try:
                with self._lock:
                    _, updated = provider.get_access_token(entry["token"], PURPOSE_MAIL)
                    if updated != entry["token"]:
                        self._tokens.save(email, entry["provider"], updated)
            except AuthExpiredError:
                log.info("stored session expired for provider=%s", entry["provider"])
                self._tokens.delete(email)
                for account in self._storage.list_accounts():
                    if account.email == email:
                        self._storage.remove_account(account.id)
                outcome.expired.append(email)
                continue
            except NetworkError:
                outcome.offline = True  # keep the session; browse cached mail (NFR-07)
            except ConfigError:
                outcome.offline = True
            self._storage.add_account(email, entry["provider"], make_active=False)
        outcome.accounts = self._storage.list_accounts()
        active = [a for a in outcome.accounts if a.is_active]
        if outcome.accounts and not active:
            self._storage.set_active_account(outcome.accounts[0].id)
            outcome.accounts = self._storage.list_accounts()
        return outcome

    def access_token(self, account: Account, purpose: str = PURPOSE_MAIL) -> str:
        with self._lock:
            entry = self._tokens.load(account.email)
            if not entry:
                raise AuthExpiredError("You are not logged in with this account.")
            token, updated = self.provider(entry["provider"]).get_access_token(entry["token"], purpose)
            if updated != entry["token"]:
                self._tokens.save(account.email, entry["provider"], updated)
            return token

    # UC-01 A01.2 log out
    def logout(self, account: Account) -> bool:
        """Revoke and clear the session. Returns False if the provider could not be reached."""
        revoked = True
        with self._lock:
            entry = self._tokens.load(account.email)
            if entry:
                try:
                    self.provider(entry["provider"]).revoke(entry["token"])
                except NetworkError:
                    revoked = False
                except ConfigError:
                    pass
                self._tokens.delete(account.email)
        self._storage.remove_account(account.id)
        remaining = self._storage.list_accounts()
        if remaining and not any(a.is_active for a in remaining):
            self._storage.set_active_account(remaining[0].id)
        return revoked
