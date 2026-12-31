# M4B: ein Buch, eine Datei

Code: `backend/src/audioarr/core/m4b/` (Regeln, Kapitel, Schutz, Prüfung, Datenbank) und
`backend/src/audioarr/jobs/m4b.py` (Jobs `m4b.convert`, `m4b.sweep`). Unterprojekt UP-07,
Arbeitspakete AP-070 bis AP-079.

Zwei Werkzeuge stehen zur Wahl (`m4b.engine`):

- **Audiobookshelf** (Vorgabe): AudioARR bereitet das Buch vor und lässt den M4B-Encoder von
  Audiobookshelf arbeiten (`POST /api/tools/item/{id}/encode-m4b`).
- **Eigene ffmpeg-Pipeline** (AP-079, `core/m4b/ffmpeg.py`): AudioARR baut die M4B selbst, in
  einem versteckten Ordner, und tauscht sie erst nach einer Prüfung gegen die Einzeldateien
  ([unten](#eigene-ffmpeg-pipeline-ap-079)).

Danach prüft AudioARR das Ergebnis. Eine Umwandlung, die scheitert, macht nie einen Import
zunichte: das Buch bleibt dann so, wie es importiert wurde, als Buch aus mehreren Dateien.
Bücher aus dem alten Bestand lassen sich genauso umwandeln, einzeln oder in kleinen Gruppen
([Bestand umbauen](#bestand-umbauen-ap-078)).

## Ablauf

1. **Anstoß.** Am Ende von `import.verify` reiht der Import `m4b.convert` mit `import_job_id`
   und `abs_item_id` ein (`queue_m4b_after_import`, einmal pro Import). Von Hand startet man
   über `POST /api/v1/m4b/conversions`, „Erneut“ oder die Seite „Bestand zu M4B“.
2. **Zeitpunkt** nach der Einstellung `m4b.timing` (siehe unten). Wer warten muss, steht auf
   `waiting`; der stündliche Job `m4b.sweep` startet, sobald der Torrent weg ist oder die
   längste Wartezeit um ist.
3. **Regeln des Profils** (`core/m4b/rules.py`, AP-074):
   - eine Datei: nichts zu tun (`skipped`);
   - nur AAC (M4A, M4B): zusammenfügen ohne Neukodierung (`codec=copy`), wenn das Profil
     `convert_to_m4b` hat;
   - MP3, FLAC, Opus oder gemischt: nur mit `mp3_policy = convert` oder wenn eine Person es für
     dieses Buch erlaubt (`allow_reencode`), weil neu nach AAC kodiert wird. Bitrate: der
     Schnitt der Quelle, aufgerundet auf 32/64/128/192k; Kanäle 1 oder 2. Das sind die Werte,
     die Audiobookshelfs eigene Seite vorschlägt.
4. **Nur eine Umwandlung zur Zeit.** Läuft in Audiobookshelf schon ein Encode, wartet der Job.
   Gruppen aus dem Bestand laufen deshalb nacheinander.
5. **Seeding-Schutz** (AP-077, siehe unten).
6. **Metadaten und Kapitel vorher** (AP-072, AP-076): Titel, Autoren, Sprecher, Serie mit Band,
   Sprache, ASIN usw. aus AudioARRs Katalog per `PATCH /api/items/{id}/media`, dann die
   vorbereiteten Kapitel per `POST /api/items/{id}/chapters`. Audiobookshelf übernimmt beides
   beim Start des Encodes in die Datei; was danach geändert wird, kommt nicht mehr hinein.
7. **Encode starten und beobachten** (AP-073): alle 30 Sekunden. `GET /api/tasks` zeigt nur
   laufende Aufgaben, also gilt „Aufgabe weg und eine M4B da“ als fertig. Den Fortschritt in
   Prozent liest AudioARR live über den Socket von Audiobookshelf ([unten](#fortschritt-in-prozent-ap-073)).
   Nach `m4b.max_hours` (Vorgabe 6) bricht AudioARR den Encode ab. Scheitert der Encode und
   ist `m4b.ffmpeg_fallback` an, versucht es AudioARR einmal mit der eigenen Pipeline.
8. **Ergebnis prüfen** (AP-075, `core/m4b/verify.py`): Audiobookshelf neu scannen lassen, dann
   - genau eine `.m4b`, Audiobookshelf zeigt Kapitel;
   - Laufzeit wie die Summe der Quelldateien (± 5 s oder 0,5 %, das Größere);
   - Kapitel in der Datei (ffprobe auf AudioARRs Seite), so viele wie vorbereitet;
   - Titel und `grouping` „Serie #Band“ in der Datei;
   - die Dateien im Download-Ordner sind unverändert.
   Jeder Mangel steht einzeln im Ergebnis, die Umwandlung ist dann `failed`.
9. Auf Wunsch die Sicherungskopien des Encoders löschen (`m4b.purge_backups`).

Zustände: `pending`, `waiting`, `review`, `encoding`, `verifying`, dann `completed`,
`skipped`, `failed` oder `cancelled`. Verlauf: `m4b.started`, `m4b.review`, `m4b.completed`,
`m4b.failed`, `m4b.cancelled`, `m4b.seed_changed`, `m4b.fallback`. Jede Umwandlung merkt sich
ihr Werkzeug (`engine`, Migration `0022_m4b_engine`).

## Einstellungen (`m4b`)

| Feld | Vorgabe | Bedeutung |
|---|---|---|
| `engine` | `audiobookshelf` | `audiobookshelf`: der Encoder von Audiobookshelf. `ffmpeg`: die eigene Pipeline. Beim Start von Hand und im Bestand lässt sich das Werkzeug pro Umwandlung wählen |
| `ffmpeg_fallback` | an | Scheitert Audiobookshelf und sind die Dateien noch unverändert (gleiche Namen und Größen), einmal mit ffmpeg versuchen |
| `timing` | `after_import` | `after_import`: gleich nach dem Import, auch während der Torrent noch seedet (mit Kopie, siehe unten). `after_seeding`: erst wenn qBittorrent den Torrent nicht mehr hat; dann ist keine Kopie nötig. `manual`: nur von Hand |
| `max_wait_days` | leer | Mit `after_seeding`: spätestens nach so vielen Tagen trotzdem umwandeln (mit Kopie). Leer: warten, solange es dauert |
| `always_copy` | aus | Nur Audiobookshelf: auch ohne laufenden Torrent eine eigene Kopie anlegen, statt in die verlinkte Datei schreiben zu lassen |
| `review_generic_chapters` | aus | Haben alle Kapitel nur Nummern als Namen, wartet die Umwandlung auf eine Person (`review`), die bessere Namen eingibt oder bestätigt |
| `max_hours` | 6 | Längste Dauer eines Encodes |
| `purge_backups` | aus | Nach einer geprüften Umwandlung die Originale löschen. Audiobookshelf: `POST /api/cache/items/purge` (löscht die Sicherungen aller Bücher im Cache von Audiobookshelf). ffmpeg: nur den Ordner dieser Umwandlung in `.audioarr-recycle` |

Beispiel „ein Jahr seeden, dann ohne Kopie umwandeln“: in den Download-Einstellungen eine
Mindest-Seedzeit von 8760 Stunden und „Entfernen nach dem Seeden“, hier `after_seeding`.

## Seeding-Schutz (AP-077)

Der Import verlinkt die Dateien (Hardlink), Download und Bibliothek teilen sich dieselben Daten.
Audiobookshelf schreibt die fertige M4B **in die erste Audiodatei hinein** (öffnet sie zum
Schreiben und kürzt sie, `copyToExisting`) und benennt sie danach um. Ohne Schutz würde das die
Datei im Download überschreiben, der Torrent wäre kaputt. Deshalb:

- Ist die erste Datei verlinkt und der Torrent noch da (oder `always_copy`), bekommt sie in der
  Bibliothek eigene Daten: Kopie daneben, dann an ihre Stelle (`protect.break_link`). Der
  Download behält seine Datei unverändert. Platzbedarf: eine Datei, mit 256 MiB Reserve.
- Danach scannt Audiobookshelf das Buch neu. Es muss für jede Datei dieselbe Inode-Nummer
  zeigen wie AudioARR, sonst sehen beide nicht dieselben Dateien und es wird nichts gestartet.
- Größe, Inode und Änderungszeit der Download-Dateien werden vor dem Encode festgehalten und
  danach verglichen. Eine Abweichung steht im Verlauf (`m4b.seed_changed`) und lässt die Prüfung
  scheitern.
- Die übrigen Dateien verschiebt Audiobookshelf nur aus dem Buchordner; die Namen im Download
  bleiben. `embed-metadata` (Kapitelnamen nachträglich in die Datei) läuft nur, wenn die M4B
  mit keiner anderen Datei Daten teilt.

**Den M4B-Encoder in Audiobookshelf bei verlinkten Büchern nicht von Hand starten**, solange
der Torrent seedet. AudioARR macht vorher die Kopie, Audiobookshelf allein nicht.

Die eigene ffmpeg-Pipeline braucht keine Kopie: sie schreibt nie in eine vorhandene Datei, und
die Originale werden nur verschoben (gleiche Inode, der Hardlink im Download bleibt).

## Eigene ffmpeg-Pipeline (AP-079)

Für Bücher, an denen der Encoder von Audiobookshelf scheitert, oder für alle, wenn
`m4b.engine = ffmpeg`. Code: `core/m4b/ffmpeg.py` (Befehl, Ordner, Austausch) und der Teil
„own ffmpeg pipeline“ in `jobs/m4b.py`. ffmpeg und ffprobe laufen im AudioARR-Container.

1. **Vorbereiten.** Dieselben Regeln, Kapitel und Metadaten wie beim Encoder von
   Audiobookshelf (Titel, Album, Autoren, Sprecher, Serie als `grouping` „Name #Band“, Jahr,
   Beschreibung, Sprache, ASIN), dazu das Cover aus dem Buchordner. AudioARR muss im Buchordner
   schreiben dürfen, und dort darf noch keine Datei mit dem Zielnamen `<Ordner>.m4b` liegen.
2. **Zusammenfügen** in `<Bibliothek>/.audioarr-m4b/<Umwandlung>/merged.m4b`. Nur AAC: ohne
   Neukodierung (`-c:a copy`). Sonst nach AAC mit derselben Bitrate und Kanalzahl wie bei
   Audiobookshelf, auf eine gemeinsame Abtastrate gebracht; bis 400 Dateien über den
   concat-Filter (verträgt gemischte Formate), darüber über den concat-Demuxer. Kapitel und
   Tags kommen als ffmetadata hinein, das Cover als Bild-Spur, `+faststart`. Den Fortschritt
   meldet ffmpeg selbst (`-progress`).
3. **Vor dem Austausch prüfen** mit ffprobe: Laufzeit wie die Summe der Quelldateien, so viele
   Kapitel wie vorbereitet. Passt etwas nicht, wird die neue Datei verworfen, am Buch ändert
   sich nichts.
4. **Austauschen.** Die Audiodateien des Buchs wandern nach
   `<Bibliothek>/.audioarr-recycle/m4b-<Umwandlung>/<Buchordner>/` (umbenennen, gleiche Inode),
   die M4B kommt als `<Ordner>.m4b` in den Buchordner. Geht dabei etwas schief, wird alles
   zurückgeschoben.
5. **Danach** liest Audiobookshelf den Ordner neu, bekommt die Kapitel, und die Prüfung läuft
   wie oben. Mit `purge_backups` wird der Papierkorb-Ordner dieser Umwandlung gleich gelöscht,
   sonst erst beim [Leeren des Papierkorbs](bibliothek.md#papierkorb-leeren).

Beide versteckten Ordner enthalten eine `.ignore`-Datei, Audiobookshelf und das Einlesen der
Bibliothek schauen nicht hinein. Wird AudioARR während einer Umwandlung neu gestartet, setzt
der Job wieder auf: ist der Austausch schon passiert, geht es mit der Prüfung weiter, sonst
fängt ffmpeg neu an (höchstens zweimal). Abbrechen beendet ffmpeg und löscht den
Arbeitsordner.

## Fortschritt in Prozent (AP-073)

Audiobookshelf meldet den Fortschritt eines Encodes nur über seinen Socket (Socket.IO,
Ereignis `task_progress` mit `libraryItemId` und `progress`), nicht über die REST-API.
`integrations/library/abs_events.py` verbindet sich dafür mit `<Audiobookshelf>/socket.io/`
(WebSocket, Engine.IO 4) und meldet sich mit dem API-Token an (`auth`). Die Verbindung steht
nur, solange AudioARR einen Encode beobachtet, und schließt sich nach fünf ruhigen Minuten.
Werte, die älter als drei Minuten sind, gelten nicht mehr.

Die API zeigt den Wert live in `progress` (0 bis 100), die Datenbank bekommt ihn alle 30
Sekunden. Bei der ffmpeg-Pipeline kommt der Wert von ffmpeg selbst. Geht der Socket nicht
(Proxy ohne WebSocket, Token abgelehnt), läuft alles wie vorher, nur ohne Prozentzahl.

## Bestand umbauen (AP-078)

Bücher, die schon vor AudioARR in der Bibliothek lagen, aus mehreren Dateien bestehen und die
Audiobookshelf kennt, lassen sich auf der Seite **Bibliothek → „Mehrteilige Bücher zu M4B
umwandeln“** (`/library/m4b`) umwandeln. Code: `core/m4b/existing.py`.

- Die Liste kommt aus dem Einlesen der Bibliothek (`library_items` mit mehr als einer
  Audiodatei, nicht fehlend, mit Audiobookshelf-ID). Bücher mit laufender oder fertiger
  Umwandlung fehlen; gescheiterte stehen mit ihrem letzten Ergebnis da. Filter: Ordner oder
  Titel, Format, von AudioARR importiert oder alter Bestand.
- Ausgewählt werden ein Buch oder bis zu 20 auf einmal, nie die ganze Bibliothek.
- **Probelauf** (`POST /m4b/library/plan`): pro Buch, was passieren würde (ohne Neukodierung,
  neu kodiert, übersprungen, geht nicht und warum), Werkzeug, Dateien, Codecs, Größe, verlinkte
  Dateien, ob die erste Datei vorher kopiert wird, Kapitel und ihre Quelle, dazu der
  Platzbedarf aller zusammen und der freie Platz. Der Probelauf ändert nichts.
- **Umwandeln** startet nur die Bücher, die der Probelauf zum Umwandeln zeigt. Sie laufen
  nacheinander durch denselben Ablauf wie nach einem Import; jedes prüft vor dem Start noch
  einmal Platz, Schutz und Rechte.
- Darunter stehen die von Hand gestarteten Umwandlungen mit Fortschritt, Abbrechen, Erneut und
  „Mit ffmpeg erneut“.

## Voraussetzungen (AP-071)

`GET /api/v1/m4b/check` prüft, was von hier aus geht: Audiobookshelf erreichbar mit Admin-Token,
Bibliotheksordner da und beschreibbar, freier Platz, ffprobe vorhanden. Nicht prüfbar:

- Audiobookshelf braucht ein beschreibbares `/metadata`-Volume. Dort liegen die Sicherungen der
  Originale (`/metadata/cache/items/<id>/`) und die Arbeitsdateien des Encoders.
- Audiobookshelf muss im Bibliotheksordner schreiben dürfen (Benutzer und Rechte wie beim
  Import, `library.file_mode`).
- AudioARR und Audiobookshelf müssen dasselbe Dateisystem sehen (gleiche Inode-Nummern).

## Kapitel (AP-076) und die Schnittstelle für KI-Vorschläge (AP-102)

`core/m4b/chapters.py`, ohne Datenbank und Netz:

- `prepare_chapters(files, catalog=..., language=..., context=...) -> ChapterPlan` wählt die
  Quelle in dieser Reihenfolge: Kapitel in den Dateien (`embedded`), eine Datei pro Kapitel mit
  dem Titel-Tag oder Dateinamen (`files`), die Audible-Kapitel der Ausgabe, wenn ihre Länge auf
  30 s zur Audiolänge passt (`catalog`). Hat keine Quelle brauchbare Namen, werden die besten
  Grenzen durchnummeriert (`numbered`).
- Namen, die nichts sagen („Track 03“, „Stadt des Verderbens - 001“, „CD 2 - 14“), werden zu
  „Kapitel N“ bzw. „Chapter N“ und sind als `generic` markiert. `context` (Buchtitel, Serie,
  Autoren) zählt dabei nicht als Inhalt.
- `rename_chapters(plan, titles)` setzt neue Namen für dieselben Kapitel; die Zeiten bleiben,
  die Quelle wird `manual`.

Über die API:

| Route | Zweck |
|---|---|
| `GET /m4b/conversions/{id}/chapters` | Kapitel mit Start, Ende, Name, `generic`; Quelle, `all_generic`, `editable`, Sprache und `book` (Titel, Untertitel, Autoren, Sprecher, Serie, Band, Sprache, ASIN) als Zusammenhang für einen Vorschlag |
| `PUT /m4b/conversions/{id}/chapters` | `{"titles": [...]}`, ein Name pro Kapitel in Reihenfolge, von einer Person bestätigt |

Vor dem Encode kommen die Namen in die M4B, eine Umwandlung in `review` läuft danach weiter.
Nach dem Encode bekommt Audiobookshelf sie, die Datei nur, wenn sie keine Daten teilt. Während
`encoding` und `verifying` sind keine Änderungen möglich (409). Ein KI-Vorschlag wird nie
selbst gespeichert: er geht als Vorschlag an die Oberfläche, gespeichert wird erst, was eine
Person mit `PUT` bestätigt.

Mit eingerichteter KI schlägt `POST /api/v1/ai/m4b/{id}/chapter-names` Namen für die
nichtssagenden Kapitel vor (Job `ai.chapter_names`, Code `core/ai/chapter_names.py`, siehe
[ki.md](ki.md#kapitelnamen-ap-102)). Der Kapitel-Editor trägt sie per Knopf in die Felder ein,
die noch den alten Namen haben; gespeichert wird wie sonst mit „Namen speichern“ bzw.
„Bestätigen und umwandeln“.

## Oberfläche

- Einstellungen → Bibliothek, Abschnitt „M4B-Umwandlung“: die Felder oben.
- Qualitätsprofil: „Mehrteilige M4A/AAC-Bücher … zusammenführen“ (`convert_to_m4b`) und
  „MP3-Releases: Übernehmen und zu M4B umwandeln lassen“ (`mp3_policy`).
- Wunsch-Seite, Abschnitt „M4B“: Zustand, Werkzeug, Fortschritt in Prozent, Kapitel
  bearbeiten, Abbrechen, Erneut, „Mit ffmpeg erneut“ nach einem Fehler von Audiobookshelf,
  Starten ([oberflaeche.md](oberflaeche.md#ein-wunsch-wishesid)).
- Bibliothek → „Mehrteilige Bücher zu M4B umwandeln“ (`/library/m4b`): Bestand umbauen, siehe
  oben.

## API

Alles unter `/api/v1/m4b`, nur für Admins.

| Route | Zweck |
|---|---|
| `GET /conversions` | Neueste zuerst; Filter `import_job_id`, `library_item_id`, `book_id`, `status` (mehrfach), `by_hand` (`true`: nur von Personen gestartete), `limit` |
| `POST /conversions` | `{"library_item_id": 7}` oder `{"book_id": 3}` (dessen Ordner, den Audiobookshelf kennt), dazu optional `"allow_reencode": true` und `"engine": "ffmpeg"`: jetzt umwandeln, egal was `timing` sagt (202). 409, wenn für das Buch schon eine läuft |
| `GET /conversions/{id}` | Zustand, Werkzeug, Fortschritt, Schritte, Ergebnis, Fehler |
| `POST /conversions/{id}/retry` | Gescheitert, abgebrochen, übersprungen oder wartend: jetzt neu; optional `allow_reencode` und `engine` |
| `POST /conversions/{id}/cancel` | Abbrechen, auch einen laufenden Encode |
| `GET`, `PUT /conversions/{id}/chapters` | Kapitel, siehe oben |
| `GET /library` | Bestand: mehrteilige Bücher (`total`, `items`, `max_group`); Filter `q`, `format`, `managed`, `limit`, `offset` |
| `POST /library/plan` | Probelauf für `{"library_item_ids": [...], "allow_reencode": false, "engine": null}`, höchstens 20; ändert nichts |
| `POST /library/convert` | Dieselben Felder: startet die Bücher nacheinander (202), `started` und `refused` mit Grund |
| `GET /check` | Voraussetzungen, auch ob ffmpeg da ist |

## Was Audiobookshelf 2.38 tut (aus dem Quellcode, nicht am echten Server geprüft)

- `encode-m4b` nimmt `codec`, `bitrate`, `channels` als Query. „Läuft schon“ ist HTTP 500.
  `DELETE` auf denselben Pfad bricht ab.
- Fortschritt gibt es nur über Socket.io (`task_progress`, an Admin-Sockets), nicht über die
  REST-API. Ein API-Key gilt für die Anmeldung am Socket wie ein Login-Token
  (`SocketAuthority.js`).
- Die Originale landen in `/metadata/cache/items/<id>/` und werden nie von selbst gelöscht.
- `GET /api/tasks` kann während eines Encodes mit 500 antworten (die Aufgabe trägt das
  ffmpeg-Objekt). AudioARR schaut dann auf das Buch selbst.

## Offen für den Probebetrieb

- Verhalten von `GET /api/tasks` während eines echten Encodes.
- Hat der Audiobookshelf-Container ein `/metadata`-Volume mit genug Platz?
- Darf Audiobookshelf im Bibliotheksordner schreiben (PUID/PGID, `file_mode` 664)?
- Zeigt Audiobookshelf dieselben Inode-Nummern wie AudioARR (gleicher Mount, kein Overlay)?
- Kommen Serie und Band im `grouping`-Tag so an, wie die Prüfung sie erwartet?
- Kommt der Socket von Audiobookshelf durch den Reverse-Proxy (WebSocket-Upgrade unter
  `/socket.io/`), und kommt `task_progress` bei einem echten Encode an?
- Eigene ffmpeg-Pipeline an einem echten Buch: darf AudioARR (Benutzer 1000) in den
  Buchordnern schreiben (einige gehören root)? Gefällt das Ergebnis in Audiobookshelf?
