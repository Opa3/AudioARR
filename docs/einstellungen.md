# Einstellungen und Zugangsdaten

Über Umgebungsvariablen kommt nur, was vor der Datenbank gebraucht wird (Port, Pfade, Logging,
siehe `config.py`). Alles andere wird in der Oberfläche eingetragen und in der Tabelle
`settings` gespeichert: Verbindungen, Pfade, Namensschema und alle Tokens.

## Aufbau

Die Einstellungen sind in Abschnitte gegliedert (`backend/src/audioarr/core/settings/schema.py`):

| Abschnitt | Inhalt | Geheim |
| --- | --- | --- |
| `general` | Bevorzugte Sprache (`default_language`) und Ausweichsprache für Wünsche (`fallback_language`: `none`, `de`, `en`; [wuensche.md](wuensche.md#ausweichsprache)). Beides sind Vorgaben: Eigene Sprachen einer Person gehen für ihre Wünsche vor | – |
| `library` | Bibliotheksordner, Namensschema für Ordner und Dateien, Hardlink oder Kopie, Rechte ([import.md](import.md)) | – |
| `prowlarr` | Adresse, MyAnonamouse-Eintrag (`indexer_id`, leer: beste Priorität), Usenet-Indexer mitsuchen (`usenet`, aus; [usenet.md](usenet.md)) | `api_key` |
| `qbittorrent` | Adresse, Benutzer, Kategorie, Speicherpfad, Pfadzuordnungen | `password`, `api_key` |
| `sabnzbd` | Adresse, Kategorie (`audioarr`), Speicherpfad, Pfadzuordnungen, Aufräumen nach dem Import (`remove_after_import`, an) ([usenet.md](usenet.md)) | `api_key` |
| `audiobookshelf` | Interne Adresse (`url`, für die Verbindung), Öffentliche Adresse (`public_url`, für alle Links „In Audiobookshelf öffnen“, leer = interne Adresse), Bibliothek, Pfadzuordnungen, Abgleich nach dem Import (`match_after_import`, an), Anfragende als Tag (`tag_requesters`, an; Text `requester_tag`, „Angefragt von {name}“, [Bibliothek](bibliothek.md#wer-angefragt-hat-tags-in-audiobookshelf)), Jede Person sieht nur ihre Bücher (`only_own_books`, aus, braucht `tag_requesters`, [Bibliothek](bibliothek.md#jede-person-sieht-nur-ihre-bücher)) | `token` |
| `hardcover` | an/aus, Bandnummern und Werke von Hardcover ([bibliothek.md](bibliothek.md#bandnummern-von-hardcover-ap-032)); Test prüft das Token | `token` |
| `adaptations` | Verfilmungen auf der Seite eines Buchs anzeigen (`enabled`, aus): Titel und Autor des Buchs gehen dann an Wikidata ([verfilmungen.md](verfilmungen.md)) | – |
| `auth` | Admin-Benutzername ([anmeldung.md](anmeldung.md)) | `admin_password_hash`, `api_key_hash`, `session_key` |
| `oidc` | Keycloak: Aussteller, Client-ID, Anzeige, Abmelden bei Keycloak; erlaubte Gruppen und Admin-Gruppen nur bis die Rollen gespeichert sind ([anmeldung.md](anmeldung.md)) | `client_secret` |
| `roles` | Rollen mit ihren Rechten, Zuordnung von Keycloak-Gruppen und -Rollen, Standardrolle; nur über `/api/v1/roles` ([portal.md](portal.md#rollen-und-rechte)) | – |
| `ai` | Anbieter, Adressen, Modelle, Grenzen für Tokens und Kosten ([ki.md](ki.md)) | `ollama_api_key`, `ollama_cloud_api_key`, `anthropic_api_key` |
| `searxng` | an/aus, Adresse (vorbelegt `http://searxng:8080`, der Dienst der Beispiel-Compose), Treffer pro Suche (`max_results`, 8), Seiten pro Aufgabe (`max_pages`, 3) ([websuche.md](websuche.md)) | `api_key` (nur für einen Proxy davor) |
| `search` | automatisch laden, Suchabstand, Suchen pro Stunde, Mindest-Seeder, Freeleech, bevorzugte Quelle (`preferred_protocol`: `torrent`, `usenet`, `none`) | – |
| `upgrades` | Qualität nachrüsten ([wuensche.md](wuensche.md#qualität-nachrüsten)): die ganze Bibliothek von selbst nachrüsten (`automatic`, aus), Bücher pro Tag (`books_per_day`, 5, 1 bis 100), erneut prüfen nach Tagen (`recheck_days`, 30, 7 bis 365), von selbst nur laden, was kein Ratio kostet (`only_free`, an) | – |
| `downloads` | automatische Downloads pro Tag, Mindest-Seedzeit, Seed-Grenzen, Entfernen nach dem Seeden, Erkennung hängender Downloads, optional ersetzt AudioARR sie selbst ([downloads.md](downloads.md#hängende-downloads-selbst-ersetzen)) | – |
| `myanonamouse` | Proxy, angehaltene Downloads wieder starten, Frist für die Seedzeit, Grenze unbefriedigter Torrents mit Reserve, Mindest-Ratio, Freeleech-Wedges ([mam.md](mam.md)); Test liest das Konto | `session_id` |
| `portal` | Wünsche von Nutzern brauchen eine Freigabe (`require_approval`, an); sichere Treffer ohne Freigabe laden (`auto_approve_sure_match`, aus) ab einer Zuordnung von `auto_approve_min_match` Prozent (50 bis 100, Vorgabe 100, [portal.md](portal.md#sichere-treffer-ohne-freigabe)); von selbst nachfragen (`ask_automatically`, an: AudioARR fragt die Person, wenn es ein Buch lange nicht findet oder nur in der anderen Sprache, [portal.md](portal.md#rückfragen-statt-ablehnen)); Vorgaben für Grenzen pro Nutzer: offene Wünsche (`max_open_wishes`, 20) und Wünsche in 7 Tagen (`max_wishes_per_week`, 10), leer = keine Grenze ([portal.md](portal.md#grenzen-pro-nutzer)) | – |
| `notifications` | Adresse für Links; Wochenübersicht an die Admins mit Wochentag und Uhrzeit ([benachrichtigungen.md](benachrichtigungen.md)) | – |
| `admin_push` | Push an die Geräte der Admins an/aus. Hier und in den vier Kanälen darunter: was der Kanal meldet (`groups`, [benachrichtigungen.md](benachrichtigungen.md#was-wohin-geht)) | – |
| `email` | Mailserver, Absender, Admin-Adressen, Mails an Wünschende | `password` |
| `matrix` | Homeserver, Raum | `access_token` |
| `ntfy` | Adresse, Thema | `token` |
| `webhook` | Format (JSON oder Discord) | `url` |
| `hermes` | Chat-Agent ([hermes.md](hermes.md)): Werkzeuge unter `/mcp` (`enabled`, aus), Login der Anfragen (`user`, leer = `hermes`), Eingriffe über den Agenten (`admin_tools`, aus), Löschen (`deletions`, aus), Personen unterscheiden (`people`, aus), Rückmeldungen an den Webhook des Agenten (`webhook_enabled`, `webhook_url`), auch zu Anfragen, die der Agent nicht verfolgt (`all_requests`, aus), Sprache der Rückmeldungen (`language`); Test schickt eine signierte Nachricht | `webhook_secret` |
| `filmarr` | Schwester-App für Filme und Serien ([filmarr.md](filmarr.md)): Adresse (`url`), Öffentliche Adresse für Links (`public_url`, leer = Adresse), Einstellungen an Filmarr weitergeben (`share_settings`, aus, [einstellungen-teilen.md](einstellungen-teilen.md)), Gesehene Filme und Serien in die Vorschläge einbeziehen (`films_in_suggestions`, aus, [vorschlaege-gemeinsam.md](vorschlaege-gemeinsam.md)); Test liest die Version | `api_key` |
| `dashboard` | Gesamtübersicht ([gesamtuebersicht.md](gesamtuebersicht.md)): Seite anzeigen (`enabled`, aus), wie weit „Neu“ zurückreicht (`new_days`, 7, 1 bis 60) | – |
| `settings_search` | Suche in den Einstellungen ([unten](#suche-in-den-einstellungen)): auch in den Einstellungen von Filmarr suchen (`other_app`, aus) | – |
| `ebooks` | E-Books ([ebooks.md](ebooks.md)): anfragen erlauben (`enabled`, aus), E-Book-Ordner (`folder`), Bibliothek in Audiobookshelf (`abs_library_id`), Cover im Hochformat suchen (`portrait_covers`, an) | – |
| `updates` | Update-Hinweis ([updates.md](updates.md)): auf neue Versionen hinweisen (`enabled`, aus); Test liest die Releases und nennt die neueste | `github_token` |
| `hermes_access` | Prüfsumme des Tokens für den Agenten; nur über `/api/v1/hermes/token` | `token_hash` |
| `m4b` | Zeitpunkt der Umwandlung (`timing`: nach dem Import, nach dem Seeden, von Hand), längste Wartezeit in Tagen, immer eine Kopie, Kapitel prüfen lassen, längste Dauer, Sicherungen löschen ([m4b.md](m4b.md#einstellungen-m4b)) | – |

Ein neues Feld oder ein neuer Abschnitt braucht keine Migration, nur einen Standardwert. Ein
Feld vom Typ `SecretStr | None` ist automatisch ein Geheimnis.

## Benutzung im Code

```python
store: SettingsStore = app.state.settings_store

prowlarr = store.current.prowlarr              # ohne Datenbankzugriff
key = prowlarr.api_key.get_secret_value()      # nur dort, wo der Adapter gebaut wird

await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "..."})
abschnitt.public_dump()                        # {"url": "...", "api_key_set": True}
```

- `update` ändert nur die genannten Felder. Bei einem Geheimnis löscht `None` oder ein leerer
  Text den gespeicherten Wert. Wer ein Formular speichert, ohne das Token neu einzugeben, lässt
  das Feld einfach weg.
- `public_dump()` ist die einzige Form, die die API ausgeben darf. Geheimnisse fehlen darin,
  stattdessen sagt `<feld>_set`, ob ein Wert hinterlegt ist.
- Fehler nennen nur Abschnitt und Feld, nie den abgelehnten Wert (`InvalidSettingError.errors`).

## Schutz der Zugangsdaten

- Geheimnisse werden **verschlüsselt** gespeichert (Fernet: AES mit Integritätsprüfung). Der
  Schlüssel liegt in `/config/secret.key` und wird beim ersten Start erzeugt (Rechte `600`).
- Jedes Geheimnis wird beim Laden und beim Speichern für die **Log-Maskierung** angemeldet
  (`register_secret`). Es kann danach in keiner Logzeile und in keinem gespeicherten
  Job-Fehler mehr im Klartext auftauchen.
- Die API gibt Geheimnisse **nie** zurück, auch nicht maskiert.
- Ein Geheimnis geht **nur an den Server, für den es eingegeben wurde** (nächster Absatz).

### Ein Geheimnis bleibt bei seinem Server

Wer eine Adresse ändert, gibt das Geheimnis dazu neu ein, beim Speichern und schon beim Testen.
Sonst könnte jemand mit einem fremden Browser oder dem API-Key eine eigene Adresse eintragen, auf
„Verbindung testen“ drücken und das gespeicherte Token bei sich ablesen. Neu eingeben muss man es,
sobald sich Schema, Name oder Port ändern; ein anderer Pfad auf demselben Server zählt nicht. Fehlt
es, antwortet die API mit 422 am Feld des Geheimnisses.

Welche Adresse zu welchem Geheimnis gehört, steht am Abschnitt in `secret_destinations`
(`core/settings/schema.py`), für die Oberfläche in `sentTo` (`lib/settings/sections.ts`). Ein
Test verlangt für jedes neue Geheimnis einen Eintrag oder eine begründete Ausnahme.

Was das leistet und was nicht: Eine Kopie der Datenbank allein (zum Beispiel eine Sicherung aus
`/config/backups/`, die man zur Fehlersuche weitergibt) enthält keine lesbaren Tokens. Wer den
ganzen Ordner `/config` lesen kann, hat Schlüssel und Datenbank und damit auch die Tokens.

## Sicherung und Verlust des Schlüssels

- `/config` immer als Ganzes sichern: Datenbank und `secret.key` gehören zusammen. Die
  täglichen Sicherungen in `/config/backups/` enthalten beides ([betrieb.md](betrieb.md)).
- Fehlt der Schlüssel oder passt er nicht zur Datenbank, startet AudioARR trotzdem. Die
  betroffenen Tokens gelten dann als nicht gesetzt, das Log nennt sie beim Start, und man trägt
  sie in der Oberfläche neu ein. Alle anderen Einstellungen bleiben erhalten.
- Ist `secret.key` beschädigt, startet AudioARR nicht und nennt die Datei. Sie wird nie
  automatisch überschrieben.

## API

Alles unter `/api/v1/settings`. Ein- und Ausgabemodelle werden aus den Abschnittsklassen gebaut,
ein neues Feld erscheint also ohne Änderung an der API (und in `/api/docs`).

| Aufruf | Zweck |
| --- | --- |
| `GET /settings` | Alle Abschnitte der Oberfläche |
| `GET /settings/{abschnitt}` | Ein Abschnitt |
| `PATCH /settings/{abschnitt}` | Felder ändern. Weggelassene Felder bleiben, ein Geheimnis mit `null` oder `""` wird gelöscht |
| `POST /settings/{prowlarr,qbittorrent,sabnzbd,audiobookshelf,ai}/test` | Verbindungstest |
| `POST /settings/{email,matrix,ntfy,webhook}/test` | Testnachricht ([benachrichtigungen.md](benachrichtigungen.md)) |
| `POST /settings/hermes/test` | Signierte Testnachricht an den Webhook des Chat-Agenten ([hermes.md](hermes.md)) |
| `POST /settings/filmarr/test` | Adresse und API-Key von Filmarr prüfen, nennt die Version ([filmarr.md](filmarr.md)) |
| `POST /settings/ai/models` | Modelle des gewählten KI-Anbieters zur Auswahl |
| `POST /settings/audiobookshelf/libraries` | Buch-Bibliotheken von Audiobookshelf zur Auswahl |
| `POST /settings/prowlarr/indexers` | MyAnonamouse-Einträge in Prowlarr zur Auswahl, beste Priorität zuerst |
| `POST /settings/audible/test` | Audible-Katalog und Audnexus erreichbar (ohne Einstellungen) |
| `GET /settings-search/index?lang=de\|en` | Was die Seiten der Einstellungen enthalten, wie Filmarr es durchsucht ([unten](#suche-in-den-einstellungen)); gehört nicht zu `/settings` |
| `GET /settings-search/other?lang=de\|en` | Was die Einstellungen von Filmarr enthalten, für das Suchfeld; leer, solange die Suche über beide Apps aus ist |

- Sichtbar sind nur die Abschnitte in `EXPOSED_SECTIONS` (`api/v1/settings.py`). Ein neuer
  Abschnitt bleibt verborgen, bis er dort eingetragen ist. `auth` und `oidc` gehören zur
  Anmeldung und stehen bewusst nicht darin, `hermes_access` (Token des Chat-Agenten) zu
  `/api/v1/hermes`.
- Ein Test und die Bibliotheksliste nehmen die Werte des Formulars als Körper, gespeichert oder
  nicht. Was fehlt (etwa ein nicht neu eingegebenes Token), kommt aus den gespeicherten
  Einstellungen (`SettingsStore.preview`). Gespeichert wird dabei nichts.
- Adapter entstehen über `connections.py`. Fehlt etwas, antwortet der Test mit `ok: false` und
  nennt die Felder in `missing`.
- Abgelehnte Werte ergeben HTTP 422 im Format von FastAPI (`detail[].loc`, `detail[].msg`),
  ohne den abgelehnten Wert.

## Oberfläche

Die Seite **Einstellungen** hat Reiter: Verbindungen (Prowlarr, qBittorrent, Audiobookshelf),
Bibliothek (Bibliotheksordner, Namensschema für Ordner und Dateien, Hardlink oder Kopie, Rechte, Sprache neuer Wünsche), Qualitätsprofile, Suche und
Downloads (`search`, `upgrades`, `downloads`), MyAnonamouse (Konto und `myanonamouse`, siehe
[mam.md](mam.md)), Metadaten (Audible-Test, Hardcover, Verfilmungen), KI und Websuche sowie
Benachrichtigungen (die Karte „Was wohin geht“, `admin_push`, `email`, `matrix`, `ntfy`,
`webhook`, `notifications`, siehe [benachrichtigungen.md](benachrichtigungen.md)) und Hermes (`hermes` und das Token für den
Chat-Agenten, siehe [hermes.md](hermes.md)). Jeder
Abschnitt ist ein eigenes Formular mit eigenem Speichern-Knopf.

### Suche in den Einstellungen

Über den Reitern steht ein Suchfeld. Wer „Kategorie“ oder „KI“ tippt, sieht sofort alle
Einstellungen, Bereiche und Seiten, die dazu passen, mit dem Reiter und dem Bereich davor
(„Verbindungen › qBittorrent“) und der ersten Zeile der Hilfe darunter. Ein Klick (oder Enter für
den ersten Treffer) öffnet den Reiter, rollt zur Einstellung, umrandet sie kurz und setzt den
Cursor hinein. Mit dem Pfeil nach unten kommt man in die Trefferliste, Esc leert das Feld.

- **Was gefunden wird:** Name und Hilfetext jedes Felds, die Auswahlmöglichkeiten („Hardlink“),
  Überschrift und Text jedes Bereichs, die Namen der Reiter. Jedes Wort muss einen Wortanfang
  treffen („kat“ findet „Kategorie“), ab drei Buchstaben auch mitten im Wort („pfad“ findet
  „Speicherpfad“). Groß- und Kleinschreibung, Umlaute und Akzente spielen keine Rolle. Der Name
  der Einstellung zählt mehr als ihr Bereich, der mehr als der Hilfetext.
- **Eine Liste für alles:** Die Formulare der Seiten (`SectionForm`) werden Feld für Feld aus
  ihrer Definition gelesen; was eine Seite von Hand zeichnet (Anmeldung, Rollen, Audible-Test),
  steht als Karte in `frontend/src/lib/settings/search/catalog.ts`. `catalog.spec.ts` sieht in
  die Seiten und bricht ab, wenn eine ein Formular zeigt, das dort fehlt. Ein neues Feld mit
  Name (`label`) ist ohne weiteres Zutun auffindbar. Die Anker sind die Ids der Eingaben
  (`<abschnitt>-<feld>`) und der Überschriften (`<abschnitt>-title`); wer die Adresse mit
  `#<anker>` öffnet, landet ebenso an der Stelle.
- **Auch in Filmarr:** Einstellungen → Verbindungen → „Suche in den Einstellungen“ → „Auch in den
  Einstellungen von Filmarr suchen“ (`settings_search.other_app`, **aus**). Mit der Verbindung zu
  Filmarr (oben auf der Seite) und einer Filmarr-Version, die diese Suche kennt, stehen die
  Treffer von dort unter denen von AudioARR, mit der Überschrift „In den Einstellungen von
  Filmarr“. Ein Klick öffnet Filmarr in einem neuen Tab an derselben Stelle (die Öffentliche
  Adresse von Filmarr wird für den Link genommen). Filmarr sucht umgekehrt genauso in AudioARR.
  Aus oder ohne Verbindung wird Filmarr nicht gefragt; antwortet es nicht, nicht erreichbar
  ist, den Key ablehnt oder die Suche noch nicht kennt, sagt eine Zeile unter den Treffern, warum
  die von dort fehlen. Die eigene Suche bleibt davon unberührt.

**Der Vertrag zwischen den Apps** (in Filmarr derselbe, `filmarr/core/settings_search/index.py`):
`GET /api/v1/settings-search/index?lang=de|en` (Admins und API-Key, funktioniert auch bei
ausgeschalteter Suche) antwortet mit `{app, version, entries[]}`. Ein Eintrag ist
`{id, kind (tab|card|field), tab, group, label, text, keywords, path}`; `path` beginnt mit genau
einem `/` (sonst ist der ganze Index ungültig: Schutz davor, dass ein Link den Host wechselt),
Texte werden auf 120/300/600 Zeichen gekürzt, höchstens 2000 Einträge. Die Einträge entstehen
beim Bauen der Oberfläche: `frontend/src/routes/settings-index.json/+server.ts` schreibt beide
Sprachen als `settings-index.json` neben die Oberfläche, das Backend liest die Datei
(`core/settings_search/index.py`), ohne Bau ist der Index leer. So kann die Liste nicht von dem
abweichen, was die Seiten zeigen. `GET /api/v1/settings-search/other` fragt Filmarr dafür (8
Sekunden Zeit) und antwortet mit `state` `off`, `ok`, `not_set_up`, `unreachable`, `refused`,
`outdated` (404: Filmarr kennt die Suche nicht) oder `invalid`, nie mit einem Fehler.

### KI-Anbieter

Abschnitt `ai`, Feld `provider`:

| Anbieter | Felder | Verbindungstest |
| --- | --- | --- |
| `ollama` (eigener Server) | `ollama_url`, optional `ollama_api_key` (Proxy), `ollama_model` | `/api/version`, Modell in `/api/tags` |
| `ollama_cloud` (Abo bei ollama.com) | `ollama_cloud_api_key`, `ollama_cloud_model` | Key über `/api/balance` (zeigt das Guthaben im Abo), Modell in `/api/tags` |
| `anthropic` (Claude API) | `anthropic_api_key`, `anthropic_model` (leer: `claude-opus-5-5`) | Key und Modell über `/v1/models/{modell}` |
| `gemini` (Google AI Studio) | `gemini_api_key`, `gemini_model` (leer: `gemini-flash-latest`) | Key und Modell über `/v1beta/models/{modell}` |
| `deepseek`, `moonshot` (Kimi), `qwen`, `zai` (GLM), `openrouter`, `groq`, `mistral`, `xai`, `openai` | `{anbieter}_api_key`, `{anbieter}_model` (DeepSeek leer: `deepseek-chat`) | Guthaben (DeepSeek, Kimi, OpenRouter) und Modell in `/models` |
| `openai_compatible` (eigene Adresse) | `openai_compatible_url`, optional `openai_compatible_api_key`, `openai_compatible_model` | Modell in `/models`, ohne Liste eine Anfrage mit einem Token |

`fallback_providers`: bis zu drei weitere Anbieter, die der Reihe nach gefragt werden, wenn der
gewählte einen Fehler meldet (Einzelheiten in [ki.md](ki.md#ersatz-bei-fehlern)). Ihre Felder
erscheinen in der Oberfläche, sobald sie als Ersatz gewählt sind.

- Adapter: `integrations/ai/ollama.py`, `integrations/ai/claude.py`,
  `integrations/ai/gemini.py` und `integrations/ai/openai_compat.py` (Schnittstelle
  `AiClient` in `integrations/ai/base.py`), gebaut über `connections.build_ai_client`. Ollama Cloud spricht dieselbe API wie ein eigener
  Server, unter `https://ollama.com`, mit dem Key als `Authorization: Bearer`.
- Modellnamen wie auf ollama.com (`gpt-oss:120b`). Den Zusatz `-cloud` braucht nur ein lokaler
  Server, der Cloud-Modelle durchreicht; der Test weist darauf hin.
- Der Test erzeugt keine Antwort und kostet nichts. `/api/balance` erlaubt 10 Abfragen pro
  Minute. Fehlt der Endpunkt, prüft eine Anfrage mit einem einzigen Ausgabe-Token den Key.
- Das Modellfeld bietet die Liste des Anbieters an („Modelle laden“, nach erfolgreichem Test
  automatisch) und warnt bei einem Namen, den der Anbieter nicht kennt.
- Grenzen für Tokens pro Tag, Kosten pro Monat und Ausgabe pro Antwort gelten für alle
  Anbieter. Was die KI tut und wie sie abgesichert ist: [ki.md](ki.md).

Die Qualitätsprofile kommen nicht aus dem Settings-Speicher, sondern aus
`/api/v1/quality-profiles` ([wuensche.md](wuensche.md)). Die Seite legt Profile an, ändert und
löscht sie und macht eines zum Standard. Formate stehen in der Reihenfolge, in der sie
bevorzugt werden; nicht aufgeführte werden abgelehnt.

- Welche Felder ein Abschnitt zeigt, steht in `frontend/src/lib/settings/sections.ts`. Felder,
  die das Backend liefert, die Oberfläche aber noch nicht kennt, erscheinen unter „Weitere
  Einstellungen“ mit ihrem Feldnamen (Text, Zahl, Schalter, Geheimnis).
- Adressen und Zahlengrenzen prüft schon der Browser und meldet sie übersetzt. Alles andere
  prüft das Backend, dessen Meldungen sind Englisch. Bei Grenzen wie der Seed-Ratio heißt ein
  leeres Feld „keine Grenze“.
- Geheimnisse zeigen nur „hinterlegt“ oder „nicht hinterlegt“. Ein leeres Feld lässt den
  gespeicherten Wert unverändert, „Entfernen“ löscht ihn beim Speichern.
- „Verbindung testen“ prüft die Werte im Formular, auch ungespeicherte.
- Die Bibliothek von Audiobookshelf wird aus einer Liste gewählt, die Audiobookshelf selbst
  liefert. Darunter steht, unter welchem Ordner Audiobookshelf sie sieht, als Hilfe für die
  Pfadzuordnung.
