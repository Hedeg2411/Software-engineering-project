@startuml
title Class diagram - MaleMail

' --- Styling (same look as the component diagram) ---
skinparam classAttributeIconSize 0
skinparam linetype ortho
skinparam nodesep 40
skinparam ranksep 60
skinparam defaultFontName "Segoe UI"
skinparam defaultFontSize 11
skinparam packageStyle rectangle
hide empty members

skinparam package {
    BackgroundColor #F8FAFC
    BorderColor #94A3B8
    FontColor #1E293B
}
skinparam class {
    BackgroundColor #EFF6FF
    BorderColor #2563EB
    ArrowColor #334155
}

top to bottom direction

' ===================== View layer =====================
package "View Layer (PySide6)" {
    class MainWindow <<QMainWindow>> {
        - sidebar : Sidebar
        - activity : ActivityPanel
        + navigate(key : str)
        + compose_new()
        - _send(composer, outgoing : OutgoingEmail)
        - _save_signature(text : str)
        - _add_event(event : CalendarEvent, invitees : list)
        + closeEvent(event)
    }
    class LoginView {
        <<signal>> login_requested(provider : str)
    }
    class AccountView {
        <<signal>> switch_requested(account_id : int)
        <<signal>> add_requested()
        <<signal>> logout_requested(account : Account)
        + set_accounts(accounts : list)
    }
    class SettingsView {
        <<signal>> theme_changed(key : str)
        <<signal>> signature_changed(text : str)
        <<signal>> blacklist_add(keyword : str)
        <<signal>> blacklist_remove(keyword : str)
    }
    class Sidebar {
        <<signal>> navigate(key : str)
        <<signal>> compose_requested()
    }
    class MailView {
        <<signal>> search_changed(keyword : str)
        <<signal>> email_selected(email_id : int)
        <<signal>> reply_requested(email)
        <<signal>> delete_requested(email)
        <<signal>> refresh_requested()
        + set_refreshing(running : bool)
    }
    class EmailViewer {
        ' renders the body in a QWebEngineView
        <<signal>> attachment_save(att)
        <<signal>> attachment_to_calendar(att)
        + show_email(email : Email)
    }
    class ComposerView {
        <<signal>> send_requested(outgoing : OutgoingEmail)
        <<signal>> discard_requested(draft)
        + reply(email, me, signature, reply_all)
        + to_outgoing() : OutgoingEmail
    }
    class CalendarView {
        <<signal>> add_event_requested(event, invitees)
        <<signal>> delete_event_requested(event_id : int)
        <<signal>> import_requested(path : str)
        <<signal>> hidden_changed(keys : list)
        + set_events(events : list)
        + set_accounts(accounts, active)
    }
    class ActivityPanel {
        + add(title : str, detail : str) : ActivityItem
    }
}

' ===================== Controller layer =====================
package "Controller Layer" {
    class BaseController <<QObject>> {
        <<signal>> busy_changed(busy : bool, msg : str)
        <<signal>> error(msg : str)
        + run_task(fn, *args, on_success, on_error, busy_message) : int
        + has_running_tasks() : bool
    }
    class Worker <<QThread>> {
        <<signal>> done(task_id : int, ok : bool, payload)
        + run()
    }
    class AuthController {
        <<signal>> state_changed(state : str)
        <<signal>> accounts_changed(accounts : list)
        <<signal>> active_account_changed(account)
        + restore()
        + login(provider : str)
        + logout(account : Account)
        + switch_account(account_id : int)
    }
    class MailController {
        <<signal>> emails_loaded(view : str, rows : list)
        <<signal>> email_opened(email : Email)
        <<signal>> offline_changed(offline : bool)
        - _offline : bool
        - _timer : QTimer
        + {static} validate_attachment(sizes) : AttachmentValidation
        + open_view(view : str, sync : bool)
        + search(keyword : str)
        + refresh()
        + open_email(email_id : int)
        + set_read(email, read : bool)
        + toggle_favorite(email)
        + delete(email, permanent : bool)
        + send(outgoing, on_sent, on_failed) : bool
        + save_draft(outgoing : OutgoingEmail)
    }
    class CalendarController {
        <<signal>> events_loaded(events : list)
        <<signal>> sync_running(running : bool)
        + load_month(year : int, month : int)
        + add_event(event, invitees, on_done, on_failed)
        + delete_event(event_id : int)
        + import_ics(path : str)
        + refresh()
    }
}

