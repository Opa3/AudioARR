# Import: vom fertigen Download in den Bibliotheksordner

Code: `backend/src/audioarr/core/importer/`. Arbeitspakete: AP-062 (Datei-Analyse), AP-064 (Namensschema), AP-065
(Übertragung), AP-066 (`metadata.json` und Cover), AP-131 (Audio-Testkorpus) und der Ordner-Teil
von AP-144 (Einsortier-Prüfung).

Der Import besteht aus drei Schritten. Keiner spricht mit der Datenbank oder dem Netz, alle
blockieren auf der Platte und werden aus asynchronem Code mit `asyncio.to_thread` aufgerufen.

```python
from audioarr.core.importer import ImportTarget, analyze, execute_import, plan_import
from audioarr.core.library.scanner import scan_library

analysis = analyze(Path("/data/downloads/torrents/audioarr/Rad 14"))       # 1. lesen
target = ImportTarget.from_edition(edition, cover=cover_bytes, chapters=chapters)
plan = plan_import(target, analysis, settings.library, scan_library(root))  # 2. planen
if plan.can_import:
    outcome = execute_import(plan)                                          # 3. ausführen
else:
    ...  # plan.problems in der Oberfläche zeigen, nach Bestätigung:
    outcome = execute_import(plan, accept={ProblemCode.SERIES_LANGUAGE_UNKNOWN})
```

