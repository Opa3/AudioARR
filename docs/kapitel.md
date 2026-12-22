# Kapitelmarken prüfen und reparieren

AudioARR prüft bei jedem Buch der Bibliothek, ob es brauchbare Kapitel hat. Fehlen sie oder sind
sie kaputt, holt es die Kapitel der Ausgabe von Audible (über Audnexus) und legt sie über das
Audio. Seite: Bibliothek → „Kapitelmarken prüfen und reparieren“ (`/library/chapters`).

Code: `backend/src/audioarr/core/chapters/` (Prüfung `check.py`, Vorschlag `proposal.py`,
Datenbank `store.py`), `backend/src/audioarr/jobs/chapters.py` (Jobs und Aktionen),
`backend/src/audioarr/api/v1/chapters.py`, Oberfläche `frontend/src/routes/library/chapters/` und
`frontend/src/lib/chapters/`.

## Was eine Reparatur ändert

- Geändert werden **nur die Kapitel, die Audiobookshelf für das Buch führt**
  (`POST /api/items/{id}/chapters`). Keine Audiodatei wird angefasst, auch keine Tags. Hardlinks
  zu laufenden Torrents bleiben deshalb unberührt.
- Die Kapitel von vorher werden gespeichert. **Rückgängig** stellt sie wieder her.
- Kapitel in die Dateien zu schreiben (`embed-metadata` von Audiobookshelf) ist mit Absicht
  nicht dabei: das ändert Dateien an Ort und Stelle. Wer ein Buch zu M4B umwandelt, bekommt die
  Kapitel ohnehin in die Datei ([m4b.md](m4b.md)).
- Solange für das Buch eine M4B-Umwandlung läuft, wird nicht repariert.
- Haben sich die Audiodateien seit der Prüfung geändert (andere Laufzeit), wird das Buch neu
  geprüft und nichts geändert.

## Prüfung

Der Job `chapters.check` läuft beim Start, danach alle 12 Stunden und über „Jetzt prüfen“. Er
liest für alle Bücher, die Audiobookshelf kennt, Kapitel und Audiodateien
(`POST /api/items/batch/get`, 25 Bücher pro Anfrage) und speichert pro Buch eine Zeile in
`chapter_checks`. Bücher ohne Audiodatei haben keine Zeile. Zeilen von Büchern, die fehlen oder
die Audiobookshelf nicht mehr führt, werden gelöscht.

Die Länge eines Buchs ist die Summe seiner Audiodateien, ersatzweise die Laufzeit, die
Audiobookshelf nennt.

| Zustand | Bedeutung |
| --- | --- |
| `ok` | Die Kapitel sind in Ordnung |
| `missing` | Keine Kapitel (`none`) oder ein einziges für das ganze Buch (`single`), bei Büchern ab 30 Minuten |
| `broken` | Die Zeiten stimmen nicht, siehe Gründe unten |
| `tracks` | Jede Audiodatei ist genau ein Kapitel, und kein Name sagt mehr als eine Nummer (`track_names`). Das spielt normal ab und zählt deshalb nicht zu den Problemen |

Gründe für `broken`:

| Grund | Bedeutung |
| --- | --- |
| `overlap` | Kapitel stehen in falscher Reihenfolge oder beginnen mehr als 1 Sekunde vor dem Ende des vorigen |
| `empty` | Kapitel ohne Länge |
| `beyond_end` | Kapitel beginnen hinter dem Ende des Audios oder reichen mehr als 5 Sekunden darüber hinaus |
| `ends_early` | Das letzte Kapitel endet mehr als 30 Sekunden (bei langen Büchern 0,5 % der Laufzeit) vor dem Ende |
| `gap` | Strecken ohne Kapitel von mehr als 10 Sekunden, vor dem ersten Kapitel oder zwischen zweien |

Ob ein Name „nichts sagt“, entscheidet dieselbe Regel wie bei der M4B-Umwandlung
(`core/m4b/chapters.py`, `names_say_nothing`): Nummern, „Track 03“, „Kapitel 5“ sowie Titel,
Serie und Autor des Buchs zählen nicht als Name.

## Vorschlag von Audible

Nach der Prüfung fragt AudioARR für jedes Buch, das nicht `ok` ist und nicht „so gelassen“
wurde, die Kapitel bei Audnexus ab (`GET /books/{asin}/chapters`). Pro Lauf sind es 60 Bücher,
der Rest folgt gleich danach im Job `chapters.lookup`. Eine Antwort gilt 30 Tage, danach wird
neu gefragt. Antwortet Audible nicht, endet der Lauf und die nächste Prüfung fragt weiter.

Welche Ausgabe gefragt wird, in dieser Reihenfolge, bis eine genau passt:

1. eine ASIN, die eine Person auf der Seite genannt hat,
2. die ASIN des Ordners aus `metadata.json` oder Audiobookshelf,
3. die Ausgabe, die AudioARR dem Buch zugeordnet hat,
4. die ASIN des Ordners, auch wenn sie als falsch erkannt wurde.

