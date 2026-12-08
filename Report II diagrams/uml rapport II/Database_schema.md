@startuml
title Database schema (SQLite) - MaleMail

' --- Styling ---
skinparam linetype ortho
skinparam defaultFontName "Segoe UI"
skinparam defaultFontSize 11
skinparam nodesep 50
skinparam ranksep 60
hide circle
hide empty methods

skinparam class {
    BackgroundColor #EFF6FF
    BorderColor #2563EB
    ArrowColor #334155
    HeaderBackgroundColor #DBEAFE
}

!define PK(x) <b><color:#1D4ED8>PK</color> x</b>
!define FK(x) <color:#B45309>FK</color> x

entity "accounts" as accounts {
    PK(id) : INTEGER
    --
    email : TEXT <<UNIQUE, NOT NULL>>
    provider : TEXT <<google | microsoft>>
    display_name : TEXT
    is_active : INTEGER <<0/1>>
}

entity "folders" as folders {
    PK(FK(account_id)) : INTEGER
    PK(role) : TEXT <<inbox, sent, drafts, spam, trash>>
    --
    server_name : TEXT
    uidvalidity : INTEGER
}

entity "emails" as emails {
    PK(id) : INTEGER
    --
    FK(account_id) : INTEGER <<NOT NULL>>
    folder : TEXT
    server_folder : TEXT
    uid : INTEGER
    message_id : TEXT
    sender : TEXT
    sender_name : TEXT
    reply_to : TEXT
    recipients : TEXT <<JSON list>>
    cc : TEXT <<JSON list>>
    subject : TEXT
    date : TEXT <<ISO 8601>>
    body_text : TEXT
    body_html : TEXT
    in_reply_to : TEXT
    references_hdr : TEXT
    is_read : INTEGER
    is_flagged : INTEGER
    is_spam_local : INTEGER
    has_attachments : INTEGER
    ..
    INDEX ix_emails_list (account_id, folder, date DESC)
}

entity "attachments" as attachments {
    PK(id) : INTEGER
    --
    FK(email_id) : INTEGER <<NOT NULL>>
    filename : TEXT
    content_type : TEXT
    size : INTEGER <<bytes>>
    path : TEXT <<file in attachments folder>>
    content_id : TEXT
    is_inline : INTEGER
}

entity "calendar_events" as events {
    PK(id) : INTEGER
    --
    FK(account_id) : INTEGER <<NULL for local / .ics>>
    source : TEXT <<local | ics | google | microsoft>>
    external_id : TEXT
    title : TEXT
    start : TEXT
    end : TEXT
    all_day : INTEGER
    location : TEXT
    description : TEXT
    ..
    INDEX ix_events_start (start)
}

entity "pending_ops" as pending {
    PK(id) : INTEGER
    --
    FK(account_id) : INTEGER <<NOT NULL>>
    op : TEXT <<flag | move | delete | append_draft>>
    payload : TEXT <<JSON>>
}

entity "settings" as settings {
    PK(key) : TEXT
    --
    value : TEXT
}

entity "spam_blacklist" as blacklist {
    PK(keyword) : TEXT
}

accounts ||--o{ folders
accounts ||--o{ emails
accounts ||--o{ pending
accounts |o--o{ events
emails ||--o{ attachments

note bottom of settings
  Key/value store, e.g.
  theme, signature:<email>,
  calendar_hidden, spam_auto_rule
end note

note bottom of pending
  Offline queue: server changes made
  without a connection; replayed in
  order at the next sync
end note

note as N1
  All foreign keys use ON DELETE CASCADE:
  logging out an account removes its
  mail, folders, events and queued ops.
  Journal mode: WAL (concurrent reads/writes).
end note

@enduml
