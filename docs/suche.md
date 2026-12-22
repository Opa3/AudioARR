# Suche über Prowlarr und Release-Namen

Diese Seite beschreibt, wie AudioARR Releases findet (AP-040), was es aus einem Release-Namen
liest (AP-041) und wie es Treffer bewertet und auswählt (AP-042, AP-043, AP-046).

## Prowlarr-Adapter

Code: `backend/src/audioarr/integrations/indexers/prowlarr.py`, Schnittstelle in `base.py`
daneben.

| Aufgabe | Aufruf in Prowlarr |
| --- | --- |
| Verbindungstest | `GET /api/v1/system/status`, danach die Indexer-Liste |
| Indexer-Liste | `GET /api/v1/indexer` |
| Suche | `GET /api/v1/indexer/{id}/newznab?t=search&cat=3030&extended=1` pro Indexer, bei Usenet-Indexern `cat=3000` |

- Der API-Key steht immer im Header `X-Api-Key`, nie in einer Adresse.
- Gesucht wird nur in der Kategorie 3030 (Audio/Audiobook) und **nur bei MyAnonamouse**, und
  zwar bei genau einem Eintrag in Prowlarr: dem in `prowlarr.indexer_id` gewählten, sonst dem
  aktivierten MAM-Eintrag mit der besten Priorität (kleinste Zahl, bei Gleichstand der erste
  in der Liste von Prowlarr). Andere Tracker werden nie gefragt. Mehrere MAM-Einträge
  (VIP, Freeleech, ...) würden denselben Tracker mehrfach fragen und ihn schneller sperren
  lassen.
- Mit `prowlarr.usenet` (und eingerichtetem SABnzbd) fragt jede Suche zusätzlich alle
  aktiven Usenet-Indexer mit Audio-Kategorien, und zwar in ganz Audio (3000), nicht nur in
  3030. Ihre Treffer tragen `protocol = usenet` ([usenet.md](usenet.md)).
- Der Verbindungstest nennt den Eintrag, bei dem gesucht wird. Er schlägt fehl, wenn es keinen
  aktivierten MAM-Eintrag mit Hörbüchern gibt oder der gewählte fehlt bzw. abgeschaltet ist.
  Die Suche schlägt in diesen Fällen ebenso fehl, statt still nichts zu finden.
- `POST /api/v1/settings/prowlarr/indexers` listet die MAM-Einträge zur Auswahl, beste
  Priorität zuerst. Mit `indexer_ids` lassen sich im Code andere Indexer ausdrücklich fragen;
  fällt dabei einer aus, kommen die Treffer der anderen trotzdem zurück.

### Gesperrte Indexer (HTTP 429)

Prowlarr antwortet auf eine Suche mit 429, wenn es den Indexer gesperrt hat, meist mit
`Retry-After`. Den Grund schreibt es in die Antwort (`<error description="…">`), daraus baut
AudioARR eine deutsche Meldung mit der Uhrzeit, bis zu der gesperrt ist:

| Antwort von Prowlarr | Meldung in AudioARR |
| --- | --- |
| „Indexer is disabled till … due to recent failures“ | „Prowlarr hat MyAnonamouse bis 13:51 Uhr gesperrt, weil die letzten Suchen dort fehlgeschlagen sind.“ und dazu der Grund aus dem Log von Prowlarr (siehe unten), sonst „Den Grund zeigt das Log von Prowlarr.“ |
| „User configurable Indexer Query Limit of N in last H hour(s) reached“ | „In Prowlarr ist die Suchgrenze für MyAnonamouse erreicht (N Suchen in H Std.). Wieder möglich ab …“ |
| anderes | „Prowlarr lässt MyAnonamouse gerade nicht suchen (HTTP 429). Wieder möglich ab …“ |

Die Uhrzeit gilt in der Zeitzone des Containers (`TZ`). Prowlarrs eigener Text steht als Warnung
im Log von AudioARR.

**Grund aus dem Log von Prowlarr:** Bei einer Sperre nach Fehlschlägen liest AudioARR die neuesten
Warnungen über `GET /api/v1/log?level=warn` (nur, wenn Prowlarr seine Log-Datenbank führt, das ist
die Vorgabe) und nimmt die neueste mit dem Logger `MyAnonamouse`, bevorzugt die über den gewählten
Eintrag (`Invalid Credentials for <Name> [...]`):