Die Laufzeit entscheidet, ob die Kapitel zu diesem Audio gehören. Audible setzt vor und hinter
ein Buch eigene kurze Clips (`brandIntroDurationMs`, `brandOutroDurationMs`), die in Dateien aus
anderer Quelle fehlen. AudioARR rechnet deshalb beide Fälle, mit und ohne Clips, und nimmt den,
der näher an der Länge des Buchs liegt. Ohne Clips werden die Kapitel um den Vorspann nach vorn
geschoben. Das erste Kapitel beginnt immer bei 0, das letzte endet mit dem Audio.

| Ergebnis | Bedeutung |
| --- | --- |
| `exact` | Höchstens 3 Sekunden Unterschied, und Audible steht für die Zeiten ein (`isAccurate`). Die Kapitel können ohne Rückfrage übernommen werden |
| `close` | Bis 30 Sekunden Unterschied, oder Audible steht nicht für die Zeiten ein. Nur nach einem Blick einer Person („Vergleichen“, dann „Trotzdem übernehmen“) |
| `mismatch` | Größerer Unterschied: wohl eine andere Aufnahme. Nichts zu übernehmen |
| `no_chapters` | Audible hat für die Ausgabe keine oder nur ein Kapitel |
| `no_asin` | Niemand weiß, welche Ausgabe das Buch ist. Auf der Seite lässt sich eine ASIN nennen |
| `unavailable` | Audible hat nicht geantwortet, die nächste Prüfung fragt erneut |

Ändert sich die Länge eines Buchs (andere Dateien), verfällt der Vorschlag und wird neu geholt.

## Reparieren

- **Einzeln** auf der Seite: „Reparieren“ bei Büchern, deren Kapitel genau passen. Bei
  ungefährer Laufzeit zeigt „Vergleichen“ die Kapitel von jetzt neben denen von Audible, erst
  dort gibt es „Trotzdem übernehmen“.
- **Alle sicheren**: „Alle reparieren“ repariert alle Bücher mit fehlenden oder kaputten
  Kapiteln, deren Vorschlag `exact` ist (Job `chapters.repair`). In der Ansicht „Nur Dateien“
  ersetzt „Alle ersetzen“ dasselbe für Bücher mit dem Zustand `tracks`.
- **Von selbst**: Mit `library.chapters_auto_repair` (Einstellungen → Bibliothek, Standard aus)
  werden nach jeder Prüfung Bücher mit fehlenden oder kaputten Kapiteln repariert, wenn der
  Vorschlag `exact` ist. Bücher mit dem Zustand `tracks` und alles, was nur ungefähr passt,
  warten immer auf eine Person.
- **So lassen** nimmt ein Buch aus den Problemen heraus, bis seine Kapitel in Ordnung sind oder
  jemand „Wieder zeigen“ wählt.
- **Andere Ausgabe**: Im Vergleich lässt sich eine ASIN eintragen. Sie wird für das Buch
  gemerkt und zuerst gefragt.

Jede Reparatur und jedes Rückgängig steht im Verlauf (`chapters.repaired`,
`chapters.restored`), mit dem Namen der Person oder „System“ bei der automatischen Reparatur.

## API

Nur für Admins.

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/chapters?view=&fit=&q=&limit=&offset=` | Ergebnis der letzten Prüfung mit Zahlen. `view`: `problems` (Standard: `missing` und `broken`, ohne „so gelassen“), `missing`, `broken`, `tracks`, `repaired`, `ignored`, `all` |
| `POST /api/v1/library/chapters/check` | Jetzt prüfen (202). Eine wartende Prüfung wird nicht doppelt eingereiht |
| `POST /api/v1/library/chapters/repair` | `{"statuses": ["missing", "broken"]}`: alle sicheren Bücher dieser Zustände reparieren (202), Antwort `queued` |
| `GET /api/v1/library/chapters/{id}` | Ein Buch: Kapitel von jetzt (`current`), von Audible (`proposed`) und von vor der Reparatur (`previous`) |
| `POST /api/v1/library/chapters/{id}/lookup` | Buch neu lesen und Audible jetzt fragen. `{"asin": "B0…"}` nennt eine andere Ausgabe, `{"forget_asin": true}` vergisst sie |
| `POST /api/v1/library/chapters/{id}/repair` | Kapitel von Audible übernehmen. `{"allow_close": true}` auch bei ungefährer Laufzeit |
| `POST /api/v1/library/chapters/{id}/undo` | Kapitel von vor der Reparatur wiederherstellen |
| `POST /api/v1/library/chapters/{id}/ignore` | `{"ignored": true}` lässt ein Buch so, `false` zeigt es wieder |

`{id}` ist die ID des Bibliothekseintrags (`library_items.id`). Was nicht geht, kommt als 409
mit einem deutschen Satz zurück, zum Beispiel wenn eine M4B-Umwandlung läuft. 502 heißt,
Audiobookshelf hat nicht geantwortet.

## Noch offen

- Gegen ein echtes Audiobookshelf und echte Antworten von Audnexus ist das noch nicht erprobt,
  die Tests laufen mit Nachbauten. Insbesondere „Rückgängig“ bei einem Buch, das vorher gar
  keine Kapitel hatte (leere Kapitelliste an Audiobookshelf).
- Kapitel in die Dateien schreiben, siehe oben.
