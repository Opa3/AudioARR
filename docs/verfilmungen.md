# Verfilmungen

Auf der Seite eines Hörbuchs zeigt AudioARR, welche Filme und Serien auf dem Buch beruhen, zum
Beispiel dass „Dune“ (2021) und „Dune: Part Two“ (2024) zum ersten Dune-Buch gehören. Die
Angabe kommt von Wikidata. **Der Schalter ist aus**: Einstellungen → Metadaten → „Verfilmungen
zu Büchern“ → „Verfilmungen anzeigen“. Aus heißt: AudioARR fragt Wikidata nie.

Code: `backend/src/audioarr/integrations/knowledge/` (Schnittstelle `base.py`, Namensvergleich
`names.py`, Wikidata `wikidata.py`), `core/adaptations.py` (Merkzettel), Route
`GET /api/v1/discover/books/{asin}/adaptations` in `api/v1/discover.py`, Einstellungs-Abschnitt
`adaptations` (`core/settings/schema.py`), Abschnitt auf der Seite
`frontend/src/lib/book/Adaptations.svelte`. Keine Tabelle, keine Migration.

## Wie AudioARR die Filme findet

Audible kennt ein Buch an Titel und Autor, Wikidata an einer Nummer. So geht AudioARR vor:

1. Die Route liest Titel, Autoren und Sprache der Ausgabe aus dem Katalog von Audible. Ist der
   Schalter aus, antwortet sie `off`, ohne Audible oder Wikidata zu fragen.
2. AudioARR sucht den Titel bei Wikidata (`wbsearchentities`, in der Sprache der Ausgabe und auf
   Englisch, einmal mit dem ganzen Titel und einmal ohne Untertitel) und bekommt bis zu 40 mögliche Werke.
3. Eine SPARQL-Abfrage liest zu diesen Werken Titel, Autoren und die Filme und Serien, die darauf
   beruhen (`P144` „beruht auf“, auch rückwärts über `P4969` „Abgeleitetes Werk“, und die ganze
   Buchreihe, zu der das Buch gehört, über `P179`). Nur ein Film oder eine Serie **mit TMDB-Nummer**
   (`P4947`, `P4983`) zählt: Mit dieser Nummer kennen Seerr und Filmarr den Titel. Die Namen in
   Deutsch, Englisch und `mul` stehen je in einer eigenen Spalte und das Jahr ist das früheste
   (`MIN`): So ist eine Zeile ein Film eines Werks und nicht jede Kombination aus Namen und
   Erscheinungsdaten je Land, und die Antwort bleibt unter der Grenze von 3000 Zeilen. Wird sie
   doch erreicht, steht eine Warnung im Log.
4. Ein Werk gilt nur, wenn **sein Titel der des Buchs ist** (ohne Artikel, Satzzeichen und
   Klammern) **und ein Autor derselben Person entspricht**: gleicher Nachname und gleicher
   erster Buchstabe des Vornamens („Joanne Rowling“ und „J. K. Rowling“, aber nicht „Frank“ und
   „Brian Herbert“; zwei Wörter in der anderen Reihenfolge sind dieselbe Person: „Cixin Liu“ und
   „Liu Cixin“). Übersetzer und Herausgeber, die Audible bei den Autoren führt, zählen nicht. So zeigt „Dune“ von Frank Herbert nicht die Filme zu „Dune Messiah“. Der volle Titel
   geht vor: „Dune: Messiah“ ist das Buch „Dune Messiah“, nicht „Dune“. Erst wenn kein Werk so
   heißt, darf ein Untertitel wegfallen, aber nur einer, der nichts hinzufügt: „Dune: Roman“,
   „Project Hail Mary: A Novel“ oder „Dune – Der Wüstenplanet“ (der Untertitel ist ein anderer Titel
   desselben Buchs). „Dune: Messiah“ ist nie „Dune“: lieber keine Verfilmung als die falsche.
5. Höchstens zwölf Filme und Serien, zuerst die, die auf genau diesem Buch beruhen, dann die auf
   der ganzen Buchreihe, jeweils nach Jahr.

Die Abfragen gehen an `www.wikidata.org` (Suche) und `query.wikidata.org` (SPARQL), ohne
Anmeldung. Der Aufrufer nennt sich `AudioARR/<Version>`, ohne Angaben zu einer Person.
Gesendet werden Titel und Autoren des Buchs, sonst nichts.

## Merkzettel

Wikidata ändert sich selten, deshalb behält AudioARR die Antworten **im Speicher** (nicht in der
Datenbank): mit Filmen einen Tag, ohne Filme sechs Stunden, „Wikidata antwortet nicht“ fünf
Minuten (damit eine offene Seite nicht dauernd neu fragt, solange es hakt), höchstens 2000
Bücher. Alle Ausgaben eines Buchs teilen die Antwort. Ein Neustart vergisst alles.

## Was die Seite zeigt

Unter der Beschreibung eines Buchs steht „Verfilmungen“: je Film oder Serie der Titel in der
Sprache der Oberfläche (sonst in der anderen) mit Jahr, „Film“ oder „Serie“ mit dem Hinweis
„Beruht auf diesem Buch“ oder „Beruht auf der ganzen Buchreihe“ und ein Link zu Wikidata. Ohne
Filme, mit ausgeschaltetem Schalter und wenn Wikidata nicht antwortet, bleibt der Abschnitt
weg. Die Route steht auch Nutzern der Request-App offen (`@for_users`): sie zeigt nichts
Persönliches.

