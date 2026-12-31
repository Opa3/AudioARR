# Datenmodell

Diese Seite beschreibt die Tabellen, wie sie im Code umgesetzt sind (`backend/src/audioarr/db/models/`).

```mermaid
erDiagram
    authors ||--o{ series : "Hauptautor"
    authors ||--o{ book_authors : ""
    books ||--o{ book_authors : ""
    series ||--o{ series_books : ""
    books ||--o{ series_books : "Position"
    series ||--o{ series : "Übersetzung von"
    books ||--o{ editions : ""
    books ||--o{ wishes : ""
    series ||--o{ wishes : ""
    wishes ||--o{ wishes : "Serienwunsch → Bände"
    quality_profiles ||--o{ wishes : ""
    wishes ||--o{ releases : ""
    releases ||--o{ downloads : ""
    downloads ||--o{ import_jobs : ""
    import_jobs ||--o{ library_items : ""
    books ||--o{ library_items : ""
```

## Katalog: was es gibt

| Tabelle | Inhalt |
| --- | --- |
| `authors` | Autor, Kennungen bei Audible und Hardcover, vorhandener Ordnername. Überwachung: `monitored`, `monitored_since`, `monitor_language`, `monitor_profile_id`, `works_checked_at` (wann die neuesten Bücher zuletzt bei Audible nachgeschlagen wurden) |
| `series` | Serie **in einer Sprache**, mit Hauptautor. `original_series_id` zeigt auf dieselbe Serie in der Originalsprache. `monitored`: neue Bände automatisch wünschen, seit `monitored_since`, mit `monitor_profile_id` ([wuensche.md](wuensche.md#überwachung-von-serien-und-autoren)). `volumes_checked_at`: wann alle Bände zuletzt beim Anbieter nachgeschlagen wurden |
| `books` | Ein Band, wie er in einer Sprache geführt wird. Das ist die Einheit, die man sich wünscht |
| `book_authors` | Autoren eines Buchs in Reihenfolge |
| `series_books` | Zugehörigkeit eines Buchs zu einer Serie: Position als Text („1.5“, „1-3“) und als Zahl zum Sortieren und für die Lückensuche. `is_primary` markiert die Serie, die Ordner und Bandnummer bestimmt. `position_locked`: von Hand gesetzt, ein Abruf bei Audible lässt die Nummer stehen (Migration 0014) |
| `editions` | Eine konkrete Hörfassung: Sprache, gekürzt oder ungekürzt, Lesung oder Hörspiel, Sprecher, ASIN, Laufzeit |

Deutsche und englische Serien sind getrennte Zeilen, weil die Bandaufteilung abweichen kann
(Das Rad der Zeit: 37 Bände, The Wheel of Time: 14). Ein Buch kann in mehreren Serien stehen,
zum Beispiel in einer Unterserie und in ihrem Universum.

`folder_name` an Autor, Serie und Buch merkt sich einen bereits vorhandenen Ordner. Er wird
weiterverwendet und nie umbenannt.

## Ablauf: was passiert

| Tabelle | Inhalt |
| --- | --- |
| `quality_profiles` | Bevorzugte Sprache, ungekürzt bevorzugt, erlaubte Formate in Reihenfolge, Mindest-Bitrate, Umgang mit MP3, M4B-Umwandlung, Upgrades und ihre Grenze (`upgrade_until_format`, `upgrade_until_bitrate_kbps`: ab wann ein Buch gut genug ist, Migration 0035). Die Migration legt das Profil „Standard“ an |
| `wishes` | Wunsch für genau ein Buch oder genau eine Serie, mit Sprache, Profil und Status. Ein Serienwunsch hat pro Band einen Unterwunsch. `replaces_item_id`: Upgrade-Wunsch, der diesen Bibliothekseintrag durch ein besseres Release ersetzt. `fallback_book_id`, `fallback_state` (`suggested`, `ready`, `declined`, `unknown`) und `fallback_checked_at`: dasselbe Werk in der Ausweichsprache; `preferred_book_id`: das zuerst gewünschte Buch, wenn der Wunsch ausgewichen ist ([wuensche.md](wuensche.md#ausweichsprache)). `note`, `wanted_version`, `wanted_narrator` und `fallback_choice`: was die Person bei der Anfrage gewählt hat ([wuensche.md](wuensche.md#vorgaben-zur-anfrage)) |
| `releases` | Suchtreffer mit erkannten Eigenschaften, Bewertung (`score`) und Ablehnungsgründen (`rejections`) |
| `downloads` | Von AudioARR gestarteter Download: Kennung im Client (Info-Hash), Zustand, Fortschritt (mit Zeitpunkt der letzten Änderung), Restzeit nach qBittorrent (`eta_seconds`, nur während des Ladens, Migration 0016), Pfade, Ratio, Seed-Zeit, Mindest-Seedzeit, automatisch oder von Hand, seit wann qBittorrent ihn nicht mehr zeigt (`missing_since`); Mindest-Seedzeit erreicht (`seed_satisfied_at`), Hit-&-Run-Warnung (`seed_warning`, `seed_warned_at`), mit Freeleech-Wedge (`freeleech_wedge`) (Migration 0023, [mam.md](mam.md)); bisher gezählte geladene und hochgeladene Bytes (Migration 0047, [statistik.md](statistik.md#upload-und-download)) |
| `release_blocks` | Sperrliste: Releases, die nicht mehr geladen werden, über Indexer und GUID sowie den Info-Hash. Mit Grund, Wunsch, Buch und Download des Fehlversuchs; gilt für jeden Wunsch |
| `import_jobs` | Ein Importversuch mit Schritten, Ergebnis und Fehler |
| `library_items` | Ein Buchordner in der Bibliothek: Pfad relativ zum Bibliotheksordner, Dateien, Format, Kennung in Audiobookshelf. `managed` ist nur bei Ordnern gesetzt, die AudioARR selbst angelegt hat. `detected` hält, was Ordnernamen, `metadata.json` und Audiobookshelf sagen, dazu Entscheidungen einer Person: `trashed` für einen Ordner im Papierkorb (bei doppelten Ordnern mit `reason: "duplicate"` und `kept_item_id`, über den Chat-Agenten gelöscht mit `reason: "deleted"`, endgültig gelöscht mit `emptied_at`) und `duplicates.kept_with` für Ordner, die als „kein Duplikat“ nebeneinander bleiben; `is_missing`, wenn der Ordner beim letzten Einlesen fehlte |
| `m4b_conversions` | Eine Umwandlung in eine M4B: Buch und Import, Zustand, Modus (`copy` oder `encode`) und Encoder-Optionen, vorbereitete Kapitel und ob eine Person sie bestätigt hat, Stand der Download-Dateien vor dem Encode, Schritte, Ergebnis der Prüfung, siehe [m4b.md](m4b.md) |
| `notification_preferences` | Eigene Wahl einer Person für Nachrichten (AP-192): Anlässe, Weg (`push`, `email`, `both`), neue Anfragen zur Freigabe, Sprache, dazu die Wochenübersicht (Schalter, Wochentag, Uhrzeit, nächster Termin; Migration 0032). Ohne Zeile gelten die Voreinstellungen (Migration 0017) |
| `push_subscriptions` | Ein Gerät einer Person für Web-Push: Adresse beim Push-Dienst (eindeutig), Schlüssel des Browsers, Name, letzte Zustellung und letzter Fehler |
| `wish_questions` | Rückfragen an die Person, die angefragt hat: Grund (`reason`), Stand (`open`, `answered`, `withdrawn`, `obsolete`), wer fragte (`asked_by`, `null` = AudioARR), eigene Worte (`text`), Fakten für die Formulierung (`params`), Angebot (`offer_book_id`, `offer_edition_id`), Antwort mit eigenen Worten, Erinnerung, und in `undo` die Felder des Wunschs vor und nach der Antwort zum Zurücknehmen ([portal.md](portal.md#rückfragen-statt-ablehnen)) |
| `wish_followers` | „Benachrichtige mich“ einer Person an einer Anfrage (oberster Wunsch): `notify` aus schaltet die Person stumm, die angefragt hat, an lässt andere mitlesen |
| `problem_reports` | Problem-Meldung zu einem Buch (AP-174): Buch, Ordner und Anfrage zur Zeit der Meldung, Titel, Grund, Text, Zustand (`open`, `resolved`), wer gemeldet und wer erledigt hat, Ersatz-Wunsch nach „neu suchen“ (Migration 0019), siehe [meldungen.md](meldungen.md) |
| `problem_report_messages` | Eine Nachricht in der Unterhaltung einer Meldung: Login (oder `system`), ob von einem Admin, Text |
| `ebook_requests` | E-Book-Anfrage ([ebooks.md](ebooks.md)): Titel, Autoren, Sprache, Stand, Datei, `abs_item_id` (der Eintrag in Audiobookshelf), `ready_at` (wann die Personen Bescheid bekamen), `portrait_url` (Cover im Hochformat) |
| `ebook_followers` | Wer dasselbe E-Book ebenfalls angefragt hat (Migration 0044) |
| `decision_snoozes` | Ein zurückgestellter Eingriff des Chat-Agenten: welcher (`case_key`, Anfrage oder Import), Grund zur Zeit des Zurückstellens, bis wann, wer. Wird nach Ablauf entfernt (Migration 0046, [hermes.md](hermes.md#eingriffe-über-den-agenten)) |
| `transfer_days` | Upload und Download der eigenen Downloads pro Tag, Client, Kategorie und Indexer (Migration 0047, [statistik.md](statistik.md#upload-und-download)) |
| `disk_days` | Größe, belegter und freier Platz je Dateisystem und Tag (Migration 0047, [statistik.md](statistik.md#speicher-verlauf)) |
| `ebook_covers` | Gemerkte Antworten der Cover-Suche für E-Books, auch „keines gefunden“ (Migration 0044) |
| `history` | Verlauf: wer oder was hat wann was getan. Einträge bleiben erhalten, auch wenn das Buch oder der Wunsch gelöscht wird. Nur eine Anfrage, die gleich wieder zurückgenommen wird („Rückgängig“, [portal.md](portal.md#rückgängig-zurückziehen-wiederherstellen)), nimmt ihre Einträge mit. Nummern werden nie zweimal vergeben (`AUTOINCREMENT`, Migration 0038), weil Benachrichtigungen und Live-Ereignisse den Verlauf nach Nummer lesen |

Status eines Wunsches: (`awaiting_approval`) → `pending` → `searching` → (`not_found`) →
`downloading` → `importing` → (`needs_attention`) → (`converting`) → `fulfilled`, dazu `failed`,
`cancelled` (abgebrochen oder zurückgezogen) und `rejected` (abgelehnt).

## Technik

| Tabelle | Inhalt |
| --- | --- |
| `settings` | Einstellungen aus der Oberfläche, siehe [einstellungen.md](einstellungen.md) |
| `jobs`, `job_schedules` | Job-Queue, siehe [jobs.md](jobs.md) |
| `ai_calls` | Protokoll aller Aufrufe eines Sprachmodells mit Anfrage, Antwort, Tokens und geschätzten Kosten, 90 Tage lang, siehe [ki.md](ki.md) |
| `users` | Wer sich schon angemeldet hat (Login, E-Mail, Anzeigename und Bild aus Keycloak, Rolle und AudioARR-Rolle `role_id` der letzten Anmeldung, letzte Anmeldung), eigene Grenzen im Wunsch-Portal ([portal.md](portal.md#grenzen-pro-nutzer)), eigene Sprachen für Hörbücher (`default_language` bevorzugt, `fallback_language` zum Ausweichen: `none`, `de`, `en`; leer heißt allgemeine Einstellung, [wuensche.md](wuensche.md#ausweichsprache)) und abweichende Rechte `permission_overrides` ([portal.md](portal.md#rollen-und-rechte)); `abs_user_id`/`abs_username` für die Verknüpfung mit Audiobookshelf, `abs_link_manual` wenn ein Admin sie von Hand gesetzt hat ([portal.md](portal.md#audiobookshelf-konten-ap-173)). `abs_limited_tag`/`abs_limited_account`: mit welchem Tag AudioARR welches Konto auf die Bücher der Person eingeschränkt hat, damit es nur das zurücknimmt (Migration 0039, [bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)). `mine_seen_at`: wann die Person zuletzt ihre Anfragen angesehen hat, was danach ankam, zählt `fresh` ([portal.md](portal.md#zahlen-für-die-request-app)); `recap_seen_at`: wo der Rückblick „Seit deinem letzten Besuch“ beginnt (beide Migration 0038; vorhandene Personen beginnen beim Badge mit dem Zeitpunkt der Migration, beim Rückblick mit ihrer letzten Anmeldung). `theme` und `locale`: Design (`system`, `light`, `dark`) und Sprache der App (`de`, `en`), die die Person gewählt hat, `seen_hints`: welche Teile der Einführung sie gesehen hat (JSON-Liste), damit nichts pro Browser wiederkommt (Migration 0040, [einfuehrung.md](einfuehrung.md#am-konto-gemerkt)). `palette`: das Farbthema (`graphit`, `espresso`, `hermes`, `nous`, `midnight`, `ember`, `rose`, `wald`; leer heißt Graphit, Migration 0041, [oberflaeche.md](oberflaeche.md#farbthemen)). `chat_name` und `hermes_access` (`none`, `request`, `admin`): wie die Person im Chat heißt und was sie über den Chat-Agenten darf (Migration 0043, [hermes.md](hermes.md#wer-schreibt)). `wishes.requested_by` ist der Login, kein Fremdschlüssel |
| `book_unlocks` | Bücher, die eine Person ohne eigene Anfrage in Audiobookshelf sehen soll, solange jede Person nur ihre Bücher sieht: Person, Buch (einmal pro Person) und Grund (`button`, `series`, `watchlist`, `list`, `listened`); zählt für ihren Tag wie eine Anfrage (Migration 0039, [bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)) |
| `watchlist_items`, `series_follows` | Merkliste pro Person (Buch, aus welcher gefolgten Serie, ob der Erscheinungstag es anfragt: `request_on_release`, Migration 0038, und was an dem Tag geschah) und gefolgte Serien, siehe [portal.md](portal.md#merkliste-und-serie-folgen-ap-182) |
| `library_checks` | Ergebnis der Prüfung gegen das Namensschema pro Buchordner (UP-24): Zustand (`ok`, `misplaced`, `review`, `unidentified`), Sollpfad, Gründe, woraus das Buch erkannt wurde, ob eine Person es „so lassen“ will oder den Umzug genehmigt hat (Swipen, Migration 0029), siehe [bibliothek.md](bibliothek.md#bibliothek-prüfen-up-24) |
| `library_moves` | Verschiebungen beim Umsortieren (UP-25), pro Lauf (`run_id`): von, nach, Zustand (`pending`, `moving`, `done`, `failed`, `undone`), Fehler, angelegte und entfernte Ordner, Hardlinks, Audiobookshelf vorher und danach (`abs_state`), `undo_of` beim Zurückverschieben, siehe [bibliothek.md](bibliothek.md#umsortieren-up-25) |
| `upgrade_checks` | Was die Automatik „Qualität nachrüsten“ pro Buchordner weiß (Migration 0035): wann sie zuletzt bei den Indexern nachgeschlagen hat (`checked_at`), was dabei herauskam (`outcome`: `wished`, `nothing`), wie viele Releases sicher dieses Buch waren (`hits`) und ob eine Person den Ordner ausgenommen hat (`skip`), siehe [wuensche.md](wuensche.md#qualität-nachrüsten) |
| `chapter_checks` | Ergebnis der Prüfung der Kapitelmarken pro Buch: Zustand (`ok`, `missing`, `broken`, `tracks`), Gründe, Zahl der Kapitel und Länge des Audios, was Audible anbietet (`fit`, `proposal`), eine von Hand genannte ASIN, „so lassen“, wer wann repariert hat und die Kapitel von vorher für „Rückgängig“ (Migration 0031), siehe [kapitel.md](kapitel.md) |
| `import_lists`, `import_list_items` | Leselisten aus Goodreads, Hardcover und Audible pro Person (Quelle, Einstellungen, verschlüsselter Schlüssel, Token oder Audible-Gerät, Stand des Abgleichs) und ihre Einträge (Titel, Autoren, ISBN, ASIN der Quelle, gewählte Ausgabe und wie, Vorschläge, Zustand, Wunsch), siehe [listen.md](listen.md) |
| `notification_deliveries`, `notification_cursors` | Gesendete Benachrichtigungen pro Ereignis, Kanal und Empfänger, und wie weit Verlauf und Jobs gelesen sind, siehe [benachrichtigungen.md](benachrichtigungen.md#ablauf) |
| `service_states` | Was die letzte Prüfung über jeden eingerichteten Dienst wusste (Migration 0045): seit wann er nicht antwortet (`failing_since`), wann der Ausfall gemeldet wurde (`reported_at`), ob er AudioARR ablehnt (`refused`), der Grund und wann er zuletzt da war, siehe [benachrichtigungen.md](benachrichtigungen.md#ausfall-der-dienste) |

## Regeln für den Code

- **Zeitstempel** sind immer UTC mit Zeitzone (`UTCDateTime`). Ein Zeitstempel ohne Zeitzone
  wird beim Speichern abgelehnt.
- **Enums** stehen als lesbarer Wert in einer Textspalte (`StrEnumType`). Ein neuer Wert
  braucht keine Migration. `Language` und `EditionKind` kommen aus `core/types.py`, alle
  anderen stehen in `db/models/enums.py`.
- **Beziehungen** lädt man mit der Abfrage (`selectinload`) oder ausdrücklich
  (`await buch.awaitable_attrs.editions`). Ein stilles Nachladen gibt es mit der asynchronen
  Sitzung nicht.
- **JSON-Spalten** (`narrators`, `files`, `steps`, ...) bemerken Änderungen im Inneren nicht.
  Immer einen neuen Wert zuweisen statt die Liste zu verändern.
- **Download-Links** stehen nur verschlüsselt in der Datenbank
  (`releases.download_url_encrypted`), weil sie einen Passkey oder den API-Key von Prowlarr
  enthalten können. Ver- und entschlüsselt wird mit `app.state.cipher`.
- **Migrationen** bilden eine Kette (aktuell `0001` bis `0041`). Sie importieren keinen
  Anwendungscode. Ein Test prüft, dass Migrationen und Modelle dasselbe Schema beschreiben.
