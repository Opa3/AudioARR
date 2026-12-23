# Vom Wunsch bis in die Bibliothek

Diese Seite beschreibt, wie ein Wunsch ohne Zutun gesucht und geladen wird (AP-141, AP-045),
wie AudioARR Downloads in qBittorrent verfolgt (AP-051), fehlgeschlagene Releases sperrt
(AP-047), was bei VPN-Ausfall und nicht erreichbarem qBittorrent passiert (AP-054), wann es
Downloads nach dem Seeden entfernt (AP-053) und wie ein fertiger Download in
die Bibliothek kommt und in Audiobookshelf geprüft wird (AP-063, AP-067, Ablauf-Teil von
AP-144).

Code: `backend/src/audioarr/jobs/pipeline.py` und `jobs/importing.py` (Jobs),
`core/downloads.py` (Download starten, verfolgen, aufräumen), `core/blocklist.py`
(Sperrliste), `core/imports.py` (Import-Auftrag, Katalogdaten, Prüfung), API in
`api/v1/releases.py`, `api/v1/downloads.py`, `api/v1/imports.py`, `api/v1/blocklist.py`,
`api/v1/history.py`. Die Dateiarbeit selbst beschreibt [import.md](import.md).

Usenet-Releases gehen statt an qBittorrent an SABnzbd. Was dort anders ist (kein Seeding,
Fehlschlag sperrt und sucht neu, Aufräumen nach dem Import), steht in [usenet.md](usenet.md).

## Ablauf

```text
Wunsch angelegt ──> search.wish ──> sicherer Treffer? ── ja ──> Download in qBittorrent
                       │                  │ nein                      │
                       │                  └─> not_found, wartet       └─> downloads.poll (jede Minute)
                       │                                                    │ fertig
search.missing (alle 30 Minuten) sucht offene Wünsche erneut               └─> import.run
                                                                                   │
                                          fulfilled <── import.verify <── im Bibliotheksordner
```