Was die Jobs drumherum erledigen (`import.run`, `import.verify`): Cover vorher herunterladen
und als Bytes übergeben, die Bibliothek scannen, den Plan speichern (er ist JSON-fähig),
Rückfragen stellen, nach dem Import den Scan in Audiobookshelf auslösen und mit
`find_item_by_rel_path` prüfen, ob Serie und Bandnummer angekommen sind, danach den Abgleich bei
Audible in Audiobookshelf anstoßen (`match_item`). Beschrieben in
[downloads.md](downloads.md#import-und-prüfung).

Der gespeicherte Plan hält außerdem fest, was die Dateien sind (`plan.found`: Anzahl, Größe,
Laufzeit, Formate, Bitrate, Album- oder Titel-Tag und Tag-Sprache). Daraus baut
`GET /api/v1/imports/{id}/review` die Gegenüberstellung für die Entscheidung bei einem
angehaltenen Import ([downloads.md](downloads.md#einen-fertigen-download-ersetzen)). Pläne
aus älteren Versionen haben `found` nicht; die Gegenüberstellung füllt es dann, soweit möglich,
aus der Dateiliste und der Laufzeit-Angabe des Problems.

## 1. Analyse (`analyze`)

Geht den Download durch, ohne Verknüpfungen zu folgen, und liest von jeder Datei die ersten
Bytes. Jede Audiodatei wird mit ffprobe gelesen: Format, Codec, Dauer, Bitrate, Tags, Kapitel,
eingebettetes Cover. ffprobe bekommt nur lokale Dateien (`file:`-Pfad, alle anderen Protokolle
gesperrt), Fehlermeldungen nennen nur den Dateinamen.

| Art | Beispiele | Folge |
| --- | --- | --- |
| Audio | mp3, m4b, m4a, flac, ogg, opus, wav (Liste wie Audiobookshelf) | wird importiert |
| Bild | jpg, png, webp | kann Cover werden |
| Begleitdatei | nfo, txt, cue, m3u, pdf, epub, sfv, … | erlaubt, bleibt im Download |
| Ignoriert | versteckte Dateien, `Thumbs.db`, `__MACOSX/`, `@eaDir/` | – |
| Programm | exe, bat, sh, lnk, url, … und alles, was am Inhalt als Programm erkennbar ist (Windows, Linux, macOS, Skript mit `#!`) | **kein Import** |
| Archiv | zip, rar, 7z, r00, 001, iso, … | **kein Import** |
| Unfertig | `.!qB`, `.part`, `.crdownload` | **kein Import** |
| Verknüpfung, Gerätedatei | – | **kein Import** |
| Unbekannt | mkv, avi, … | Rückfrage |

Audiodateien mit echtem Videobild (Film als `.mp4`) und unlesbare Dateien sind ebenfalls ein
Problem. Ein Cover-Bild in der Audiodatei zählt nicht als Video.

### Reihenfolge

Zwei Quellen, wie bei Audiobookshelf:

- **Namen**: Ordner `CD1`, `Disc 2`, `Teil 2` (ein langes Buch in zwei Hälften); im Dateinamen `CD2`, `Teil 3 von 12`, `Kapitel 07`,
  `1-01 Titel`, führende oder angehängte Nummern (`Stadt des Verderbens - 012`). Text, den alle
  Dateien teilen, wird vorher abgeschnitten, damit Ziffern im Titel („Harry Potter 1 - Teil 07“)
  nicht stören. Zahlen werden als Zahlen sortiert (Teil 2 vor Teil 10).
- **Tags**: `track` („3/12“) und `disc`.

Die Namen gewinnen, wenn sie jede Datei eindeutig nummerieren, sonst die Tags. Geben beide eine
vollständige, aber unterschiedliche Reihenfolge, ist das eine Rückfrage (`order_conflict`):
Audiobookshelf würde den Tags folgen, AudioARR den Namen. Ohne verwertbare Nummern bleibt die
Sortierung nach Namen mit Rückfrage (`order_unclear`). Lücken („Teil 4 von 12“ fehlt) melden
`missing_parts`, auch bei Nummerierung durch alle CDs hindurch. Unterordner, die keine
CD-Ordner (`CD`, `Disc`, `Teil`, `Part` mit Nummer) sind („Band 1“, „Band 2“), sind eine Rückfrage (`nested_folders`), weil es mehrere
Bücher sein können. Ein als Sammel-Release geladener Download wird vorher auf die Bände
verteilt, jeder Band ist ein eigener Import ([downloads.md](downloads.md#sammel-releases-ap-049)).

## 2. Plan (`plan_import`)

### Namensschema

Einstellungen im Abschnitt `library`:

| Feld | Standard |
| --- | --- |
| `series_folder_template` | `{author}/{series} ({language})/{position} - {title}` |
| `standalone_folder_template` | `{author}/{title}` |
| `single_file_template` | `{title}` (eine Datei, Endung bleibt) |
| `multi_file_template` | `{index} - {title}` (mehrere Dateien, `{index}` in Abspielreihenfolge) |
| `transfer_mode` | `hardlink` (Kopie nur wo nötig) oder `copy` |
| `folder_mode`, `file_mode` | `775`, `664` |
| `auto_match` | `true`: Ordner ohne Buch mit sicherem Treffer selbst zuordnen, Bücher ohne Audible anlegen, siehe [bibliothek.md](bibliothek.md#ordner-ohne-buch-automatisch-zuordnen) |
| `auto_sort_new` | `false`: neue Ordner mit sicherem Ziel nach dem Einlesen einsortieren, siehe [bibliothek.md](bibliothek.md#automatisch-für-neue-ordner-ap-254) |
| `chapters_auto_repair` | `false`: fehlende oder kaputte Kapitelmarken nach jeder Prüfung von selbst reparieren, wenn die Kapitel von Audible genau passen, siehe [kapitel.md](kapitel.md#reparieren) |

Platzhalter: `{author}` (erster Autor), `{series}`, `{position}`, `{title}`, `{subtitle}`,
`{language}` (`DE`/`EN`), `{year}`, `{narrator}`, `{asin}`, in Dateinamen zusätzlich `{index}`
und `{count}`. Ein leerer Platzhalter nimmt Klammern und Trennstriche mit: `{title} -
{subtitle}` ohne Untertitel ergibt nur den Titel. Die Vorlagen werden beim Speichern geprüft
(nur bekannte Platzhalter, ein bis drei Ordnerebenen, `{title}` in der letzten, `{series}` in
der Serienvorlage, `{index}` bei mehreren Dateien). Sie werden nie mit `str.format`
ausgewertet.

Mehrere Dateien werden flach in den Buchordner gelegt und durchnummeriert (`01`, `02`, … bei
129 Dateien `001` bis `129`). So stimmt die Reihenfolge in Audiobookshelf, auch wenn die Quelle
CD-Ordner hatte. Die Bandnummer im Ordnernamen folgt dem Stil des Serienordners (`1 - …`,
`01 - …` oder `001 - …`), neue Serien bekommen zwei Stellen.

Namen behalten Umlaute. Ersetzt wird, was in Dateisystemen oder auf Windows-Freigaben stört:
`:` wird zu ` - `, `/ \ |` zu `-`, `* ? < >` fallen weg, `"` wird `'`, Steuerzeichen fallen weg,
Punkte und Leerzeichen am Anfang und Ende auch (ein Punkt vorn würde den Ordner für
Audiobookshelf verstecken), reservierte Windows-Namen bekommen `_`, Länge höchstens 200 Byte.
`metadata.json` behält den echten Titel.

### Bestehende Ordner wiedererkennen

Grundlage ist der Ordnerscan (`scan_library`, siehe [bibliothek.md](bibliothek.md)).
Umbenannt wird nichts.

- **Autor**: Ein Ordner passt, wenn sein Name dieselbe Person ist („Jordan, Robert“, „robert
  jordan“, „J.R.R. Tolkien“ = „J. R. R. Tolkien“, „Müller“ = „Mueller“), wenn er mehrere Autoren
  nennt und einer davon passt, oder wenn die Bücher darin laut `metadata.json` von diesem Autor
  sind. Erst wird der erste Autor gesucht, dann die Mitautoren.
- **Serie**: Ein Ordner passt, wenn sein Name ohne Sprachzusatz oder die Serie seiner Bücher
  übereinstimmt **und** die Sprache passt: Zusatz `(DE)`/`(EN)` am Ordner, sonst die Sprache
  der Bücher darin. „Das Rad der Zeit“ ohne Zusatz wird für deutsche Bücher weiterverwendet,
  wenn die Bücher darin deutsch sind. Ein Ordner in der anderen Sprache bleibt unberührt, es
  entsteht ein neuer mit Zusatz.
- Weiß niemand die Sprache eines passenden Ordners, ist das eine Rückfrage
  (`series_language_unknown`). Der Plan nennt den Ordner, den er nehmen würde, eine Bestätigung
  genügt.
- Ordnernamen aus dem Katalog (`author_folder`, `series_folder`, `book_folder` im
  `ImportTarget`) gewinnen immer. So muss eine Frage nur einmal beantwortet werden.

### Einsortier-Prüfung

Alles Zweifelhafte wird gemeldet statt geraten. `problems` blockieren den Import, `warnings`
nicht. Bestätigbare Probleme kann der Nutzer mit `accept` freigeben, die anderen nicht.

| Code | Bedeutung | bestätigbar |
| --- | --- | --- |
| `forbidden_file`, `symlink`, `archive`, `incomplete_download` | siehe Analyse | nein |
| `unreadable_audio`, `video_content`, `no_audio` | Download nicht nutzbar | nein |
| `source_missing`, `source_unreadable` | Download nicht am gemeldeten Ort oder keine Leserechte. Das Release wird **nicht** gesperrt, der Import wartet und lässt sich neu ausführen | nein |
| `unknown_file_type`, `mixed_formats`, `nested_folders` | Download ungewöhnlich | ja |
| `order_unclear`, `order_conflict`, `missing_parts` | Reihenfolge oder Vollständigkeit zweifelhaft | ja |
| `title_missing`, `author_missing`, `language_missing`, `position_missing` | Katalog unvollständig | nein |
| `invalid_name`, `unsafe_path` | Name unbrauchbar, Verknüpfung im Zielpfad, Download liegt in der Bibliothek | nein |
| `author_folder_ambiguous`, `series_folder_ambiguous` | mehrere Ordner kommen infrage, Katalog muss den richtigen nennen. Das Problem nennt sie (`choices`); der Chat-Agent kann einen wählen ([hermes.md](hermes.md#eingriffe-über-den-agenten)), der bleibt beim Autor oder der Serie | nein |
| `series_language_unknown` | Serienordner passt, Sprache unbekannt | ja |
| `target_exists` | Zielordner existiert mit anderem Inhalt | nein |
| `duplicate_position` | Bandnummer in der Serie schon belegt | ja |
| `already_in_library` | gleiche ASIN, oder gleicher Titel, Autor und Band an anderer Stelle | ja |
| `language_mismatch` | Sprach-Tag der Dateien widerspricht dem Katalog | ja |
| `runtime_mismatch` | Laufzeit weicht mehr als 20 % vom Katalog ab | ja |

Warnungen: `runtime_deviation` (mehr als 5 %), `tags_differ` (Album-Tag passt nicht zu Titel
oder Serie), `chapters_not_used`, `cover_missing`, `cover_invalid`, `cover_small` (unter 500
Pixeln), `duration_unknown`, `series_folder_elsewhere` (die Serie liegt schon unter einem
anderen Autor), `source_permissions` (verlinkte Datei nur für den Besitzer lesbar).

Liegt der Zielordner schon mit gleich vielen und gleich großen Audiodateien da, ist das ein
früherer Lauf (`plan.target_exists`), kein Konflikt.

**Das Buch ist schon im Zielordner.** Audible führt manche Bücher doppelt, unter zwei ASINs
(`owned_elsewhere`): Die Bibliothek hat die eine, der Wunsch die andere. Der Download hat dann
keinen Platz, und niemand kann etwas entscheiden. Meldet der Plan `target_exists` und gehört
der Bibliotheksordner an genau diesem Ort zu diesem Buch (auch als andere Ausgabe davon), endet
der Import als „Abgebrochen“ mit „Schon in der Bibliothek: …“ und der Wunsch gilt als erfüllt
(`wish.found_in_library`). Nicht bei einem Upgrade-Wunsch und nicht, wenn jemand eine Ausgabe
oder einen Sprecher festgelegt hat: dort entscheidet weiter eine Person. Ein anderer Band im
Zielordner bleibt eine Rückfrage. Dasselbe passiert, wenn ein Import von Hand (oder ein anderer
Lauf) den Wunsch erfüllt, oder wenn der Wunsch abgebrochen wird: ein früherer Import des Wunschs,
der auf eine Entscheidung wartet, wird beendet (`close_waiting_imports`), statt ewig unter
„Importe“ zu stehen. „Erneut ausführen“ geht an einem beendeten Import weiter.

## 3. Ausführen (`execute_import`)

1. Der Buchordner wird in `<Bibliothek>/.audioarr-import/` zusammengebaut. Der Ordner ist
   versteckt und enthält eine `.ignore`, Audiobookshelf übergeht ihn also doppelt. Er muss in
   der Bibliothek liegen, weil nur dort das Verschieben atomar ist.
2. Audiodateien und ein Cover aus dem Download werden per **Hardlink** übernommen. Nur wenn das
   nicht geht (anderes Dateisystem, keine Berechtigung, zu viele Links), wird **kopiert**, vorher
   wird der freie Platz geprüft. `metadata.json` und ein Cover aus dem Katalog werden neu
   geschrieben.
3. Fehlende Autor- und Serienordner werden angelegt, dann wird der fertige Buchordner mit einem
   einzigen `rename` an seinen Platz gelegt. Audiobookshelf sieht nie ein halbes Buch.
4. Bei einem Fehler wird der Arbeitsordner geleert und neu angelegte, leere Ordner werden wieder
   entfernt. Reste eines abgebrochenen Laufs räumt der nächste Lauf weg.

**Upgrade** (`ImportPlan.replaces`, [wuensche.md](wuensche.md#duplikate-und-upgrades)): Der Plan
kennt den Ordner (oder die Datei) des Buchs, das ersetzt wird. Er zählt nicht als Konflikt
(`target_exists`, `duplicate_position`, `already_in_library`). Direkt vor dem `rename` des neuen
Buchordners zieht der alte Ordner nach `<Bibliothek>/.audioarr-recycle/<Zeit>-<Kennung>/`,
ebenfalls versteckt und mit `.ignore`. Kann das neue Buch nicht an seinen Platz, kommt der alte
Ordner zurück. Der Import selbst löscht nie etwas; der Papierkorb-Ordner wird nach der Zeit in
[bibliothek.md](bibliothek.md#papierkorb-leeren) geleert.
Das neue Buch kommt in **denselben Ordner** wie das alte, nicht dorthin, wo das Namensschema es
heute hinlegen würde: Audiobookshelf erkennt einen Eintrag zuerst am Pfad, dann am Inode, also
bleibt es derselbe Eintrag mit Hörfortschritt und Lesezeichen. Die Dateien im Ordner heißen
nach dem Namensschema. Ist das Vorhandene eine einzelne Datei ohne eigenen Ordner, gilt das
Namensschema. Liegen im zu ersetzenden Ordner weitere Bücher, ist das ein `unsafe_path`
(„the book to replace contains other books“), ebenso wenn der Zielordner im zu ersetzenden
Ordner liegt.

**Wiederholbar:** Findet ein zweiter Lauf den Buchordner mit genau den geplanten Audiodateien
(gleicher Inode oder gleicher Inhalt), meldet er `already_present` und ändert nichts. Ein
Ordner mit anderem Inhalt wird nie angefasst (`target_exists`).

**Unterbrochen:** Bricht ein Neustart oder ein Update den Import mitten drin ab, läuft er nach
dem Start noch einmal von vorn, auch wenn er schon beim Übertragen war. Gibt der Auftrag nach
drei Versuchen auf, endet der Import als „fehlgeschlagen“ und lässt sich neu ausführen.

**Rechte:** Neue Ordner bekommen `folder_mode`, neue Dateien `file_mode`. Verlinkte Dateien
behalten ihre Rechte, denn ein Hardlink teilt sie mit der Datei im Download. Ist eine solche
Datei nur für ihren Besitzer lesbar, gibt es die Warnung `source_permissions`.

**Schutz des Downloads (Seeding):** Der Download wird nur gelesen. Kein Umbenennen, kein
`chmod`, kein Schreiben. Hat sich eine Datei seit der Analyse verändert (Größe, Inode), bricht
der Import mit `source_changed` ab.

**Pfadschutz:** Alle Ordner unterhalb der Bibliothek werden ohne Folgen von Verknüpfungen
geöffnet (`O_NOFOLLOW`), geschrieben wird nur über diese Ordner-Handles. Eine in die Bibliothek
gelegte Verknüpfung kann den Import nicht umlenken, auch nicht zwischen Prüfung und Schreiben.
Ordner- und Dateinamen müssen einzelne, nicht versteckte Pfadteile sein, `..` ist unmöglich.

Fehler kommen als `ImportFailedError` mit `code`: `blocked`, `target_exists`, `source_changed`,
`unsafe_path`, `no_space`, `io_error`.

## metadata.json und Cover

Format geprüft am Quelltext von Audiobookshelf (`Book.getAbsMetadataJson` schreibt,
`abmetadataGenerator.parseJson` liest):

```json
{
  "tags": [],
  "chapters": [],
  "title": "Stadt des Verderbens",
  "subtitle": null,
  "authors": ["Robert Jordan", "Brandon Sanderson"],
  "narrators": ["Helmut Krauss"],
  "series": ["Das Rad der Zeit #14"],
  "genres": ["Fantasy"],
  "publishedYear": "2016",
  "publishedDate": null,
  "publisher": "…",
  "description": "…",
  "isbn": null,
  "asin": "B0…",
  "language": "German",
  "explicit": false,
  "abridged": false
}
```

- In der Standard-Reihenfolge der Metadatenquellen einer Bibliothek liest Audiobookshelf
  `metadata.json` zuletzt, sie gewinnt also. Ohne sie hieße die Serie nach dem Ordner „Das Rad
  der Zeit (DE)“.
- Die Sprache steht so da, wie Audiobookshelf sie beim eigenen Audible-Abgleich schreibt
  („German“, „English“).
- **Kapitel:** Leere Listen übergeht Audiobookshelf, dann zählen die Kapitel der Dateien. Hat
  eine einzelne Datei eigene Kapitel, bleiben die. Sonst werden Kapitel aus dem Katalog nur
  geschrieben, wenn ihr Ende höchstens 30 Sekunden vom Ende der Audiodateien abweicht.
  Kapitel ohne Namen heißen „Kapitel N“ bzw. „Chapter N“.
- **Cover:** Bild aus dem Katalog (siehe [Cover-Beschaffung](#cover-beschaffung-ap-036)), sonst
  ein Bild aus dem Download (Vorrang `cover`, `folder`, `front`, sonst das erste). Ist das
  Katalogbild kleiner als 500 Pixel und das im Download größer, gewinnt das im Download. Der
  Name passt zum Inhalt (`cover.jpg`, `cover.png`, `cover.webp`), Audiobookshelf nimmt jede
  Datei namens `cover.*`. Ohne Bild nimmt Audiobookshelf das eingebettete Cover der Audiodatei.
- Ab dem Scan schreibt Audiobookshelf die Datei selbst weiter (bei „Store metadata with item“).
  AudioARR überschreibt sie danach nie.

## Cover-Beschaffung (AP-036)

Code: `backend/src/audioarr/core/covers.py`, Bildgröße in `core/importer/images.py`.

Vor dem Plan holt `import.run` ein Cover aus dem Netz, der Import selbst geht nie online.
Gefragt wird der Reihe nach, bis ein Bild mit mindestens 1000 Pixeln an der kurzen Seite da ist:

1. **Audible in voller Auflösung.** Im Katalog steht das Bild mit 1024 Pixeln
   (`…._SL1024_.jpg`). Ohne die Größenangabe liefert Amazon das Original, meist 2400 Pixel
   oder mehr.
2. **Audible mit 1024 Pixeln**, wenn das Original nicht kommt.
3. **iTunes über Audiobookshelf** (`GET /api/search/books?provider=itunes`), nur wenn Audible
   kein gutes Bild hat und Audiobookshelf eingerichtet ist. Genommen wird der erste Treffer,
   dessen Titel und Autor zum Buch passen. Apple liefert das Bild in der Größe, die im Link
   steht; AudioARR fragt nach 3000 Pixeln, sonst nach der Größe aus dem Treffer.

Kommt kein Bild mit 1000 Pixeln, nimmt AudioARR das größte. Die Größe liest AudioARR aus den
ersten Bytes (JPEG, PNG, WebP), ohne das Bild zu dekodieren. Was nicht passt (kein Bild, mehr
als 10 MB, kein https), zählt als nicht gefunden. Ein Bild unter 500 Pixeln ergibt die Warnung
`cover_small`. Im Verlauf des Imports steht der Schritt „Cover“ mit Quelle und Größe, etwa
„Cover von Audible, 2400 × 2400 Pixel“. Das Bild selbst wird nicht in `import_jobs.result`
gespeichert, nur seine Größe.

## Audio-Testkorpus (AP-131)

`backend/tests/importer/corpus.py` erzeugt die Testdateien bei jedem Testlauf mit ffmpeg aus
Sinustönen und Testbildern, es gibt also nichts zu lizenzieren und keine Binärdateien im
Repository. Die Tabelle `CORPUS` nennt pro Download das erwartete Ergebnis: M4B mit Kapiteln und
Cover, MP3 auf zwei CDs, „Teil N von 10“, Reihenfolge nur aus Tags, FLAC, Ogg Vorbis, Opus,
M4A in Teilen, WAV, fehlender Teil, kaputte Datei, Film, als Bild getarntes Programm.

```bash
cd backend && uv run pytest -m audio
```

In der CI ist ffmpeg in der Prüfstufe installiert und `AUDIOARR_REQUIRE_FFMPEG=1` gesetzt:
Fehlt ffmpeg, schlagen die Tests fehl, statt übersprungen zu werden. Lokal ohne ffmpeg werden
sie übersprungen.

## Noch offen

- Probebetrieb (AP-132): ein Import in eine Test-Bibliothek mit dem echten Audiobookshelf, dabei
  `metadata.json` mit einer Datei vergleichen, die Audiobookshelf selbst geschrieben hat.