| Im Log von Prowlarr | Grund in AudioARR |
| --- | --- |
| `mam_id expired or invalid`, `Invalid Credentials`, `IndexerAuthException` | „Die Sitzung bei MyAnonamouse (mam_id) ist abgelaufen oder ungültig. Auf MyAnonamouse unter Preferences → Security eine neue Sitzung anlegen, die mam_id in Prowlarr eintragen und den Indexer dort testen.“ |
| `Request Limit reached` | „MyAnonamouse hat zu viele Anfragen gemeldet.“ |
| `Cloudflare` | „MyAnonamouse ist hinter einem Cloudflare-Schutz.“ |
| `server is unavailable`, `Unable to connect`, `timeout` | „Prowlarr hat MyAnonamouse nicht erreicht (Netz, DNS oder Zeitüberschreitung).“ |

Ein häufiger Fall ist eine abgelaufene `mam_id`: MyAnonamouse antwortet dann allen MAM-Einträgen
mit 403 „you are not signed in“, und die Sperre kann schnell 24 Stunden erreichen.

**Wie Prowlarr sperrt** (Quelltext von Prowlarr, `EscalationBackOff`): Jeder Fehlschlag einer Suche
beim Tracker sperrt den Indexer, und jeder weitere Fehlschlag ohne Erfolg dazwischen eine Stufe
länger: 1 Minute, 5, 15, 30 Minuten, 1 Stunde, 3, 6, 12, 24 Stunden. Antwortet der Tracker selbst
mit 429, gilt mindestens dessen Wartezeit, ohne Angabe 1 Stunde. Schon die fehlgeschlagene Suche
bekommt die 429, nicht die eigentliche Fehlermeldung des Trackers. Solange die Sperre gilt, fragt
Prowlarr den Tracker nicht und die Sperre wird nicht länger. Eine lange Sperre heißt also: Der
Tracker hat viele Male hintereinander abgelehnt, egal welches Programm gefragt hat. Bei MyAnonamouse
ist der häufigste Grund `[403 Forbidden] - mam_id expired or invalid` (Sitzung abgelaufen oder an
eine andere IP gebunden).

**Was AudioARR tut:**

- Der Job `search.wish` hört auf (keine weiteren Suchbegriffe), setzt den Wunsch auf „Wartet“ mit
  der Meldung und „Neuer Versuch in …“ und versucht es nach `Retry-After` wieder, ohne Angabe
  nach 15 Minuten, höchstens nach 12 Stunden. Das zählt nicht als Fehlversuch.
- AudioARR merkt sich die Sperre (im Speicher, `SearchBudget`). Bis sie abläuft, fragen
  automatische Suchen Prowlarr nicht und warten ebenso, `search.missing` stellt keine neuen
  Suchen ein. Nach Ablauf fragt die erste Suche nach; scheitert sie, gilt die neue Sperre für alle.
- „Jetzt suchen“ fragt Prowlarr trotzdem, denn die Sperre kann in Prowlarr aufgehoben worden
  sein. Solange sie gilt, antwortet Prowlarr ohne den Tracker zu fragen. Antwort 503 mit
  `Retry-After` und der Meldung. Eine erfolgreiche Suche hebt die gemerkte Sperre auf.
- Der Verbindungstest und die Systemseite lesen `GET /api/v1/indexerstatus` (fragt keinen
  Tracker) und melden einen gesperrten MAM-Eintrag als Fehler mit Uhrzeit und Grund.

**Abstand zwischen Suchen:** Automatische Suchen beginnen frühestens 10 Sekunden nach der letzten
Suche (`AUTOMATIC_SEARCH_GAP`), damit eine überwachte Serie oder die wiederkehrende Suche den
Tracker nicht in einem Schwall trifft. Dazu gilt weiter die Grenze `search.max_searches_per_hour`.

**Sperre lösen:** Den Grund im Log von Prowlarr suchen (System → Logs oder
`config/prowlarr/logs/prowlarr.txt`) und beheben, bei `mam_id expired or invalid` auf
MyAnonamouse unter Preferences → Security eine neue Sitzung anlegen und die `mam_id` in Prowlarr
eintragen. Danach in Prowlarr beim Indexer „Testen“: Ein erfolgreicher Test hebt die Sperre auf,
ein fehlgeschlagener verlängert sie um eine Stufe. In AudioARR danach einmal „Jetzt suchen“, dann
laufen auch die automatischen Suchen wieder.

### Warum die Torznab-Schnittstelle und nicht `/api/v1/search`

