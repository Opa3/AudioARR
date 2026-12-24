# Benachrichtigungen

AudioARR meldet sich, wenn ein Wunsch verfügbar ist, wenn etwas eine Entscheidung braucht und
bei Fehlern (AP-120). Wer im Wunsch-Portal etwas gewünscht hat, bekommt auf Wunsch eine E-Mail
bei Freigabe, Ablehnung und wenn das Buch in Audiobookshelf ist (AP-152). Jede Person wählt
selbst, worüber sie Bescheid bekommt, per Web-Push auf ihre Geräte, per E-Mail oder beides
(AP-192). Auf Wunsch fasst eine [Wochenübersicht](#wochenübersicht) zusammen, was neu ist, was
hängt und was wartet.

Code: `backend/src/audioarr/core/notifications/` (was gemeldet wird, Texte; `personal.py` und
`push.py` für AP-192, `summary.py` für die Wochenübersicht), `integrations/notify/` (Kanäle,
`webpush.py`), `jobs/notify.py` (Ablauf), `jobs/summary.py` (Wochenübersicht), API in
`api/v1/notifications.py`, `api/v1/personal.py` und `api/v1/settings.py` (Tests der Kanäle).
Im Browser: `frontend/src/service-worker/push.ts`, `frontend/src/lib/push/client.ts`, Seite
`/app/profile/notifications`.

## Einrichten

Einstellungen → Benachrichtigungen. Jeder Kanal ist ein eigenes Formular mit „Verbindung
testen“, das eine echte Testnachricht schickt (mit den Werten im Formular, gespeichert oder
nicht).

| Kanal | Abschnitt | Felder | Hinweis |
| --- | --- | --- | --- |
| E-Mail | `email` | Mailserver, Port, Verschlüsselung (STARTTLS, TLS, keine), Benutzer, Passwort, Absender, An (Admins) | Für Mailcow: Port 587 mit STARTTLS und ein eigenes Postfach als Absender. Der Test geht an „An (Admins)“ |
| Matrix | `matrix` | Homeserver, Raum (ID `!…` oder Alias `#…`), Access-Token | Am besten ein eigenes Bot-Konto, das dem Raum beigetreten ist. Wiederholte Nachrichten verwirft der Server (gleiche Transaktions-ID) |
| ntfy | `ntfy` | Adresse (Standard `https://ntfy.sh`), Thema, Access-Token | Token nur für geschützte Themen. Fehler und Entscheidungen kommen mit hoher Priorität |
| Webhook | `webhook` | Adresse, Format (JSON von AudioARR oder Discord) | Die Adresse gilt als Geheimnis, weil Discord seinen Schlüssel hineinschreibt |

Jeder Kanal hat einen Schalter „Verwenden“ (bei E-Mail: „Nachrichten an die Admins per
E-Mail“). Ist ein eingeschalteter Kanal unvollständig, steht das im Protokoll unten auf der
Seite.

Abschnitt `notifications` legt fest, **was** an die Admins geht, für alle Kanäle gleich:

| Schalter | Vorgabe | Ereignisse im Verlauf |
| --- | --- | --- |
| Hörbuch verfügbar (`on_available`) | an | `import.completed`, `wish.found_in_library` |
| Entscheidung nötig (`on_attention`) | an | `import.needs_attention`, `wish.created` eines Wunschs, der auf Freigabe wartet, `report.created` ([meldungen.md](meldungen.md)), `mam.unsatisfied_limit`, `mam.ratio_low`, `mam.bonus_cap` ([mam.md](mam.md)) |
| Fehler (`on_error`) | an | `import.failed`, `download.missing`, `download_client.unreachable`/`reachable`, `download_client.disconnected`/`connected`, `system.restore_failed`, `job.failed`, `download.seed_risk`/`seed_safe`, `seeding.offline`, `mam.hit_and_run`, `mam.session_invalid` ([mam.md](mam.md)) |
| Alltägliches (`on_activity`) | aus | `wish.created` (sonst), `release.grabbed`, `import.rejected`, `system.restored`, `report.commented`, `download.resumed` |

„Adresse von AudioARR für Links“ (`link_url`) macht aus jeder Nachricht einen Link auf den
Wunsch (sonst Aktivität oder System). Leer gilt die öffentliche Adresse aus der Anmeldung über
Keycloak (`oidc.public_url`), ist auch die leer, gibt es keinen Link.

Rückmeldungen an einen Chat-Agenten (Hermes Agent) laufen über denselben Versand, haben aber
eigene Regeln und einen eigenen Abschnitt: [hermes.md](hermes.md).

## Nachrichten an Wünschende

Einstellungen → Benachrichtigungen → E-Mail → „Wünschende per E-Mail benachrichtigen“
(`email.notify_requesters`, Vorgabe aus). Braucht Mailserver und Absender, aber keine
Admin-Adresse.

- Empfänger ist, wer den Wunsch angelegt hat (`wishes.requested_by`, bei einem Band der
  Serienwunsch), mit der E-Mail-Adresse, die Keycloak bei der letzten Anmeldung geliefert hat
  (Tabelle `users`). Ohne Adresse geht nichts raus.
- Admins bekommen keine dieser Mails, sie hören über die Admin-Kanäle von allem.
- Anlässe: `wish.approved` (freigegeben, AudioARR sucht), `wish.rejected` (mit Grund, wenn der
  Admin einen angegeben hat), `import.completed` und `wish.found_in_library` (ist in
  Audiobookshelf). Bei einem Serienwunsch kommt die Freigabe einmal, „ist da“ pro Band.
- Texte auf Deutsch, mit Link auf den Wunsch, wenn eine Adresse von AudioARR bekannt ist. Die
  Mail „ist da“ hat dazu „In Audiobookshelf öffnen“ mit dem Link auf das Buch
  ([bibliothek.md](bibliothek.md#links-in-audiobookshelf-ap-191)).
- Seit AP-192 gilt für jede Person ihre eigene Wahl (nächster Abschnitt). Ohne Wahl gelten die
  Voreinstellungen, und Admins bekommen für ihre eigenen Wünsche weiter nichts Persönliches.

## Nachrichten pro Person (AP-192)

Jede angemeldete Person stellt unter **Profil → Nachrichten**
(`/app/profile/notifications`; Admins finden den Link unter Einstellungen → Benachrichtigungen)
selbst ein:

- **Anlässe:** Anfrage freigegeben, abgelehnt (mit Grund), Download gestartet, in
  Audiobookshelf verfügbar (mit Link), Antwort auf eine Problem-Meldung (AP-174), Buch von der
  Merkliste erschienen (AP-182), **Frage zu einer Anfrage** („Frage an dich“,
  [portal.md](portal.md#rückfragen-statt-ablehnen)). Voreinstellung: alles außer „Download
  gestartet“. Die Frage ist auch für alle an, die ihre Anlässe schon vorher gewählt hatten
  (Migration 0037), weil die Anfrage auf die Antwort wartet.
- **Weg:** Push, E-Mail oder beides (Voreinstellung beides). E-Mails nur, wenn der Admin
  „Wünschende per E-Mail benachrichtigen“ eingeschaltet hat und eine Adresse bekannt ist.
- **Sprache** der Nachrichten: Deutsch oder Englisch.
- **Neue Anfragen zur Freigabe** (nur wer freigeben darf: Admins und alle mit dem Recht
  `manage_requests`, etwa die Rolle Freigeber, [portal.md](portal.md#rollen-und-rechte)): ein
  Push für jede Anfrage, die auf Freigabe wartet, mit Link auf die Anfrage. Nie die eigene. Hört
  auf `wish.awaiting_approval`, bis dahin auf `wish.created` einer wartenden Anfrage; gibt es
  beide, zählt nur das erste.
- **Geräte:** „Push einschalten“ meldet den Browser oder die installierte App an. Die Liste
  zeigt alle angemeldeten Geräte mit letzter Zustellung und Fehler, jedes lässt sich abmelden.
  „Testnachricht senden“ schickt sofort an alle eigenen Geräte.

An jeder Anfrage schaltet **„Benachrichtige mich“** die Nachrichten zu dieser Anfrage ein oder
aus (bei einem Band für die ganze Serie). Ausgeschaltet bekommt auch die Person nichts, die
angefragt hat; eingeschaltet bekommen auch andere Bescheid, die die Anfrage sehen dürfen. In der
Request-App heißt der Knopf „Nachricht, wenn es bereit ist“, wie „Nachrichten“ im Profil; ist er
aus, sagt die Seite der Anfrage „Du bekommst dazu keine Nachricht.“ statt „Wir melden uns, sobald
du es hören kannst.“

Empfänger eines Ereignisses zu einer Anfrage: wer sie angefragt hat (außer stummgeschaltet)
und alle mit „Benachrichtige mich“. `watchlist.released`, `report.replied`, `report.resolved`,
`wish.asked` und `wish.question_reminded` tragen ihre Empfänger in `data.logins`
([meldungen.md](meldungen.md)). Fragen gehen nur an die Person, die angefragt hat. Was aus einer
Frage folgt, schickt nichts mehr: weder die Ablehnung unter „Geht gerade nicht“ noch die
Freigabe oder „ist da“, die die eigene Antwort ausgelöst hat. Jede Person bekommt nur die Anlässe, die sie gewählt hat.

[E-Books](ebooks.md#benachrichtigungen) nutzen dieselben Anlässe: `ebook.approved`,
`ebook.rejected`, `ebook.grabbed` und `ebook.available` („E-Book … ist da“). Die Empfänger, also
alle, die das Buch angefragt haben, stehen in `data.logins`. Der Link führt auf „Meine Hörbücher“
(`/app/mine`), bei Admins auf `/ebooks`.

Der Link einer Nachricht führt Admins auf `/wishes/{id}`, alle anderen auf die Buchseite in der
Request-App (`/app/books/{asin}`, die Ausgabe der Anfrage), ohne ASIN auf die Seite der Anfrage
(`/app/requests/{id}`). Eine neue Anfrage zur Freigabe führt immer in den Admin-Bereich
(`/wishes/{id}`), denn nur dort wird freigegeben; Freigeber sehen dort die Wünsche. Wer einem
Ersatz nach „Neu suchen“ nur als meldende Person folgt, sieht die Anfrage nicht und bekommt den
Link auf die Meldung (`/app/reports/{id}`). Ältere Links auf `/wishes/{id}` und `/reports/{id}`
leitet die Request-App auf ihre eigenen Seiten um.

## Wochenübersicht

Einmal pro Woche eine Nachricht statt vieler einzelner: was neu ist, was hängt und was auf die
lesende Person wartet. Sie ist überall ausgeschaltet, bis jemand sie einschaltet.

- **Pro Person:** Profil → Nachrichten → „Wochenübersicht“: Schalter, Wochentag und
  Uhrzeit. Sie kommt über den Weg, den die Person für ihre Nachrichten gewählt hat (Push,
  E-Mail oder beides), in ihrer Sprache. Per Push als kurze Zeile mit den Zahlen, per E-Mail
  mit den Titeln.
- **Für die Admins:** Einstellungen → Benachrichtigungen → „Wochenübersicht an die Admins“ mit
  Wochentag und Uhrzeit (`notifications.weekly_summary`, `weekly_summary_day`,
  `weekly_summary_time`). Sie geht über alle eingeschalteten Kanäle (E-Mail, Matrix, ntfy,
  Webhook), auf Deutsch.
- Wochentag und Uhrzeit gelten in der Zeitzone des Containers (`TZ`), auch über die
  Zeitumstellung hinweg. Die Profilseite nennt die Zeitzone und wann die nächste kommt.
- **„Jetzt eine senden“** im Profil und „Wochenübersicht ausprobieren“ in den Einstellungen
  schicken sofort eine, auch wenn sie leer oder ausgeschaltet ist.
- Gibt es nichts zu berichten, kommt keine.

Was drinsteht, immer für die sieben Tage davor:

| Teil | Für eine Person | Für Admins |
| --- | --- | --- |
| Neu | Die eigenen Anfragen, die in die Bibliothek gekommen sind (auch die mit „Benachrichtige mich“), danach die übrigen neuen Hörbücher | Alle neuen Hörbücher in einer Liste |
| Hängt | Eigene Anfragen, die länger als 7 Tage offen sind, länger als 2 Tage auf Freigabe warten oder nur mit einem Admin weiterkommen | Alle Wünsche, die länger als 7 Tage offen sind, mit dem Namen der Person |
| Wartet | Eigene Anfragen mit einer Frage an einen ([portal.md](portal.md#rückfragen-statt-ablehnen)) und Antworten auf eigene Problem-Meldungen. Mit `manage_requests` dazu Wünsche zur Freigabe, mit `manage_issues` offene Meldungen | Freigaben, Wünsche mit Eingriff, offene Meldungen, Vorschläge der Bibliotheksprüfung, Vorschläge zur Ausweichsprache, jeweils mit Link |

„Neu“ liest die Verlaufs-Einträge `import.completed` und `wish.found_in_library`. Die Suche
nach einer besseren Fassung eines vorhandenen Buchs zählt weder als neu noch als hängend. Was
bei Admins unter „Wartet“ steht, steht nicht noch einmal unter „Hängt“, und eine Anfrage, zu der eine Frage auf die Antwort der Person wartet, steht bei niemandem unter „Hängt“. Jede Liste zeigt
höchstens 8 Zeilen und zählt den Rest.

Ablauf: Der Job `summary.check` schaut alle 5 Minuten (und beim Start), wessen Zeit gekommen
ist, merkt sich sofort den nächsten Termin und stellt je Empfänger einen Job `summary.send`
ein (höchstens 4 Versuche). War AudioARR zum Termin aus, kommt die Übersicht nach dem Start.
Der nächste Termin einer Person steht in `notification_preferences.summary_next_at`, der der
Admins im Merker `summary` (`notification_cursors`); wer Wochentag oder Uhrzeit ändert,
bekommt die nächste erst zum neuen Termin. Jede Zustellung steht im Protokoll
(`notification_deliveries`, Ereignis `summary.weekly`, Verlaufs-ID 0): eine Zeile pro Kanal und
Empfänger, die jede Woche neu beschrieben wird. Ein neuer Versuch schickt nur, was noch nicht
angekommen ist.

### Web-Push ohne fremden Dienst

- AudioARR schickt jede Nachricht selbst an den Push-Dienst des Browsers (Google, Mozilla,
  Apple, Microsoft): RFC 8030, signiert mit VAPID (RFC 8292), der Inhalt verschlüsselt für das
  Gerät (RFC 8291, `aes128gcm`). Der Push-Dienst kann ihn nicht lesen.
- Das Schlüsselpaar erzeugt AudioARR beim ersten Start und legt es im Einstellungsabschnitt
  `push` ab (privater Schlüssel verschlüsselt wie jedes Geheimnis, nicht über die API
  erreichbar). Ein neues Paar hieße: alle Geräte müssen sich neu anmelden.
- Als Kontakt für die Push-Dienste nimmt AudioARR seine HTTPS-Adresse
  (`notifications.link_url` oder die öffentliche Adresse von Keycloak), sonst `mailto:` mit dem
  Absender der Mails.
- Angenommen werden nur Adressen der bekannten Push-Dienste (`fcm.googleapis.com`,
  `push.services.mozilla.com`, `push.apple.com`, `notify.windows.com`, mit Unterdomains). So
  kann niemand AudioARR an eine beliebige Adresse schicken lassen.
- Meldet der Push-Dienst ein Gerät als weg (HTTP 404 oder 410), löscht AudioARR es; im Protokoll
  steht die Zustellung als „Gerät abgemeldet“. Andere Fehler zählen wie bei jedem Kanal als
  fehlgeschlagen und werden wiederholt.
- Eine neuere Nachricht zur selben Anfrage ersetzt die ältere auf dem Gerät (`tag`), noch nicht
  zugestellte fasst der Push-Dienst zusammen (`Topic`).
- **Voraussetzungen im Browser:** HTTPS (oder `localhost`), erlaubte Benachrichtigungen. Auf
  iPhone und iPad nur in der installierten App (Teilen → „Zum Home-Bildschirm“, AP-172). Im
  privaten Modus von Chrome gibt es kein Push.

## Ablauf

```
history ──(alle 10 s: neue Einträge nach dem Merker)──> Job notify.send pro Ereignis ──> Kanäle
jobs    ──(fehlgeschlagen seit dem letzten Blick)────> Verlauf job.failed
```

- Quelle ist allein der Verlauf (`history`). Was dort steht, kann gemeldet werden, ohne dass
  der Rest von AudioARR etwas von Benachrichtigungen weiß.
- Ein Merker (`notification_cursors`, Zeile `history`) hält die letzte gelesene Verlaufs-ID.
  Beim allerersten Start merkt er sich nur das Ende des Verlaufs: Alte Ereignisse werden nie
  nachgeschickt, auch nicht, wenn man einen Kanal später einschaltet.
- Pro Ereignis, das jemand hören will, gibt es einen Job `notify.send` (höchstens 5 Versuche mit
  wachsendem Abstand). Er baut die Nachrichten zur Zeit des Versands mit den aktuellen
  Einstellungen.
- Jede Zustellung steht in `notification_deliveries` (Ereignis, Kanal, Empfänger `admins` oder
  der Login, Status, Fehler, Versuche). Ein neuer Versuch schickt nur, was noch nicht
  angekommen ist.
- Fehlgeschlagene Jobs (alle außer `notify.*`) schreibt AudioARR als `job.failed` in den
  Verlauf, sobald sie 30 Sekunden alt sind. So tauchen sie in der Aktivität auf und werden wie
  jeder andere Fehler gemeldet.
- Nachrichten enthalten nie Zugangsdaten oder Download-Links: Sie bestehen aus dem Text des
  Verlaufs, der schon so geschrieben wird.

## API

| Aufruf | Zweck |
| --- | --- |
| `GET/PATCH /api/v1/settings/{notifications,email,matrix,ntfy,webhook}` | Einstellungen ([einstellungen.md](einstellungen.md)) |
| `POST /api/v1/settings/{email,matrix,ntfy,webhook}/test` | Testnachricht mit den Werten im Körper, gespeichert wird nichts |
| `GET /api/v1/notifications/deliveries?status=failed&limit=50` | Gesendete und fehlgeschlagene Nachrichten, neueste zuerst |
| `POST /api/v1/notifications/summary` | Die Wochenübersicht der Admins sofort über alle eingeschalteten Kanäle schicken. Antwort `{"sent", "failed", "skipped"}`, `skipped` ist `no_channel`, wenn kein Kanal eingeschaltet ist |

Alles nur für Admins. Für jede angemeldete Person (nicht mit dem API-Schlüssel), immer nur die
eigenen:

| Aufruf | Zweck |
| --- | --- |
| `GET/PUT /api/v1/me/notifications` | Eigene Wahl (Anlässe, Weg, neue Anfragen, Sprache, Wochenübersicht als `summary` mit `enabled`, `day`, `time`), dazu der öffentliche Schlüssel für den Browser, die Geräte, `summary_next_at` und `timezone`. Ein `PUT` ohne `summary` lässt die Wochenübersicht, wie sie ist |
| `POST /api/v1/me/notifications/summary` | Die eigene Wochenübersicht sofort schicken. `skipped` ist `no_way`, wenn weder ein Gerät für Push noch eine nutzbare E-Mail-Adresse da ist |
| `POST /api/v1/me/push-subscriptions` | Gerät anmelden, Körper wie `PushSubscription.toJSON()` plus `device` und `language`. Dasselbe Gerät erneut ersetzt seine Zeile |
| `POST /api/v1/me/push-subscriptions/remove` | Das fragende Gerät abmelden (`{"endpoint": …}`) |
| `DELETE /api/v1/me/push-subscriptions/{id}` | Ein eigenes Gerät abmelden |
| `POST /api/v1/me/push-subscriptions/test` | Testnachricht an alle eigenen Geräte |
| `PUT /api/v1/wishes/{id}/notify` | „Benachrichtige mich“ (`{"notify": true}`), Antwort ist der Wunsch mit `notify_me` |

Das JSON eines Webhooks im Format von AudioARR:

```json
{
  "source": "audioarr",
  "event": "import.completed",
  "category": "available",
  "title": "Hörbuch verfügbar",
  "message": "In der Bibliothek: Die Jagd beginnt",
  "link": "https://audioarr.example.org/wishes/7"
}
```

`category` ist `available`, `attention`, `error`, `activity` oder bei einer Testnachricht
`test`. Die Wochenübersicht kommt als `event` `summary.weekly`, mit `attention`, wenn etwas auf
eine Entscheidung wartet, sonst mit `activity`.

## Für den Probebetrieb offen

- Mailcow, Matrix (Synapse) und ntfy sind nur gegen simulierte Server getestet.
- Ob Keycloak für alle Portal-Nutzer eine E-Mail-Adresse liefert (Scope `email`).
- Web-Push gegen echte Push-Dienste: Die Verschlüsselung ist gegen die Testwerte aus RFC 8291
  geprüft, Versand und Service Worker nur mit Attrappen. Ausprobieren mit Firefox, Chrome und
  der installierten App auf dem iPhone, über HTTPS.
