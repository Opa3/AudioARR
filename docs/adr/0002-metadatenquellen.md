# 0002 – Metadatenquellen

Datum: 15.11.2026 · Stand: angenommen

## Entscheidung

- **Hauptquelle ist Audible über Audnexus**, für die Regionen DE und US. Die ASIN ist die
  Kennung einer Ausgabe. Audiobookshelf nutzt dieselbe Quelle, dadurch passen Titel, Serien und
  Bandnummern zu dem, was Audiobookshelf später selbst anzeigt.
- **Hardcover ist die zweite Quelle** für Serienreihenfolge und Werke. Das Token wird in der
  Oberfläche eingetragen.
- Die Suche von Audiobookshelf dient als Ausweichquelle, falls die Hauptquelle ausfällt.
- Deutsche und englische Ausgaben werden als **getrennte Serien** geführt und miteinander
  verknüpft, weil die Bandaufteilung abweichen kann (Das Rad der Zeit: 37 deutsche Bände, 14
  im Original).
- Alle Quellen stecken hinter der Schnittstelle `MetadataProvider`. Weitere Quellen lassen
  sich ergänzen, ohne die Fachlogik zu ändern.

## Begründung

Die Kernanforderung ist, dass ein Buch in der richtigen Serie mit der richtigen Bandnummer
landet. Das gelingt am zuverlässigsten, wenn AudioARR dieselben Daten verwendet wie das
Zielsystem. Eine zweite Quelle fängt Lücken und Fehler bei Serien auf.

## Umsetzung (AP-031, 15.11.2026)

„Audible über Audnexus“ heißt im Code (`integrations/metadata/audnexus.py`, Anbietername
`audible`):

- **Suche, Ausgaben und Serien** kommen direkt aus der öffentlichen Katalog-API von Audible
  (`api.audible.de` für DE, `api.audible.com` für US). Audnexus und Audiobookshelf lesen
  denselben Katalog, Titel, Seriennamen und Bandnummern sind also dieselben. Audnexus selbst kann
  die Bände einer Serie nicht auflisten und reicht den Inhaltstyp nicht durch, an dem Audible
  Hörspiele kennzeichnet.
- **Kapitel** kommen von Audnexus (`api.audnex.us`), weil Audible sie nur angemeldeten Clients
  gibt.
- Beide APIs brauchen **kein Token**.
- **Lesung oder Hörspiel:** Hörspiel ist, was Audible mit dem Inhaltstyp `Performance` führt
  oder im Titel so nennt („Hörspiel“, „Dramatized Adaptation“). Normale Produkte sind Lesungen,
  alles andere (Vorträge, Shows) bleibt offen.
- **Gekürzt:** aus `format_type`. Die Suche listet ungekürzte Ausgaben vor gekürzten.
- **Sprache und Region:** Deutsch sucht im deutschen Katalog, Englisch im US-Katalog. Ohne
  Sprachangabe werden beide gefragt. Eine ASIN wird notfalls auch im anderen Katalog gesucht.
- Antworten liegen in einem Zwischenspeicher im Arbeitsspeicher (Suche 1 Stunde, Ausgaben 24
  Stunden, Serien 12 Stunden, Kapitel 7 Tage, „nicht gefunden“ 15 Minuten). Anfragen sind
  begrenzt auf 3 pro Sekunde an Audible und 60 pro Minute an Audnexus. Audnexus erlaubt 100 pro
  Minute und IP, und Audiobookshelf im selben Netz zählt mit.

## Umsetzung Hardcover (AP-032, 18.11.2026)

Hardcover (`integrations/metadata/hardcover.py`, Abgleich in `core/hardcover.py`) ergänzt die
Reihenfolge einer Serie. Es ist kein `MetadataProvider`: Suche, Ausgaben und Bandaufteilung
bleiben bei Audible, Hardcover liefert nur Bandnummern und die Werke einer Serie.

