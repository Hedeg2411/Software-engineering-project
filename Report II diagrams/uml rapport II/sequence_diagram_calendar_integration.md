@startuml
skinparam style strictuml
skinparam DefaultFontName Arial
skinparam sequenceMessageAlign center

title Sequence Diagram: Calendar Integration & .ics Parsing

actor "User" as user
participant "Email Viewer /\nCalendar UI\n(View Layer)" as view
participant "CalendarController\n(Controller Layer)" as ctrl
participant "Calendar & .ics Service\n(Model Layer)" as cal
database "SQLite Database\n(Persistence Layer)" as db
participant "Google / MS\nCalendar API\n(External API)" as api

alt Import .ics attachment or file
    user -> view : 1a. Clicks "Add to calendar" / "Import .ics"
    activate view
    view -> ctrl : 2a. import_ics(filePath)
    activate ctrl
    ctrl -> cal : 3a. import_ics_file(filePath) [QThread]
    activate cal
    cal -> db : 4a. Parse .ics & insert into calendar_events
    db --> cal : 5a. Stored locally
    cal --> ctrl : 6a. Event(s) added
    deactivate cal
    ctrl --> view : 7a. Update Calendar UI
    deactivate ctrl
    view --> user : 8a. Show notification & event
    deactivate view
else Create or delete event (two-way sync)
    user -> view : 1b. Creates / deletes event (+ optional invitees)
    activate view
    view -> ctrl : 2b. add_event() / delete_event()
    activate ctrl
    ctrl -> cal : 3b. add_remote_event() / delete_event() [QThread]
    activate cal
    cal -> api : 4b. POST / DELETE event (OAuth2)
    api --> cal : 5b. Confirmed (provider sends invites)
    cal -> db : 6b. Update calendar_events cache
    db --> cal : 7b. Confirmation
    cal --> ctrl : 8b. Synced
    deactivate cal
    ctrl --> view : 9b. Update Calendar UI & Activity Panel
    deactivate ctrl
    view --> user : 10b. Display confirmation
    deactivate view
end

@enduml
