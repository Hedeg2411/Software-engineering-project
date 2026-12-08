# MaleMail

MaleMail er en e-mailklient til Windows skrevet i Python 3.13 og PySide6 (Qt 6). Den understøtter Gmail og Outlook via OAuth2 med IMAP/SMTP, offline-læsning, søgning, spamfilter og kalender.

## Funktioner

- Log ind med Gmail eller Outlook (OAuth2, i systembrowseren). Refresh-tokens krypteres med Windows DPAPI.
- Flere konti med én aktiv konto ad gangen, der kan skiftes på **Account**-siden.
- Indbakke, Favorites, Sent, Spam, Drafts og Trash, synkroniseret via IMAP hvert 2. minut og gemt i SQLite (WAL).
- Læs, svar, svar alle, videresend, marker som læst/ulæst, favorit og slet (dialog: *Move to Trash* / *Delete permanently*).
- Composer med To/Cc/Bcc-chips, fed/kursiv/understreget, liste, link, skriftstørrelse og vedhæftninger på max 25 MB i alt. Signatur indsættes automatisk. Composeren kan åbnes i sit eget vindue, og ufærdige beskeder gemmes som kladde.
- Lokal søgning i afsender, emne og brødtekst, som også virker offline.
- Spamfilter: en automatisk pointregel og en blacklist med ord.
- Kalender med månedsvisning, import af `.ics`-filer, "Add to calendar" på `.ics`-vedhæftninger og synk med Google/Outlook-kalenderen. *Add Event* opretter begivenheden direkte i den aktive kontos Google- eller Outlook-kalender, og Google/Microsoft sender invitationerne. Sletter man en sådan begivenhed i appen, slettes den også i Google/Outlook.
- To temaer: mørkeblå og lyseblå.
- Offline-tilstand: cachet post kan læses, og ændringer sættes i kø og sendes, når forbindelsen er tilbage.

## Installation (udvikling)

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python -m malemail
```

## Opsætning af login (påkrævet)

Login-nøglerne ligger i mappen `config/` i projektroden. Mappen er **git-ignoreret** og må aldrig committes (NFR-06). Uden filerne vises en fejlbesked, når man klikker på log ind-knappen.

### Gmail – `config/credentials.json`

1. Gå til <https://console.cloud.google.com/>, opret et projekt og aktivér **Gmail API** og **Google Calendar API**.
2. Under **OAuth consent screen**: vælg *External* og tilføj scopes `https://mail.google.com/`, `.../auth/calendar.events`, `openid` og `.../auth/userinfo.email`. Tilføj jeres egne konti som *Test users*.
3. Under **Credentials → Create credentials → OAuth client ID**: vælg typen **Desktop app**.
4. Download JSON-filen og gem den som `config/credentials.json`.

### Outlook – `config/microsoft_client.json`

1. Gå til <https://entra.microsoft.com/> → **App registrations → New registration**.
2. Vælg *Accounts in any organizational directory and personal Microsoft accounts*.
3. Under **Authentication**: tilføj platformen **Mobile and desktop applications** med redirect URI `http://localhost` og slå *Allow public client flows* til.
4. Under **API permissions**: tilføj de delegerede tilladelser `IMAP.AccessAsUser.All`, `SMTP.Send` (Office 365 Exchange Online), `Calendars.ReadWrite` (Microsoft Graph) samt `offline_access`.
5. Opret filen `config/microsoft_client.json` med indholdet:

```json
{ "client_id": "DIN-APPLICATION-CLIENT-ID" }
```

I en installeret version læses `config/` ved siden af `MaleMail.exe` eller fra `%APPDATA%\MaleMail\config`. Mappen kan også angives med miljøvariablen `MALEMAIL_CONFIG_DIR`.

## Data

Database, vedhæftninger, krypterede tokens og logfiler gemmes i `%LOCALAPPDATA%\MaleMail` (kan ændres med `MALEMAIL_DATA_DIR`). Når man logger ud, tilbagekaldes login hos udbyderen, og kontoens cachede mails slettes.

## Test

```powershell
python -m pytest
```

| Testfil | Indhold |
|---|---|
| `test_tc01_attachment_limit.py` | TC-01: grænsen på 25 MB (grænseværdier, Send deaktiveres) |
| `test_tc02_session_lifecycle.py` | TC-02: S0→S1→S2, afvist login, gendannelse, udløbet session, offline, log ud |
| `test_tc03_search.py` | TC-03: søgning, `%`/`_`, æøå, SQL-injection, 10.000 mails |
| `test_tc04_spam_filter.py` | TC-04: automatisk regel og blacklist |
| `test_sync_and_offline.py` | IMAP-synk mod en fake server, offline-kø |
| `test_models.py` | MIME, SMTP (STARTTLS + XOAUTH2), `.ics`, tokens |
| `test_gui.py` | pytest-qt: navigation, slette-dialog, automatisk kladde, indstillinger |

Testdata (en database med 10.000 mails, grænsefiler og `.ics`-filer) genereres med:

```powershell
python scripts/generate_test_data.py
```

CI kører på GitHub Actions (`windows-latest`, Python 3.13) for hver push og pull request.

## Byg installer

```powershell
pyinstaller --noconfirm malemail.spec
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\malemail.iss
```

Resultatet ligger i `installer\Output\MaleMail-Setup-1.0.0.exe`.

## Arkitektur

MVC i lag: `malemail/models` (storage, auth, IMAP/SMTP, spam, kalender), `malemail/controllers` (QThread-workers med signals/slots) og `malemail/views` (PySide6-widgets). Al SQLite-adgang går gennem én dedikeret databasetråd med en kø.