- **Zugang:** GraphQL unter `https://api.hardcover.app/v1/graphql` mit dem persönlichen Token
  aus den Kontoeinstellungen von Hardcover. Ein eingefügtes „Bearer “ wird entfernt. Tokens
  laufen ab (Standard ein Jahr), dann antwortet Hardcover mit 401.
- **Grenzen von Hardcover:** 60 Anfragen pro Minute, 5000 pro Tag, jedes Feld oberster Ebene
  zählt als eine Anfrage; Abfragen höchstens drei Ebenen tief, `_like` und `_regex` gesperrt.
  AudioARR stellt deshalb flache Abfragen mit genau einem Feld, höchstens eine pro Sekunde, und
  hält Antworten 12 Stunden.
- **Zuordnung:** Ausgaben über ASIN oder ISBN-13 → Buch bei Hardcover → `book_series`. Es zählt
  nur eine Serie mit denselben bedeutsamen Wörtern im Namen („Das Rad der Zeit“ = „Rad der
  Zeit“). Eine deutsche Ausgabe, die Hardcover nur unter der englischen Serie führt, bleibt
  unberührt, weil deutsche Ausgaben ein Buch oft auf mehrere Bände verteilen. Sammelbände
  (`compilation`) und Bücher mit zwei verschiedenen Nummern werden übergangen.
- **Ergänzen, nie überschreiben:** Nur Bände ohne Nummer bekommen die von Hardcover. Weichen
  beide ab, zeigt AudioARR das an und ändert nichts. Nennt Audible später eine Nummer, gilt die
  von Audible. Die Kennungen landen in `series.hardcover_id` und `books.hardcover_id`.
- **Wann:** von selbst, wenn das Einlesen der Bibliothek die Bände einer Serie holt und einer
  davon keine Nummer hat, und auf Knopfdruck auf der Serienseite
  (`POST /api/v1/series/{id}/hardcover`). Der Knopf zeigt zusätzlich die Bücher der Serie bei
  Hardcover, zu denen der Katalog keinen Band hat, meist Bücher ohne Hörbuch.
- Abgeschaltet oder ohne Token fragt AudioARR Hardcover nie.

Die Abfragen folgen der Dokumentation von Hardcover. Ein Lauf gegen die echte API steht noch
aus (Probebetrieb).

## Umsetzung Ausweichquelle Audiobookshelf (AP-033, 18.11.2026)

Audiobookshelf hat einen eigenen Weg zum Katalog von Audible (Reiter „Match“, Anbieter
`audible.de` und `audible`). Scheitern AudioARRs eigene Anfragen an Audible (keine Antwort,
gesperrt, unerwartete Antwort), fragt `WithLibraryFallback`
(`integrations/metadata/fallback.py`) dort nach:

- **Suche und Ausgabe per ASIN** springen ein: Deutsch fragt `audible.de`, Englisch `audible`,
  ohne Sprache beide. Eine ASIN als Titel findet genau diese Ausgabe. So bleiben Suchen und
  Wünschen möglich.
- **Serienbände, Bücher eines Autors und Kapitel** nicht, weil die Suche von Audiobookshelf
  sie nicht liefert. Dort bleibt der Fehler von Audible stehen; die Jobs versuchen es später
  wieder.
- Was fehlt: die Audible-Kennung der Serie (der Katalog findet die Serie über Name, Autor und
  Sprache und lernt die Kennung, sobald Audible wieder antwortet), der Erscheinungstag und
  Lesung oder Hörspiel (nur am Titel erkannt). Treffer ohne ASIN oder in anderen Sprachen als
  Deutsch und Englisch fallen weg.
- Ausgaben aus dieser Quelle tragen `metadata_source = audiobookshelf`. Die Suche in der
  Oberfläche sagt dazu, dass Audible gerade nicht antwortet.
- Ohne eingerichtetes Audiobookshelf gibt es keine Ausweichquelle; ist es ebenfalls nicht
  erreichbar, kommt der Fehler von Audible.

Die Felder der Audible-Treffer folgen der API-Dokumentation von Audiobookshelf und dessen
Audible-Anbieter. Ein Lauf gegen das echte Audiobookshelf steht noch aus (Probebetrieb).