Die JSON-Suche von Prowlarr lässt Autor, Buchtitel und den Download-Faktor weg. Freeleech wäre
für MyAnonamouse damit nicht erkennbar. Die Torznab-Schnittstelle, die auch Sonarr und Radarr
benutzen, liefert diese Angaben mit.

### Was ein Treffer enthält

Neben den festen Feldern von `ReleaseCandidate` (Titel, Größe, Seeder, Freeleech, ...) stehen
in `attributes`:

- bei jedem Indexer, soweit geliefert: `author`, `authors`, `book_title`, `files`, `info_hash`,
  `minimum_ratio`, `minimum_seed_time_seconds`, `download_volume_factor`,
  `upload_volume_factor`, `flags`
- zusätzlich bei MyAnonamouse: `source`, `torrent_id`, `language_code` (zum Beispiel `GER`),
  `language` (`de` oder `en`), `filetypes`, `vip`

MyAnonamouse wird am Typ des Indexers erkannt, nicht am Namen, den er in Prowlarr trägt.

**Kein Sprecher:** MyAnonamouse kennt den Sprecher, Prowlarr reicht ihn aber nicht weiter. Er
muss aus dem Release-Namen oder aus den Metadaten (Audible) kommen.

**Download-Adresse:** `download_url` ist eine Adresse von Prowlarr und enthält dessen API-Key.
Sie wird wie ein Zugangsdatum behandelt: nicht protokollieren, nicht über die API ausgeben.

## Release-Parser

Code: `backend/src/audioarr/core/releases/parser.py`, Aufruf `parse_release_name(name)`. Reine
Funktion ohne Zugriffe nach außen.

Gelesen werden Titel, Autoren, Sprecher, Serie mit Position, Format, Bitrate, Sprache,
gekürzt oder ungekürzt, ASIN, Jahr und Lesung oder Hörspiel. Was im Namen nicht steht, bleibt
leer. Der Parser rät nicht.

Unterstützte Formen:

- Titel, wie Prowlarr sie für MyAnonamouse baut: `Titel by Autor, Autor [GER / M4B] [VIP]`
- Ordnernamen: `Autor - Titel`, `Autor - Serie 03 - Titel (Ungekürzt) [ASIN]`,
  `Autor - Titel (Nebelwacht 6)`, `Autor - Serie - Band 02 - Titel`
- Titel vor dem Autor, wenn der Titel kein Name sein kann: `As Cold as Stone - Lena Marsh`
- Serie hinter dem Titel: `Das stille Haus - Die vier 78`, `Ember (Rangers: A Moonless Pack, Book 3)`,
  `Titel: Serie, Book 2`, `Serie #3: Titel`
- Hörspielfolgen: `Die vier Spürnasen - Folge 236 - Titel`, `001_Titel`, `[01] Titel`
- Scene-Namen: `Autor_Name-Titel-Ungekuerzt-DE-AUDIOBOOK-2017-GRUPPE`,
  `Jonas.Falk.Halcyon.2023.M4B.AAC.LC`, `Serie-233_Titel-320` (Bitrate am Ende)
- Lesungen wie `Oliver Rohrbeck liest ...` (Sprecher) und `Live und ungekürzt`
- Ersatzzeichen aus Dateinamen: `꞉` und `_ ` statt Doppelpunkt, `#U00e4` statt `ä`, drei
  Leerzeichen statt ` - `

Andere Medien: Im Download-Ordner liegen auch Filme, Serien und Comics. `foreign_media` sagt,
was ein Name stattdessen ist: `video` (Folgen wie `S01E02`, Auflösung, Codecs, `.mkv`),
`comic` (`LTB`, `Lustiges Taschenbuch`, `.cbz`) oder `ebook` (`EPUB`, `.pdf`, nur wenn kein
Audioformat genannt ist). Solche Treffer darf die Suche nie als Hörbuch nehmen.

Bekannte Grenzen (als erwartete Fehlschläge in der Testtabelle festgehalten):

- `Titel - Autor` lässt sich nicht von `Autor - Titel` unterscheiden, wenn der Titel wie ein
  Name aussieht (`Jade Flame - Lena Marsh`, `Greywinds Gale - Mara Fielding`).
- Audible-Namen ohne Trenner (`Ninth Gate Ninth Gate, Book 1`) liefern nur die Position.
- Ein Titel mit „by“ ohne Autor (`Death by Chocolate`) sieht aus wie `Titel by Autor`.
- Scene-Namen mit Bindestrich im Namen (`Jean-Paul_Moreau-...`) werden falsch getrennt.
- Eine kleine Zahl am Anfang gilt als Position (`13 Reasons Why`).
- Ein Film nur mit Name und Jahr (`Cartoon Family (1999)`) wird nicht als Film erkannt.
- Unbekannte runde Klammern bleiben im Titel stehen.