### Mit Filmarr: ansehen oder anfragen

Ist Filmarr verbunden (Einstellungen → Verbindungen, [filmarr.md](filmarr.md)), fragt die Route
Filmarr nach den Filmen: `GET /api/v1/links/titles?tmdb=movie:438631&tmdb=tv:1399` mit dem
API-Key (Gegenstück dort: `docs/buchvorlagen.md`). Daraus kommt pro Film das Feld `links`:

- `watch_url`: der Titel in Jellyfin. Die Seite zeigt „In Jellyfin ansehen“.
- `available` ohne `watch_url`: die Dateien sind da, Jellyfin hat sie noch nicht eingelesen. Die
  Seite sagt das, statt zum Anfragen zu raten.
- sonst `request_url`: die Seite des Titels in Seerr, „In Seerr anfragen“.
- `filmarr_url`: die Seite des Titels in Filmarr, „In Filmarr öffnen“, **nur für Admins**: AudioARR
  weiß nicht, wer in Filmarr hineindarf.

Die Adressen kommen von Filmarr und werden nur als Link benutzt, wenn sie mit `http://` oder
`https://` beginnen. Ohne Filmarr, mit einem Filmarr, das diese Route noch nicht hat (ältere
Versionen), oder wenn es nicht antwortet (höchstens 5 Sekunden), stehen die Filme ohne Links da
und nichts bricht. Gemerkt wird die Antwort nicht: Filmarr liest nur aus seiner Datenbank.

## Für Filmarr: das Hörbuch zu einem Buch

Filmarr zeigt auf der Seite eines Films das Buch, auf dem er beruht (dort `docs/buchvorlagen.md`),
und fragt AudioARR, welches Hörbuch das ist, um dorthin zu verlinken. Es liest mit dem API-Key
von AudioARR: `GET /api/v1/links/audiobook?title=…&title=…&author=…` (die Titel in mehreren
Sprachen und alle Autoren, je mehrfach; nur für Admins und den API-Key, Code
`api/v1/links.py` und `core/audiobook_links.py`).

- AudioARR sucht bei Audible zu jedem Titel (höchstens drei) mit dem ersten Autor. Ein Treffer
  zählt nur nach denselben Regeln wie oben: Titel einer der Titel (oder mit einem Untertitel, der
  nichts hinzufügt), Autor einer der Autoren, der volle Titel vor dem mit Untertitel.
- Gibt es mehrere gleich gut passende Produktionen, gewinnt die in der bevorzugten Sprache
  (Einstellungen → Bibliothek), ungekürzt vor gekürzt, sonst die Reihenfolge von Audible. Eine
  Produktion mit dem Titel wie geschrieben schlägt eine mit Untertitel, auch in der anderen Sprache.
- Die Antwort sagt `found` oder `none`. Bei `found` kommen ASIN, Titel, Autoren, Sprecher und
  Sprache, `path` (`/app/books/<ASIN>`, die Seite in der Request-App; Filmarr setzt die
  öffentliche Adresse von AudioARR davor) und ob das Buch in der Bibliothek ist (`owned`) oder
  angefragt (`requested`). Antwortet Audible nicht, ist es ein 502.
- Der Schalter „Verfilmungen anzeigen“ gilt dafür nicht, er betrifft nur die Seite des Buchs in
  AudioARR. In Filmarr entscheidet dessen eigener Schalter, ob die Frage überhaupt gestellt wird.

## Von Claude gewählt

- Wikidata als Quelle: Audible und TMDB kennen keine „beruht auf“-Angabe. Die Daten sind so gut,
  wie Wikidata gepflegt ist; bei bekannten Romanverfilmungen ist das in der Regel der Fall.
- Standard aus; ein Schalter nur für diese Funktion.
- Streng beim Vergleich von Titel und Autor: lieber keine Verfilmung als die falsche.
- Keine Tabelle: eine Seite löst höchstens eine Suche und eine Abfrage aus, der Speicher genügt.
- Filmarr fragt die Gegenrichtung (Film → Buch) selbst bei Wikidata, es hat dafür einen eigenen
  Schalter (dort `docs/buchvorlagen.md`). Jede App kommt ohne die andere aus.

## Für den Probebetrieb offen

Die Abfragen sind gegen Antworten im Standardformat getestet, nicht gegen das echte Wikidata (aus
dem Entwicklungsrechner nicht erreichbar). Beim ersten Versuch auf YAMS prüfen: Der Schalter
steht auf „an“, dann zeigt die Seite von „Dune“ (Frank Herbert) „Dune“ (2021) und „Dune: Part
Two“, und eine Buchreihe mit Serie (zum Beispiel „Game of Thrones“) zeigt die Serie bei „Beruht
auf der ganzen Buchreihe“. Zeigt ein bekanntes Buch nichts, steht im Protokoll eine Warnung, wenn
Wikidata nicht geantwortet hat; sonst kennt Wikidata die Verfilmung nicht oder unter einem
anderen Titel.