' ===================== Model layer =====================
package "Model & Business Logic Layer" {
    class AuthSessionManager {
        - _lock : threading.Lock
        + login(provider_name : str) : Account
        + restore_sessions() : RestoreResult
        + access_token(account, purpose : str) : str
        + logout(account : Account) : bool
    }
    interface OAuthProvider <<Protocol>> {
        + name : str
        + interactive_login() : LoginResult
        + get_access_token(token_data, purpose) : (str, str)
        + revoke(token_data : str)
    }
    class GoogleProvider
    class MicrosoftProvider
    class TokenStore {
        + save(email, provider, token_data)
        + load(email) : dict
        + delete(email)
        + all() : list
    }
    interface Protector <<Protocol>> {
        + protect(data : bytes) : bytes
        + unprotect(data : bytes) : bytes
    }
    class DpapiProtector {
        - _ENTROPY = "MaleMail-token-store-v1"
    }
    class InboundSyncService {
        + sync(account, roles) : SyncReport
        + set_flag(account, email, read, flagged) : bool
        + move_to_trash(account, email) : bool
        + delete_permanently(account, email) : bool
        + save_draft_remote(account, raw : bytes) : bool
        - _with_server(account, op, payload) : bool
        - _replay_pending(imap, account, folders)
    }
    class ImapSession {
        + discover_folders() : dict
        + select(mailbox) : int
        + fetch_messages(uids) : list
        + store_flag(uid, flag, enabled)
        + move(uid, target)
        + append(mailbox, flags, message)
    }
    class SpamFilterEngine {
        + is_spam(mail, blacklist, use_auto_rule) : bool
    }
    class OutboundMimeService {
        + send(account, outgoing) : Email
        + save_draft(account, outgoing) : (Email, bytes)
    }
    class CalendarService {
        + import_ics_file(path) : list
        + add_event(event) : CalendarEvent
        + add_remote_event(account, event, invitees) : CalendarEvent
        + delete_event(event_id) : CalendarEvent
        + sync_account(account) : int
    }
    class LocalStorage {
        - _queue : queue.Queue
        - _thread : Thread (single DB thread, WAL)
        + add_account(...) : Account
        + set_active_account(account_id)
        + save_email(account_id, email) : int
        + list_emails(account_id, view) : list
        + search(account_id, keyword) : list
        + get_email(email_id) : Email
        + get_setting(key) / set_setting(key, value)
        + add_event(event) : int
        + add_pending_op(account_id, op, payload)
        + list_pending_ops(account_id) : list
        + remove_pending_op(op_id)
    }
}

' ===================== Entities =====================
package "Entities (dataclasses)" {
    class Account {
        id : int
        email : str
        provider : str
        is_active : bool
    }
    class Email {
        id : int
        account_id : int
        folder : str
        uid : int
        subject : str
        body_html : str
        is_read : bool
        is_flagged : bool
    }
    class Attachment {
        filename : str
        size : int
        path : str
    }
    class OutgoingEmail {
        to : list[str]
        subject : str
        body_html : str
        attachment_paths : list[str]
        draft_id : int
    }
    class CalendarEvent {
        title : str
        start : datetime
        end : datetime
        source : str
        account_id : int
    }
    class MaleMailError <<Exception>>
    class NetworkError
    class AuthExpiredError
    class AuthDeniedError
}

' ===================== Layout helpers (invisible) =====================
' Two rows of view classes, and the entities placed under the model layer
LoginView -[hidden]down- MailView
AccountView -[hidden]down- ComposerView
SettingsView -[hidden]down- CalendarView
Sidebar -[hidden]down- ActivityPanel
LocalStorage -[hidden]down- Account
DpapiProtector -[hidden]down- Email

' ===================== Relationships =====================
' View composition
MainWindow *-- LoginView
MainWindow *-- Sidebar
MainWindow *-- MailView
MainWindow *-- ComposerView
MainWindow *-- CalendarView
MainWindow *-- AccountView
MainWindow *-- SettingsView
MainWindow *-- ActivityPanel
MailView *-- EmailViewer

' View -> Controller
MainWindow --> AuthController
MainWindow --> MailController
MainWindow --> CalendarController

' Controller inheritance and threading
BaseController <|-- AuthController
BaseController <|-- MailController
BaseController <|-- CalendarController
BaseController ..> Worker : creates

' Controller -> Model
AuthController --> AuthSessionManager
MailController --> InboundSyncService
MailController --> OutboundMimeService
MailController --> LocalStorage
CalendarController --> CalendarService

' Model internals
AuthSessionManager o-- "2" OAuthProvider
OAuthProvider <|.. GoogleProvider
OAuthProvider <|.. MicrosoftProvider
AuthSessionManager --> TokenStore
TokenStore --> Protector
Protector <|.. DpapiProtector
InboundSyncService --> ImapSession : opens
InboundSyncService --> SpamFilterEngine
InboundSyncService --> AuthSessionManager
OutboundMimeService --> AuthSessionManager
CalendarService --> AuthSessionManager
InboundSyncService --> LocalStorage
OutboundMimeService --> LocalStorage
CalendarService --> LocalStorage
AuthSessionManager --> LocalStorage

' Entities
Account "1" -- "*" Email
Email "1" *-- "*" Attachment
Account "1" -- "*" CalendarEvent
MaleMailError <|-- NetworkError
MaleMailError <|-- AuthExpiredError
MaleMailError <|-- AuthDeniedError

@enduml