Für Treffer von MyAnonamouse sind `book_title` und `authors` aus `attributes` deshalb die
verlässlichere Quelle. Der Parser ergänzt, was dort fehlt.

### Neue Problemfälle

Die Tabelle steht in `backend/tests/test_release_parser.py`. Ein Name, der falsch gelesen wird,
kommt zuerst als neue Zeile mit dem erwarteten Ergebnis dazu, dann wird der Parser angepasst.
Namen vorher bereinigen: keine Benutzernamen, Passkeys oder internen Adressen. Die echten
Ordnernamen in der Tabelle stammen aus einem Download-Ordner, Uploader-Kürzel sind weggelassen.

## Bewertung und Auswahl

Code: `backend/src/audioarr/core/releases/scoring.py` (reine Funktionen) und
`core/search.py` (Suche für einen Wunsch, Speichern der Treffer).

### Gesucht wird

Pro Buchwunsch zuerst mit „Titel Autor“, nur wenn das nichts findet mit dem Titel allein. Ein
Untertitel nach dem Doppelpunkt fällt weg. In der interaktiven Suche kann man eigene Suchbegriffe
angeben. Jeder Treffer wird als `releases`-Zeile beim Wunsch gespeichert; eine erneute Suche
aktualisiert vorhandene Zeilen statt neue anzulegen. Der Download-Link wird verschlüsselt
gespeichert und nie ausgegeben.

### Ist es das Buch? (`confidence`, 0 bis 1)

