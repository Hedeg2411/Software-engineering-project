@startuml
skinparam style strictuml
skinparam DefaultFontName Arial
skinparam sequenceMessageAlign center

title Sequence Diagram: Offline Drafting & Sync After Reconnect

actor "User" as user
participant "Composer UI\n(View Layer)" as view
participant "MailController\n(Controller Layer)" as ctrl
participant "Outbound & MIME Service\n(Model Layer)" as outbound
participant "Inbound & Sync Service\n(Model Layer)" as inbound
participant "Local Data & Storage Controller\n(Model Layer)" as storage
database "SQLite Database\n(Persistence Layer)" as db
participant "External Mail Server\n(IMAP)" as imap

== Part 1: Saving a draft without a connection ==

user -> view : 1. Writes email and clicks "Save draft"
activate view
view -> ctrl : 2. save_draft(outgoing)
activate ctrl
ctrl ->> outbound : 3. save_draft(account, outgoing)\n[background QThread]
activate outbound
outbound -> outbound : 4. Build MIME message
outbound -> storage : 5. save_email(account, draft, folder="drafts")
activate storage
storage -> db : 6. INSERT INTO emails (folder = 'drafts')
storage --> outbound : 7. draft id
deactivate storage
outbound --> ctrl : 8. raw MIME bytes
deactivate outbound

ctrl ->> inbound : 9. save_draft_remote(account, raw)\n[same background task]
activate inbound
inbound -> imap : 10. APPEND to Drafts folder
imap --x inbound : 11. NetworkError (no connection)
inbound -> storage : 12. add_pending_op("append_draft", raw)
activate storage
storage -> db : 13. INSERT INTO pending_ops
deactivate storage
inbound --> ctrl : 14. False (queued, not on server yet)
deactivate inbound

ctrl -> ctrl : 15. set offline = true,\nretry timer = 30 s
ctrl --> view : 16. info("Draft saved locally (offline)")
deactivate ctrl
view --> user : 17. Draft visible in Drafts folder
deactivate view

note over ctrl, db
  Flags (read/starred), move to trash and permanent delete
  made while offline follow the same path: the local
  database is updated at once and the server change is
  stored in pending_ops as "flag", "move" or "delete".
end note

== Part 2: Connection restored ==

ctrl -> ctrl : 18. Retry timer fires (every 30 s while offline)
activate ctrl
ctrl ->> inbound : 19. sync(account, roles)\n[background QThread]
activate inbound
inbound -> imap : 20. Connect (OAuth2 XOAUTH2, TLS)
imap --> inbound : 21. Connected

inbound -> storage : 22. list_pending_ops(account)
activate storage
storage -> db : 23. SELECT * FROM pending_ops ORDER BY id
storage --> inbound : 24. Queued operations (oldest first)
deactivate storage

loop for each queued operation
    inbound -> imap : 25. Apply op (APPEND / STORE / MOVE / EXPUNGE)
    alt success, or server rejects the op (e.g. mail already gone)
        imap --> inbound : 26. OK / error (error is logged)
        inbound -> storage : 27. remove_pending_op(id)
    else connection lost again
        imap --x inbound : 26b. NetworkError
        note right of inbound : Remaining ops stay in the\nqueue for the next attempt
    end
end

inbound -> imap : 28. Fetch new and changed mail per folder
imap --> inbound : 29. Messages and flags
inbound -> storage : 30. save_email(...) / apply_server_state(...)
inbound --> ctrl : 31. SyncReport
deactivate inbound

ctrl -> ctrl : 32. set offline = false,\nsync timer = 120 s
ctrl --> view : 33. Reload list (draft now also on the server)
deactivate ctrl

note over user, imap
  Not queued: sending an email. If sending fails, the activity panel offers
  "Open and try again", and an unsent email is saved as a draft when the app closes.
end note

@enduml
