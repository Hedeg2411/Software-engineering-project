# MaleMail

MaleMail is an email client for Windows, written in Python 3.13 with PySide6 (Qt 6). It supports Gmail and Outlook through OAuth2 with IMAP/SMTP, and offers offline reading, search, a spam filter and a calendar.

## Features

- Log in with Gmail or Outlook (OAuth2 in the system browser). Refresh tokens are encrypted with Windows DPAPI, and passwords are never stored.
- Several accounts, with one active account at a time that can be switched on the **Account** page.
- Inbox, Favorites, Sent, Spam, Drafts and Trash, synchronised over IMAP every 2 minutes and cached in SQLite (WAL).
- Read, reply, reply all, forward, mark as read/unread, favorite and delete (dialog: *Move to Trash* / *Delete permanently*). Emails in Trash can be moved back to the Inbox with **Move to Inbox**.
- HTML emails are shown with JavaScript disabled; links open in the system browser.
- Composer with To/Cc/Bcc chips, bold/italic/underline, lists, links, font size and attachments of up to 25 MB in total. The signature (one per account) is inserted automatically. The composer can be opened in its own window, and unfinished messages are saved as drafts.
- Sending runs in the background and is followed in the activity panel in the bottom-right corner. If sending fails, for example because the connection is lost, the panel says so and offers **Open and try again**.
- Local search in sender, subject and body text, which also works offline.
- Spam filter: an automatic score rule and a blacklist of keywords.
- Calendar with a month view, import of `.ics` files, "Add to calendar" on `.ics` attachments, and sync with the Google/Outlook calendar. *Add Event* creates the event directly in the active account's Google or Outlook calendar, and Google/Microsoft send the invitations. Deleting such an event in the app also deletes it in Google/Outlook. Each account gets its own colour, and calendars can be hidden.
- Two themes: dark blue and light blue.
- Offline mode: cached mail can be read and searched, and changes (flags, moves, deletions and drafts) are queued and sent when the connection is back. While offline, MaleMail tries to reconnect every 30 seconds. Sending an email is not queued.

## Installation (development)

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python -m malemail
```

## Login setup (required)

The login keys are kept in the `config/` folder in the project root. The folder is **git-ignored** and must never be committed (NFR-06). Without the files, an error message is shown when the login button is clicked.

### Gmail – `config/credentials.json`

1. Go to <https://console.cloud.google.com/>, create a project, and enable the **Gmail API** and the **Google Calendar API**.
2. Under **OAuth consent screen**: choose *External* and add the scopes `https://mail.google.com/`, `.../auth/calendar.events`, `openid` and `.../auth/userinfo.email`. Add your own accounts as *Test users*.
3. Under **Credentials → Create credentials → OAuth client ID**: choose the type **Desktop app**.
4. Download the JSON file and save it as `config/credentials.json`.

### Outlook – `config/microsoft_client.json`

1. Go to <https://entra.microsoft.com/> → **App registrations → New registration**.
2. Choose *Accounts in any organizational directory and personal Microsoft accounts*.
3. Under **Authentication**: add the platform **Mobile and desktop applications** with the redirect URI `http://localhost`, and turn on *Allow public client flows*.
4. Under **API permissions**: add the delegated permissions `IMAP.AccessAsUser.All` and `SMTP.Send` (Office 365 Exchange Online), `Calendars.ReadWrite` (Microsoft Graph) and `offline_access`.
5. Create the file `config/microsoft_client.json` with this content:

```json
{ "client_id": "YOUR-APPLICATION-CLIENT-ID" }
```

Note: Microsoft blocks IMAP/SMTP access for some newly created Outlook accounts. Such accounts can log in, but cannot synchronise mail.

In an installed version, `config/` is read from the folder next to `MaleMail.exe` or from `%APPDATA%\MaleMail\config`. The folder can also be set with the environment variable `MALEMAIL_CONFIG_DIR`.

## Data

The database, attachments, encrypted tokens and log files are stored in `%LOCALAPPDATA%\MaleMail` (can be changed with `MALEMAIL_DATA_DIR`). Logging out revokes the login with the provider and deletes the account's cached mail.

## Tests

```powershell
python -m pytest
```

| Test file | Content |
|---|---|
| `test_tc01_attachment_limit.py` | TC-01: the 25 MB limit (boundary values, sending blocked) |
| `test_tc02_session_lifecycle.py` | TC-02: S0→S1→S2, denied login, restore, expired session, offline, log out, multiple accounts |
| `test_tc03_search.py` | TC-03: search, `%`/`_`, Danish letters, SQL injection, 10,000 emails |
| `test_tc04_spam_filter.py` | TC-04: automatic rule and blacklist |
| `test_sync_and_offline.py` | IMAP sync against a fake server, offline queue, moving back from Trash |
| `test_models.py` | MIME, SMTP (STARTTLS + XOAUTH2, lost connection), `.ics`, tokens |
| `test_calendar_write.py` | Creating and deleting events in the Google/Outlook calendar |
| `test_gui.py` | pytest-qt: navigation, delete dialog, automatic draft, settings, activity panel, calendar |

Test data (a database with 10,000 emails, boundary files and `.ics` files) is generated with:

```powershell
python scripts/generate_test_data.py
```

CI runs on GitHub Actions (`windows-latest`, Python 3.13) on every push and pull request. It runs the tests and builds an installer **without** login files.

## Build the installer

Requires PyInstaller (included in `requirements-dev.txt`) and [Inno Setup 6](https://jrsoftware.org/isinfo.php). The build is placed outside the project folder (in `%USERPROFILE%\MaleMail-build`) so that OneDrive does not sync it.

```powershell
python -m PyInstaller malemail.spec --noconfirm --distpath "$env:USERPROFILE\MaleMail-build" --workpath "$env:USERPROFILE\MaleMail-build\work"
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\malemail.iss
```

If Inno Setup is installed for all users, the path is `C:\Program Files (x86)\Inno Setup 6\ISCC.exe`.

The result is `%USERPROFILE%\MaleMail-build\installer\MaleMail-Setup-<version>.exe`. The version is set with `AppVersion` in `installer/malemail.iss`. The installer is per-user and does not need administrator rights.

If `config/credentials.json` and `config/microsoft_client.json` exist when building, they are bundled into the installer. **Such an installer contains the app's client IDs and must only be shared privately, never on GitHub.**

## Architecture

Layered MVC: `malemail/models` (storage, auth, IMAP/SMTP, spam, calendar), `malemail/controllers` (QThread workers with signals/slots) and `malemail/views` (PySide6 widgets). All SQLite access goes through one dedicated database thread with a queue. UML diagrams (PlantUML) are in `Report II diagrams/`.
