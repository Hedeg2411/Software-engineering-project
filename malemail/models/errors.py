"""Domain errors. Controllers turn these into user-friendly notices (NFR-08)."""


class MaleMailError(Exception):
    """Base class. ``user_message`` is safe to show in the UI."""

    def __init__(self, user_message: str, detail: str = ""):
        super().__init__(detail or user_message)
        self.user_message = user_message
        self.detail = detail


class ConfigError(MaleMailError):
    """OAuth client configuration (credentials.json / client ID) is missing or invalid."""


class AuthDeniedError(MaleMailError):
    """The provider denied access during login (UC-01 E01.1)."""


class AuthExpiredError(MaleMailError):
    """The stored refresh token is expired or revoked; the user must log in again."""


class NetworkError(MaleMailError):
    """No connection to the provider or mail server (NFR-07)."""


class AttachmentTooLargeError(MaleMailError):
    """Attachments exceed the 25 MB limit (UC-02 E02.1)."""


class IcsParseError(MaleMailError):
    """A .ics file could not be parsed."""
