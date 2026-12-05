"""Application bootstrap: builds the model layer, controllers and the main window."""

from __future__ import annotations

import logging
import logging.handlers
import sys

from malemail import APP_NAME, __version__, config


def _setup_logging() -> None:
    handler = logging.handlers.RotatingFileHandler(
        config.logs_dir() / "malemail.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    # never log access tokens or message bodies from third-party libraries
    for noisy in ("urllib3", "msal", "google", "google_auth_oauthlib", "googleapiclient", "requests_oauthlib", "oauthlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    _setup_logging()
    log = logging.getLogger("malemail")
    log.info("%s %s starting", APP_NAME, __version__)

    from PySide6.QtCore import QLocale, Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWebEngineCore import QWebEngineProfile  # noqa: F401  (must load before QApplication)
    from PySide6.QtWidgets import QApplication

    from malemail.controllers.auth_controller import AuthController
    from malemail.controllers.calendar_controller import CalendarController
    from malemail.controllers.mail_controller import MailController
    from malemail.models.auth_session_manager import AuthSessionManager
    from malemail.models.calendar_service import CalendarService
    from malemail.models.inbound_sync_service import InboundSyncService
    from malemail.models.local_storage import LocalStorage
    from malemail.models.outbound_mime_service import OutboundMimeService
    from malemail.models.spam_filter import SpamFilterEngine
    from malemail.models.token_store import TokenStore
    from malemail.views.main_window import MainWindow
    from malemail.views.widgets import ThemeManager

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    # English UI (mockups) with Danish conventions: Monday first, 24-hour clock
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.Denmark))
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(config.resource_path("logo.ico"))))

    storage = LocalStorage(config.database_path(), config.attachments_dir())
    auth_manager = AuthSessionManager(storage, TokenStore(config.tokens_dir()))
    inbound = InboundSyncService(storage, auth_manager, SpamFilterEngine())
    outbound = OutboundMimeService(storage, auth_manager)
    calendar_service = CalendarService(storage, auth_manager)

    auth = AuthController(auth_manager, storage)
    mail = MailController(storage, inbound, outbound)
    calendar = CalendarController(calendar_service, outbound)
    theme = ThemeManager(storage.get_setting("theme", "dark"))

    window = MainWindow(storage, auth, mail, calendar, theme)
    window.show()
    auth.restore()  # A01.1: skip the login page when a stored session is still valid

    try:
        return app.exec()
    finally:
        storage.close()
        log.info("%s stopped", APP_NAME)


if __name__ == "__main__":
    sys.exit(main())