| Prüfung | Wirkung |
| --- | --- |
| Titel: Anteil der Wörter des gesuchten Titels im Treffer (Umlaute wie `ae` gleichgesetzt, Füllwörter ignoriert) | unter 50 % abgelehnt („Titel passt nicht“) |
| Weitere Wörter im Titel, die weder Buch, Serie, Untertitel, Autor, Sprecher noch Angaben wie „ungekürzt“ oder „Roman“ erklären („Dune Messiah“ für „Dune“, „… Trilogie“) | nie „sicher“ (höchstens 0,7), 15 Punkte Abzug |
| Autor: Nachname im Treffer | nennt der Treffer Autoren und keiner passt, abgelehnt |
| Bandnummer im Namen | andere Nummer derselben Serie abgelehnt („Anderer Band (3 statt 2)“) |
| Sammel-Release („1-3“, „Bände 1-3“, „Box Set“) | als einzelnes Buch abgelehnt; für einen Band einer Serie eigene Bewertung (siehe [Sammel-Releases](#sammel-releases-ap-049)) |
| Sprache (bei MAM aus der Kategorie, sonst aus dem Namen) | andere Sprache abgelehnt, ohne Angabe Abzug und nie „sicher“ |
| ASIN im Namen passt zu einer Ausgabe des Buchs | sicher (1,0) |
| Film, Serie, Comic, E-Book | abgelehnt |

Ab 0,9 gilt ein Treffer als **sicher zugeordnet**. Nur solche Treffer darf AudioARR ohne
Rückfrage laden. Alles darunter wartet auf eine Auswahl von Hand. Für Wünsche, die auf eine
Freigabe warten, lässt sich eine eigene Grenze (50 bis 100 %) setzen, ab der AudioARR sie selbst
freigibt ([portal.md](portal.md#sichere-treffer-ohne-freigabe)).

### Erlaubt das Profil ihn, und wie gut ist er? (`score`, `rejections`)

| Merkmal | Wirkung |
| --- | --- |
| Format | nicht im Profil: abgelehnt. Sonst Punkte nach Rang im Profil (erstes Format am meisten) |
| MP3 mit `mp3_policy = reject` | abgelehnt |
| Bitrate unter der Mindest-Bitrate | abgelehnt |
| Gekürzt | ohne `allow_abridged` abgelehnt, sonst Abzug. Ungekürzt gibt Punkte |
| Lesung oder Hörspiel | festgelegte Ausgabe: andere Art abgelehnt. Bevorzugte Art: Punkte oder Abzug |
| Größe zur Laufzeit | unter etwa 13 kbit/s oder über FLAC-Niveau abgelehnt, ohne Laufzeit unter 3 MB |
| Seeder | unter `min_seeders` abgelehnt, sonst Punkte (logarithmisch, höchstens 20). Nur Torrents |
| Freeleech | Punkte; mit `freeleech_only` sind andere abgelehnt. Nur Torrents |
| Bevorzugte Quelle (`preferred_protocol`) | 15 Punkte, nur wenn Usenet und Torrents gesucht werden |
| Sprecher wie bei Audible | Punkte |
| Gewünschte Fassung ([Vorgabe](wuensche.md#vorgaben-zur-anfrage)) | geht vor die Zeile „Gekürzt“: „nur ungekürzt“ lehnt gekürzte ab, „nur gekürzt“ lehnt ungekürzte und Releases ohne Angabe ab. Die passende Fassung gibt 20 Punkte |
| Gewünschter Sprecher | nennt das Release andere Sprecher: abgelehnt. Nennt es den gewünschten, auch nur im Namen: 30 Punkte statt der Zeile „Sprecher wie bei Audible“ |

Jeder Punkt und jede Ablehnung hat eine Begründung, die die interaktive Suche anzeigt.

### Sammel-Releases (AP-049)

Code: `core/releases/packs.py` (Name, Teile, Zuordnung) und `core/packs.py` (Datenbank).

Ein Torrent mit mehreren Bänden einer Serie heißt Sammel-Release. Gesucht wird danach nur für
einen Band einer Serie (Hauptserie des Buchs, keine Sammelausgabe), und nur wenn kein einzelnes
Release sicher passt: dann einmal mit „Serie Autor“ (etwa „Das Rad der Zeit Robert Jordan“).
Behalten werden davon nur Sammel-Releases. Die Bände einer Serie werden nacheinander gesucht und
teilen sich diese Suche eine Stunde lang, damit eine Serie mit 14 Bänden nicht 14 Suchen bei
MyAnonamouse kostet. Upgrade-Wünsche suchen keine Sammel-Releases.

Welche Bände drin sind, steht im Namen: „Das Rad der Zeit 1-3“, „Band 4-6“, „Bände 1 bis 3“,
„Books 1–5“, „1 & 2“. „CD 1-12“, „Kapitel 1-100“, „64-96 kbps“ und Jahreszahlen sind keine
Bände. Ein Sammel-Release ohne Bandangabe („Box Set“, „Gesamtausgabe“) hat unbekannte Bände.

| Prüfung | Wirkung |
| --- | --- |
| Serienname im Treffer (wie der Titel bei einem einzelnen Buch) | unter 50 % abgelehnt („Andere Serie“) |
| Autor, Sprache, Film/Serie/E-Book | wie bei einem einzelnen Buch |
| Gesuchter Band liegt im Bereich | sonst abgelehnt („Band 2 ist nicht enthalten (Bände 4 bis 6)“) |
| Bände unbekannt | nie sicher (höchstens 0,6), wartet auf eine Auswahl von Hand |
| Größe | gemessen an der Laufzeit des Bands mal der Zahl der Bände |

Format, Bitrate, Seeder und Freeleech zählen wie bei einem einzelnen Buch. Bei gleich guten
Treffern kommt ein einzelner Band vor einem Sammel-Release. Ein Treffer merkt sich in
`releases.attributes.pack` die Serie und die Bände (`{"series_id": 3, "positions": ["1", "2",
"3"]}`); die API gibt sie als `pack` aus, die Oberfläche zeigt „Sammel-Release, Bände 1 bis 3“.
Wie ein geladenes Sammel-Release auf die Bände verteilt wird, steht in
[downloads.md](downloads.md#sammel-releases-ap-049).

### Regeln für MyAnonamouse

- Freeleech wird bevorzugt, auf Wunsch ausschließlich genommen (Abschnitt `search`).
- Höchstens `max_searches_per_hour` Suchen pro Stunde für den ganzen Prozess. Eine
  interaktive Suche darüber bekommt 429 mit `Retry-After`, Jobs warten.
- Mindest-Seedzeit (72 Stunden) und Grenze für automatische Downloads pro Tag stehen im
  Abschnitt `downloads` und gelten beim Download ([downloads.md](downloads.md)).

### API

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/wishes/{id}/search` | Jetzt suchen (optional `{"query": "..."}`), alle Treffer des Wunschs bewertet zurück. Lädt nichts. Ohne eigene Suchbegriffe und ohne sicheren Treffer wird die bekannte Ausgabe in der [Ausweichsprache](wuensche.md#ausweichsprache) mitgesucht; ihre Treffer tragen `fallback_language` |
| `GET /api/v1/wishes/{id}/releases` | Gespeicherte Treffer, beste zuerst |