| Job | Wann | Was |
| --- | --- | --- |
| `search.wish` | Beim Anlegen eines Wunschs (Buch oder jeder fehlende Band einer Serie), bei „Erneut versuchen“, nach einem verschwundenen Download | Sucht, bewertet, lädt den besten **sicher zugeordneten** Treffer, wenn `search.automatic` an ist. Ein Wunsch für ein angekündigtes Buch wird nicht gesucht, er wartet auf den Erscheinungstag ([wuensche.md](wuensche.md#angekündigte-bücher)) |
| `search.missing` | Alle 30 Minuten und beim Start | Stellt Suchen für offene Wünsche ein, die länger als `search.interval_hours` nicht gesucht wurden. Höchstens halb so viele wie `max_searches_per_hour` auf einmal. Angekündigte Bücher (Erscheinungstag in der Zukunft) lässt er bis zum Erscheinungstag liegen, an dem Tag startet er ihre erste Suche |
| `downloads.poll` | Jede Minute | Fragt qBittorrent einmal nach allen eigenen Downloads und gleicht den Stand ab. Ohne laufende Downloads fragt er nicht |
| `import.run` | Für jeden fertigen Download, nach einer Entscheidung | Analysiert den Download, plant den Zielordner, legt das Buch in die Bibliothek |
| `import.verify` | Nach dem Import | Stößt den Scan in Audiobookshelf an, wartet, bis das Buch am richtigen Platz erscheint, und lässt es dann bei Audible abgleichen |

Die Suche wird im selben Datenbankvorgang eingestellt wie der Wunsch: Es gibt sie genau dann,
wenn der Wunsch gespeichert ist. Läuft für einen Wunsch schon eine Suche, wird keine zweite
eingestellt.

## Was der Wunsch zeigt

| Lage | Status | Meldung (Beispiel) |
| --- | --- | --- |
| Prowlarr oder qBittorrent nicht eingerichtet | `pending` | „Wartet: Prowlarr is not configured: url missing“ |
| Suchgrenze pro Stunde erreicht | `pending` | „Wartet auf die Suchgrenze“, der Job läuft später von selbst |
| Kein passender Treffer | `not_found` | „Kein passendes Release gefunden, es wird später erneut gesucht“ |
| Treffer, aber keiner sicher | `not_found` | „2 mögliche Treffer, keiner sicher zugeordnet. Bitte von Hand auswählen.“ |
| Sicherer Treffer, automatisches Laden aus | `not_found` | „Passendes Release gefunden, automatisches Laden ist aus“ |
| Nur die Ausgabe in der [Ausweichsprache](wuensche.md#ausweichsprache) hat einen sicheren Treffer, automatisches Laden aus | `not_found` | „Passendes Release der englischen Ausgabe „Dune“ gefunden, automatisches Laden ist aus“ |
| Die KI schlägt eine Ausgabe zum Ausweichen vor | `not_found` | „Kein passendes Release gefunden, es wird später erneut gesucht. Vorschlag: auf die englische Ausgabe „The Martian“ ausweichen.“ |
| Tagesgrenze erreicht, Seed-Schutz oder Download-Programm nicht erreichbar | `pending` | „Gefunden, wartet: Tagesgrenze …“; wer kein Admin ist, liest „Gefunden, der Download startet später“ |
| Lädt | `downloading` | „Lädt (40 %): …“, nach `stalled_hours` ohne Fortschritt „Hängt bei 40 % seit über 24 Stunden“ |
| In der Warteschlange oder pausiert | `downloading` | „Wartet in der Warteschlange (0 %): …“ oder „Pausiert (40 %): …“ |
| Hing über `heal_after_hours` (nur mit „Hängende Downloads selbst ersetzen“) | `not_found` | „Der Download hing über 48 Stunden bei 40 %. Das Release ist gesperrt, es wird erneut gesucht.“ ([Abschnitt](#hängende-downloads-selbst-ersetzen)) |
| qBittorrent ohne Netz (VPN getrennt) | `downloading` | „Wartet: qBittorrent hat keine Verbindung (VPN getrennt?). Stand 40 %: …“ |
| qBittorrent über 5 Minuten nicht erreichbar | `downloading` | „Wartet: qBittorrent ist seit 12 Minuten nicht erreichbar. Letzter Stand 40 %: …“ |
| qBittorrent meldet einen Fehler | `needs_attention` | „qBittorrent meldet einen Fehler: …“ |
| Download fertig | `importing` | „Download fertig, wird importiert“, dann „Download wird geprüft“ |
| Import braucht eine Entscheidung | `needs_attention` | „Import braucht eine Entscheidung: Die Laufzeit weicht stark vom Katalog ab (…)“ |
| Download unbrauchbar (Programm, Archiv, keine Audiodateien) | `not_found` | „Download unbrauchbar (…). Das Release ist gesperrt, es wird erneut gesucht.“ |
| Drei Downloads des Wunschs fehlgeschlagen | `needs_attention` | „3 Releases sind fehlgeschlagen und gesperrt. Bitte das nächste Release von Hand auswählen.“ |
| Im Bibliotheksordner | `importing` | „Im Bibliotheksordner, Audiobookshelf wird geprüft“ |
| Audiobookshelf zeigt es anders oder gar nicht | `needs_attention` | „Audiobookshelf zeigt das Buch anders als erwartet: Band 3 statt 2“ |
| Fertig | `fulfilled` | „In der Bibliothek: Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt“ |

## Download starten (`grab`)

- Nur für offene Buchwünsche, und nur ein laufender Download pro Wunsch.
- Automatische Downloads zählen gegen `downloads.max_grabs_per_day` (24 Stunden rückwärts).
  Eine Auswahl von Hand zählt nicht und darf auch abgelehnte Treffer nehmen.
- Vor jedem Download von MyAnonamouse prüft `MamGuard` die Grenze unbefriedigter Torrents und
  die Ratio und setzt, wo eingestellt, einen Freeleech-Wedge ein ([mam.md](mam.md)). Ein
  automatischer Download, der warten muss, lässt den Wunsch offen („Gefunden, wartet: …“).
- AudioARR legt die Kategorie an (mit `save_path`, wenn gesetzt), fügt den Download mit dem
  Tag `audioarr` hinzu und gibt die Seed-Grenzen an qBittorrent weiter.
- Frühere Downloads desselben Wunschs mit Fehler werden dabei samt Dateien entfernt und ihr
  Release gesperrt.
- Erst wenn qBittorrent den Download angenommen hat, steht der Wunsch auf `downloading`, und
  nur, wenn er noch offen ist. Wer ihn in diesem Moment zurückzieht oder abbricht, setzt sich
  durch: Der Wunsch bleibt abgebrochen, der Download wird nur verfolgt, damit `downloads.poll`
  ihn samt Dateien wieder entfernt. Im Verlauf steht dann kein `release.grabbed`, und eine
  Auswahl von Hand antwortet mit 409.

## Einen fertigen Download ersetzen

Ein Wunsch hat höchstens einen laufenden Download. Liegt der Download schon fertig im
Download-Ordner und sein Import wartet auf eine Entscheidung (`needs_attention`), lehnt `grab`
jeden anderen Treffer ab: „Für diesen Wunsch liegt schon ein fertiger Download bereit“. Das
schützt davor, aus Versehen einen zweiten Download neben den ersten zu stellen.

Wer den fertigen Download ausdrücklich gegen einen anderen Treffer tauschen will, sendet
`POST /api/v1/releases/{id}/grab` mit `{"replace": true}`. Die Oberfläche tut das bei
„Stattdessen laden“ in der Trefferliste, nach einer Rückfrage. Was dabei geschieht:

- **Nur von Hand.** Automatische Downloads ersetzen nie etwas; `replace` gilt nur für die
  Auswahl durch eine Person.
- **Nur ein fertiger Download.** Läuft er noch, oder arbeitet ein Import gerade an ihm
  (`pending`, `analyzing`, `importing`, `verifying`, `converting`), antwortet `grab` mit 409.
  Derselbe Treffer, der schon geladen ist, lässt sich nicht noch einmal laden: Ob er trotz
  seiner Probleme importiert wird, entscheidet die Person bei der Entscheidung zum Import
  ([Oberfläche](oberflaeche.md)).
- **Die wartenden Importe enden** („Ersetzt durch …“), und das alte Release kommt auf die
  Sperrliste, damit die nächste Suche es nicht wieder nimmt.
- **Die Dateien gehen mit**, wenn das nichts kaputt macht: gleicher Client, Mindest-Seedzeit
  erreicht ([mam.md](mam.md)), und kein anderer Wunsch importiert aus demselben Download
  (Sammel-Release). Sonst bleibt der Download im Client, gehört keinem Wunsch mehr (`wish_id`
  leer), und `downloads.poll` entfernt ihn nach dem Seeden wie jeden anderen. Das schützt
  einen Torrent vor einem Hit & Run.
- Im Verlauf des Wunschs steht `download.replaced` mit dem Urheber.

## Verfolgen (`downloads.poll`)

AudioARR sieht nur seine eigene Kategorie und nur Downloads, die es selbst gestartet hat.

| qBittorrent meldet | AudioARR tut |
| --- | --- |
| Fortschritt | Übernimmt Zustand, Fortschritt, Pfade, Ratio und Seed-Zeit |
| Fertig (seeding oder completed) | Legt einen Import-Auftrag (`import_jobs`, Status `pending`) an, Pfad über die Pfadzuordnungen von qBittorrent in AudioARRs Sicht übersetzt. Wunsch `importing` |
| Fehler | Wunsch `needs_attention`; eine neue Auswahl räumt den kaputten Download weg |
| Download verschwunden, bevor er fertig war | Nach 10 Minuten ohne den Download (`MISSING_GRACE`): Release gesperrt („Gesperrt nach einem Fehlversuch“), Wunsch `not_found`, neue Suche |
| Download verschwunden, nachdem er fertig war | Nur als `missing` vermerkt; der Import hat die Dateien schon oder bekommt sie aus dem Ordner |
| Wunsch abgebrochen, Download nicht fertig | Download samt Dateien entfernt |
| Download liegt in einer anderen Kategorie (Einstellung geändert oder von Hand verschoben) | Er wird dort weiterverfolgt und importiert, gilt also nicht als verschwunden. Entfernt wird er von dort nie |

## Fehlerfälle (AP-054)

| Fall | Woran AudioARR ihn erkennt | Was passiert |
| --- | --- | --- |
| qBittorrent nicht erreichbar (Container aus, VPN-Container aus, falsches Passwort) | Der Abruf scheitert | Downloads behalten ihren Stand, nichts wird gesperrt oder neu gesucht. Nach 5 Minuten zeigen ladende Wünsche „Wartet: qBittorrent ist seit … nicht erreichbar“. Sobald qBittorrent antwortet, geht es weiter. Den Ausfall meldet die Überwachung aller Dienste (`service.down`, `service.up`, [benachrichtigungen.md](benachrichtigungen.md#ausfall-der-dienste)); Einträge `download_client.unreachable`/`reachable` im Verlauf stammen aus Versionen bis 0.16.0 |
| VPN getrennt, qBittorrent läuft | `connection_status` von `transfer/info` ist `disconnected` (das, was die Statusleiste von qBittorrent zeigt) | Laufende Downloads zählen nicht als hängend, die Uhr für `stalled_hours` steht. Wunsch zeigt „Wartet: qBittorrent hat keine Verbindung (VPN getrennt?)“. Verlauf `download_client.disconnected`, später `download_client.connected` |
| `firewalled` | Statusleiste zeigt eingeschränkte Verbindung | Nichts Besonderes: Downloads laufen, oft langsamer |
| Torrent in qBittorrent gelöscht | Der Download fehlt in der Liste der Kategorie | 10 Minuten Schonfrist, weil qBittorrent beim Start kurz eine leere Liste zeigt. Taucht er wieder auf, läuft alles weiter. Sonst: nicht fertig → gesperrt und neu gesucht, fertig → nur vermerkt |

`GET /api/v1/downloads/clients` zeigt dasselbe für jeden Client (qBittorrent, SABnzbd).
`GET /api/v1/downloads/client` zeigt, was der letzte Abruf über qBittorrent wusste
(`reachable`, `error`, `unreachable_since`, `connection`, `checked_at`). Der Stand liegt nur im
Speicher; ohne verfolgte Downloads fragt AudioARR qBittorrent nicht, dann bleibt `checked_at`
leer oder alt. Die Downloadliste trägt `missing_since`, solange ein Download nicht zu sehen ist.

## Hängende Downloads selbst ersetzen

Ein Download, der nicht vorankommt, zeigt am Wunsch „Hängt bei 40 % seit über 24 Stunden“
(`downloads.stalled_hours`) und wartet auf eine Person. Wer das nicht jedes Mal selbst lösen
will, schaltet unter Einstellungen → Downloads und Seeding **„Hängende Downloads selbst
ersetzen“** ein (`downloads.heal_stalled`, **standardmäßig aus**). Dann gilt:

- **Wann.** Ein Download, der laden soll (`downloading` oder `stalled`), hat seit
  `downloads.heal_after_hours` (Standard 48) keinen Fortschritt gemacht, und der Wunsch steht auf
  `downloading`. Wartet der Download im Client in der Warteschlange, ist er angehalten oder wird
  geprüft, zählt das nicht; seine Uhr beginnt neu, wenn er zu laden anfängt. Ohne Netz im Client
  („VPN getrennt“) steht die Uhr ebenfalls. Auch eine Lücke zählt nicht: War der Client nicht
  erreichbar oder lief AudioARR nicht, und ist der Download mehr als 15 Minuten nicht
  nachgesehen worden (`UNOBSERVED`), beginnt die Uhr beim nächsten Blick neu. Ein Wunsch, der
  auf „Eingriff nötig“ steht (zum Beispiel nach einem Fehler des Clients), wird nicht ersetzt:
  da entscheidet eine Person.
- **Was.** Wie nach einem fehlgeschlagenen Download: Das Release kommt auf die Sperrliste, der
  Wunsch steht auf `not_found`, und `downloads.poll` stellt sofort eine neue Suche ein. Nach drei
  gesperrten Releases eines Wunschs ([Sperrliste](#sperrliste-und-fehlversuche-ap-047)) wählt
  eine Person das nächste von Hand.
- **Die Dateien gehen mit**, außer bei einem Torrent mit Seed-Pflicht (MyAnonamouse, siehe
  [mam.md](mam.md)), der schon Daten hat: ihn zu entfernen, wäre ein Hit & Run. Er bleibt in
  qBittorrent, gehört keinem Wunsch mehr (`wish_id` leer), wird nie importiert und nach dem
  Seeden wie jeder andere entfernt, falls er doch noch fertig wird. Wird er nie fertig, bleibt
  er stehen und muss von Hand gelöscht werden; die Meldung sagt das. Ein Torrent ohne Daten und
  ein Usenet-Auftrag gehen immer samt Dateien. Verweigert der Client das Entfernen, bleibt alles
  wie es war, und der nächste Lauf versucht es noch einmal.
- **Die Meldung.** Im Verlauf des Wunschs steht `download.healed` („Hängender Download ersetzt …“,
  mit `kept` in den Daten), es geht als Fehler-Meldung an die Admin-Kanäle ([benachrichtigungen.md](benachrichtigungen.md))
  und als „Problem“ an Hermes ([hermes.md](hermes.md)).

Gewählte Regeln: 48 Stunden als Standard, damit ein
langsamer Torrent in Ruhe fertig werden darf; „hat Daten“ heißt Fortschritt über 0 %; ein
gesperrtes Release wird auch dann nie wieder genommen, wenn es später doch lief. Bei einem
Sammel-Release (mehrere Bände) wird nur der Wunsch neu gesucht, der es geladen hat; die anderen
Bände folgen mit der nächsten regulären Suche.

## Sperrliste und Fehlversuche (AP-047)

Ein Release kommt auf die Sperrliste (`release_blocks`, Code `core/blocklist.py`), wenn

- qBittorrent einen Fehler meldet und eine neue Auswahl den Download wegräumt,
- der Download aus qBittorrent verschwindet, bevor er fertig ist,
- der Import ihn als unbrauchbar erkennt (Programm, Archiv, keine Audiodateien, …),
- jemand ihn von Hand sperrt (`POST /api/v1/blocklist`), zum Beispiel eine Fälschung.

Gesperrt wird über Indexer und GUID und zusätzlich über den Info-Hash, damit derselbe Torrent
unter neuer Kennung nicht durchrutscht. Die Sperre gilt für jeden Wunsch, auch für einen neuen
Wunsch desselben Buchs. Gesperrte Treffer erscheinen weiter in der Suche, abgelehnt mit
„Gesperrt nach einem Fehlversuch“; von Hand lassen sie sich trotzdem wählen.

Nach drei fehlgeschlagenen Downloads eines Wunschs (`MAX_FAILED_ATTEMPTS`) lädt AudioARR für
ihn nichts mehr von selbst: Der Wunsch braucht Aufmerksamkeit, jemand wählt das nächste Release.
Von Hand gesperrte Releases zählen nicht als Fehlversuch. Wird eine Sperre aufgehoben
(`DELETE /api/v1/blocklist/{id}`), zählt auch der Fehlversuch nicht mehr.

## Seeden und Aufräumen

- Seed-Grenzen an qBittorrent: `seed_ratio_limit` und `seed_time_limit_hours`. Verlangt der
  Tracker mehr (Prowlarr liefert `minimum_ratio` und `minimum_seed_time_seconds`), gilt der
  Tracker.
- Nie vor `min_seed_hours` (72 Stunden für MyAnonamouse) oder der Mindest-Seedzeit des Trackers
  entfernt. Der Wert steht pro Download in `min_seed_seconds`.
- Die Ratio-Grenze bekommt qBittorrent erst, wenn die Mindest-Seedzeit erreicht ist; vorher
  angehaltene Downloads startet AudioARR wieder, und droht ein Hit & Run, warnt es
  ([mam.md](mam.md)).
- AudioARR entfernt einen Download nur, wenn `remove_when_done` an ist, die Mindest-Seedzeit
  erreicht ist, eine der Grenzen erreicht ist **und** der Import abgeschlossen ist (bei einem
  Sammel-Release: mindestens einer abgeschlossen und keiner mehr in Arbeit). Sonst bleibt er in
  qBittorrent.

## Import und Prüfung

`import.run` arbeitet einen `import_jobs`-Eintrag ab:

1. **Was ist es?** Titel, Autoren, Serie und Band, Sprache kommen aus dem Katalog, nicht aus
   dem Release-Namen. Ausgabe: die am Import-Auftrag, sonst die festgelegte des Wunschs, sonst
   die beste nach Profil. Cover und Kapitel holt der Job vorher aus dem Netz (beides darf
   fehlen). Ordnernamen aus dem Katalog (`folder_name` an Autor, Serie, Buch) gewinnen.
2. **Analysieren und planen** mit `core.importer` in einem Thread. Der Plan wird in
   `import_jobs.result.plan` gespeichert, die Oberfläche zeigt daraus Probleme und Warnungen.
3. **Probleme:** Ist der Download an sich unbrauchbar (Programm, Archiv, Verknüpfung,
   unvollständig, keine oder kaputte Audiodateien, Video), wird das Release gesperrt und neu
   gesucht. Alles andere wartet auf eine Entscheidung (`needs_attention`). Bestätigbare Probleme
   lassen sich mit `POST /api/v1/imports/{id}/run` und `accept` freigeben; nach einer Korrektur
   im Katalog genügt derselbe Aufruf ohne `accept`.
4. **Ausführen:** Hardlink, sonst Kopie, dann ein `rename` an den Platz. Platten- oder
   Schreibfehler werden bis zu dreimal versucht.
5. **Merken:** Eine `library_items`-Zeile (`managed`), und die Ordnernamen gehen in den Katalog
   zurück (nur leere Felder, nur bei Autor/Serie/Band bzw. Autor/Buch). So landet der nächste
   Band derselben Serie im selben Ordner, auch wenn die Vorlage später geändert wird.

`import.verify` stößt einen Scan der Bibliothek in Audiobookshelf an und fragt alle 20 Sekunden
mit dem relativen Pfad nach dem Buch (`find_item_by_rel_path`). Erscheint es mit dem Titel, der
Serie und der Bandnummer aus dem Katalog, ist der Wunsch erfüllt und `abs_item_id` gemerkt.
Zeigt Audiobookshelf es anders, oder nach 10 Minuten gar nicht, braucht der Wunsch Aufmerksamkeit.
Ohne eingerichtetes Audiobookshelf (Adresse, Token, Bibliothek) ist der Wunsch nach dem Import
erfüllt, mit dem Hinweis „nicht geprüft“.

Danach lässt AudioARR Audiobookshelf das Buch bei Audible abgleichen, wie „Treffer“ im
Bearbeiten-Dialog (`POST /api/items/{id}/match`, Anbieter `audible.de` für deutsche, `audible`
für englische Ausgaben). Gesucht wird nur über die ASIN der importierten Ausgabe, damit der
Abgleich nicht bei einer anderen Ausgabe landet (gekürzt, Hörspiel). Ob vorhandene Angaben und
das Cover überschrieben werden, entscheidet die Einstellung „Prefer matched metadata“ in
Audiobookshelf; ohne sie füllt der Abgleich nur leere Felder. Das Ergebnis steht als Schritt
`match` am Import. Ein fehlgeschlagener Abgleich ändert nichts daran, dass der Wunsch erfüllt
ist. Abschalten: `audiobookshelf.match_after_import`. Ohne ASIN gibt es keinen Abgleich. Das
Token braucht das Recht, Einträge zu ändern; ein Admin-Token hat es.

Erst ein abgeschlossener Import erlaubt es, den Download nach dem Seeden zu entfernen.

Ein abgeschlossener Import erfüllt außerdem andere offene Wünsche für dasselbe Buch, die gerade
nichts tun (`pending`, `not_found`), zum Beispiel nach einem Import von Hand ohne Wunsch.
Upgrade-Wünsche bleiben offen.

## Sammel-Releases (AP-049)

Ein Sammel-Release wird für einen Wunsch geladen (Bewertung in
[suche.md](suche.md#sammel-releases-ap-049)), bringt aber die anderen Bände mit:

- **Während des Downloads** sucht AudioARR für die Wünsche der anderen enthaltenen Bände nicht
  selbst. Sie warten mit „Kommt mit dem Sammel-Release: …“.
- **Wenn er fertig ist**, sucht AudioARR die Teile des Downloads: unter einzelnen Hüllordnern
  jeden Ordner mit Audiodateien und jede Audiodatei („01 - Drohende Schatten/“, „Band 2.m4b“).
  Versteckte Einträge und Verknüpfungen zählen nicht. Mehr lose Audiodateien, als das
  Sammel-Release Bände hat, sind die Tracks eines Buchs und keine Bände.
- **Welcher Teil welcher Band ist**, sagt die Nummer mit einem Wort wie „Band“, „Book“, „Teil“,
  sonst die führende Nummer, sonst die einzige Nummer im Namen, die einer der Bände ist; oder
  der Titel des Bands. CD- und Kapitelnummern („CD 1“) zählen nicht. Widersprechen sich Nummer
  und Titel („02 - Drohende Schatten“) oder passen zwei Teile auf einen Band, bleibt der Teil
  liegen, statt geraten zu werden.
- **Importiert** wird jeder erkannte Teil, für den ein Wunsch wartet (`pending`, `searching`,
  `not_found`; Upgrade-Wünsche nicht), als eigener Import mit dem Teil als Quelle. Ein Band
  ohne Wunsch bleibt im Download. Ist der Band des Wunschs, der geladen hat, nicht zu erkennen,
  braucht dieser Wunsch Aufmerksamkeit (von Hand importieren über „Vorhandene Downloads“ oder
  ein anderes Release wählen). Die anderen Wünsche suchen dann wieder selbst.
- Der Verlauf nennt die gefundenen Teile und welcher Teil für welchen Wunsch importiert wird.

Ein Sammel-Release, dessen Bände nicht getrennt sind (alle Kapitel aller Bände in einem
Ordner), hat keine Teile und braucht Aufmerksamkeit.

## Vorhandene Downloads übernehmen (AP-056)

Hörbücher, die schon vor AudioARR oder von Hand geladen wurden, liegen im selben
Download-Ordner. Die Seite **Vorhandene Downloads** (Aktivität, `/activity/existing`) listet
sie, eine Person sagt, welches Buch ein Eintrag ist, und AudioARR importiert ihn wie einen
eigenen Download (`core/download_folder.py`). Die Dateien im Download-Ordner werden nur gelesen;
mit Hardlinks bleibt der Torrent weiter seedbar.

- **Welche Ordner:** die lokalen Seiten der Pfadzuordnungen von qBittorrent und der Speicherort
  der Kategorie. Liegt der Speicherort in einer Pfadzuordnung (`/downloads/audioarr` in
  `/downloads`), wird nur die äußere gelistet, denn dort liegen die älteren Downloads. Wer
  ältere Downloads außerhalb davon hat, legt dafür eine Pfadzuordnung an. Nie gelistet wird
  etwas in der Bibliothek, und symbolische Verknüpfungen führen nicht aus dem Download-Ordner
  heraus.
- **Was pro Eintrag:** Ordner und einzelne Audiodateien direkt im gewählten Ordner, mit Zahl
  und Größe der Audiodateien darunter und der Zahl der Unterordner (eine Kategorie oder eine
  Serie öffnet man, statt sie als ein Buch zu importieren). Pro Eintrag werden höchstens 2.000
  und pro Ordner höchstens 50.000 Dateien angesehen, versteckte Einträge gar nicht.
- **Ausgeblendet** sind Einträge ohne Audiodateien und solche, die der Release-Parser für Film,
  Comic oder E-Book hält. „Auch Ordner ohne Hörbuch zeigen“ zeigt sie.
- **Was AudioARR weiß:** der letzte Import aus genau diesem Pfad mit seinem Stand, ob es ein
  eigener Download von AudioARR ist (der importiert sich selbst), und als Vorschlag ein offener
  Wunsch, auf dessen Buch der Name passt: alle wichtigen Wörter des Titels und der Nachname
  eines Autors kommen im Namen vor, und die Sprache im Namen widerspricht nicht. Importiert wird
  nur auf Knopfdruck.
- **Zuordnen:** „Als Wunsch … importieren“ (Vorschlag), „Als B0… importieren“ (ASIN im Namen),
  oder „Buch bei Audible suchen“ mit Titel und Autor aus dem Namen vorbelegt. Ein Treffer von
  Audible kommt in den Katalog und wird als diese Ausgabe importiert (`edition_asin`).

## API

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/releases/{id}/grab` | Diesen Treffer laden (Auswahl von Hand), optional `{"replace": true}`. 409, wenn der Wunsch abgeschlossen ist, schon ein Download läuft, der Treffer selbst schon geladen ist, ein fertiger Download ohne `replace` bereitliegt oder qBittorrent fehlt. Mit `replace` ersetzt der Treffer einen fertigen Download, dessen Import auf eine Entscheidung wartet (siehe [Ersetzen](#einen-fertigen-download-ersetzen)) |
| `POST /api/v1/wishes/{id}/retry` | Fehlgeschlagenen oder abgebrochenen Buchwunsch wieder öffnen und suchen. 409 mit `wish_id`, wenn inzwischen ein anderer Wunsch offen ist |
| `GET /api/v1/downloads?include_removed=&wish_id=` | Downloads, neueste zuerst, mit Buchtitel und Wunschstatus |
| `GET /api/v1/downloads/client` | Erreichbarkeit und Netzverbindung von qBittorrent beim letzten Abruf |
| `GET /api/v1/imports?status=&wish_id=`, `GET /api/v1/imports/{id}` | Import-Aufträge mit Zielordner, Problemen und Warnungen (Code, deutscher Text, `overridable`), Schritten |
| `GET /api/v1/imports/{id}/review` | Alles für die Entscheidung über einen angehaltenen Import: Katalog (Titel, Sprecher, Sprache, Laufzeit, Fassung), die Dateien (Anzahl, Größe, Laufzeit, Formate, Bitrate, Album und Sprache aus den Tags), Abweichung der Laufzeit, der Download mit Seedstand und sein Treffer, `replaceable`. Liest nur; ein Plan aus einer älteren Version nennt nur Dateizahl, Größe und die Laufzeit aus dem Problem |
| `POST /api/v1/imports/{id}/run` | Erneut ausführen, optional `{"accept": ["runtime_mismatch"]}` und `book_id`/`edition_id`, wenn die Dateien ein anderes Buch sind. 409 bei nicht bestätigbaren Codes oder laufendem bzw. fertigem Import |
| `POST /api/v1/imports` | Import von Hand: `{"source_path": "...", "wish_id": 3}`, `book_id` (optional `edition_id`) oder `edition_asin` (wird bei Audible nachgeschlagen und in den Katalog übernommen), dazu optional `accept`. Nur Pfade unterhalb des Download-Ordners von qBittorrent (Speicherort oder lokale Seite einer Pfadzuordnung), nie in der Bibliothek |
| `GET /api/v1/imports/existing?path=&everything=` | Vorhandene Downloads in einem Download-Ordner (ohne `path` der erste): Einträge mit Audiodateien, Größe, Unterordnern, gelesenem Namen, letztem Import, eigenem Download und Wunsch-Vorschlag. `everything=true` zeigt auch Einträge ohne Hörbuch. 409 für Ordner außerhalb der Download-Ordner, in der Bibliothek oder die es nicht gibt |
| `GET /api/v1/blocklist?wish_id=&book_id=` | Gesperrte Releases, neueste zuerst, mit Grund und Buchtitel |
| `POST /api/v1/blocklist` | Release von Hand sperren: `{"release_id": 12, "reason": "Fälschung"}` (Grund optional). 201, eine schon bestehende Sperre bleibt |
| `DELETE /api/v1/blocklist/{id}` | Sperre aufheben (204). Die nächste Suche darf das Release wieder wählen |
| `GET /api/v1/history?wish_id=&book_id=&download_id=&event_type=` | Verlauf, neueste zuerst. `wish_id` eines Serienwunschs schließt seine Bände ein, `event_type=download.` alle Download-Ereignisse |
