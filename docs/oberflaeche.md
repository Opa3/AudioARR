# Oberfläche: Bibliothek, Wünsche und Aktivität

Die Seiten bauen nur auf der API auf ([wuensche.md](wuensche.md), [suche.md](suche.md),
[downloads.md](downloads.md)). Code: `frontend/src/routes/+layout.svelte` (Rahmen),
`routes/+page.svelte` (Übersicht), `routes/library/`,
`routes/wishes/`, `routes/calendar/`, `routes/activity/`, Bausteine in `frontend/src/lib/admin/`,
`lib/library/`, `lib/wishes/`
und `lib/activity/`, API-Aufrufe in `lib/api/overview.ts`, `library.ts`, `inventory.ts`, `catalog.ts`,
`wishes.ts`, `imports.ts`, `activity.ts`.

## Rahmen des Admin-Bereichs

- **Seitenleiste** (ab 1024 px Breite): oben das Zeichen mit dem Schild „Admin“, darunter die
  Seiten in Gruppen. Ohne Überschrift die **Übersicht** und, wenn man sie eingeschaltet hat, die
  **Gesamtübersicht** (`shown` am Eintrag in `lib/admin/pages.ts`: die Seitenleiste und „Suchen
  oder springen“ zeigen ihn nur, solange der Schalter in den Einstellungen an ist,
  [gesamtuebersicht.md](gesamtuebersicht.md)); **Medien** mit Bibliothek, Wünsche,
  Listen, Kalender; **Betrieb** mit Aktivität, Meldungen, Statistik, System; **Verwaltung** mit
  Nutzer und Einstellungen. Neben „Wünsche“ steht, wie viele auf Freigabe und damit auf einen
  Admin warten (ohne die, deren Rückfrage noch auf die Person wartet; der Hinweis am Mauszeiger
  nennt, wie viele davon eine Antwort haben), neben „Meldungen“, wie viele offen sind; beide
  Zahlen folgen den Live-Ereignissen. Rollen ohne
  Admin-Rechte sehen nur ihre Einträge, in denselben Gruppen. Die Liste der Seiten steht in
  `lib/admin/pages.ts`.
- **Unten in der Seitenleiste** „Request-App“ und das **Konto**: Anfangsbuchstabe, Name und
  Rolle. Ein Klick öffnet ein Menü mit Sprache, Design (System, Hell, Dunkel), Farbthema
  ([Farbthemen](#farbthemen)), „Einführung“ und „Abmelden“ (`lib/admin/AccountMenu.svelte`).
- **Leiste oben**: links **„Suchen oder springen“** (`lib/admin/JumpBox.svelte`, auch mit
  `Strg K`, am Mac `⌘K`): Wer den Anfang eines Seitennamens tippt, springt mit Enter dorthin,
  auch zu den Reitern der Einstellungen und zu den Seiten unter der Bibliothek („Bibliothek
  prüfen“, „Swipen“, „Umsortieren“, „Bestand zu M4B“, „Kapitelmarken“, „Ordner ohne Buch“).
  Alles andere lässt sich als Suche abschicken: in der eigenen Bibliothek
  (`/library?view=books&q=…`) oder im Katalog, um es zu wünschen (`/wishes?q=…`). Pfeiltasten
  wählen, `Esc` schließt. Rechts steht für Admins der **Zustand** aus den Prüfungen der
  Systemseite: „Alles in Ordnung“, „Hinweise: n“ oder „Probleme: n“, mit Link zur Systemseite.
- **Schmale Bildschirme**: oben das Zeichen, die Lupe für „Suchen oder springen“, der Punkt
  für den Zustand und das Konto. Darunter stehen die Seiten in einer Zeile, die sich seitlich
  schieben lässt; der Eintrag der offenen Seite bleibt im Bild.

### Schriften im Admin-Bereich

Wie in der Request-App gibt es zwei Schriften. **Newsreader** (mittelstark, etwas enger) trägt
die Titel: den Titel jeder Seite (`PageHeader`, Klasse `title-admin`, 34 px, ab 640 px 40 px),
damit auch Buch-, Serien-, Autoren- und Listennamen auf ihren eigenen Seiten, die Abschnitte
„Wartet auf dich“ und „Läuft gerade“ der Übersicht und „Schon gewünscht“ unter den Lücken
(`title-section`), den Namen einer Serie in den Lücken, den Titel eines Buchs auf der Karte beim
Swipen und „Swipen“ selbst am Handy. **Hanken Grotesk** trägt alles andere: Text, Knöpfe,
Zeilen, Tabellen und die kleineren Überschriften (halbfett), die Titel von Büchern in Listen und
Zeilen, die man überfliegt oder anklickt, die großen Zahlen der Übersicht und den Namen im
Zeichen von AudioARR.

Vorgabe war Newsreader für Buchtitel und große Überschriften auch im Admin-Bereich. Dazu gewählt:

- Schibsted Grotesk fällt ganz weg. Damit haben beide Bereiche dieselben zwei Schriften, und ein
  Schriftpaket weniger wird geladen. Die kleineren Überschriften, bisher Schibsted mittelstark,
  sind jetzt Hanken Grotesk halbfett, damit sie gleich kräftig bleiben.
- Buchtitel in Zeilen und Listen (Wünsche, Bibliothek, Aktivität, Kalender, Meldungen, Listen)
  bleiben in Hanken Grotesk, wie im Prototyp alles, was man antippt oder überfliegt. Newsreader
  bekommt ein Buchtitel dort, wo er die Überschrift ist.
- Die Seitentitel sind kleiner als in der Request-App (40 statt 64 px auf breiten
  Bildschirmen), weil die Seiten des Admin-Bereichs dicht sind.

## Breite Bildschirme

Ab 2000 px Breite (Variante `uw` in `routes/layout.css`) nutzen Admin-Bereich und Request-App den
Platz auf Ultrawide-Monitoren. Darunter sieht alles aus wie bisher.

- Der Inhalt steht mittig und ist höchstens 2048 px breit, ab 2800 px Fensterbreite 2560 px
  (`--frame`, angewandt mit `uw:frame-x` auf `main` und die Kopfleiste).
- Listen stehen in mehreren Spalten (`uw-rows`). Die Karten der Einstellungen, der Systemseite und
  der Statistik fließen in Spalten (`uw-cards`). Jede Karte ist dafür ein direktes Kind der Liste,
  ein Rahmen um mehrere zählt als eine. Brauchen die Karten mehr Platz als 576 px, setzt die Seite
  `--uw-card` (Statistik: 768 px).
- Seiten, die sich gestreckt schlecht lesen, bleiben schmal: `data-page="narrow"` (928 px) oder
  `data-page="detail"` (1280 px) auf einem direkten Kind von `main`.

## Übersicht (`/`, nur Admins)

Die Startseite des Admin-Bereichs. Sie fragt `GET /api/v1/overview` (eine Antwort für die ganze
Seite, nur für Admins) und lädt bei Live-Ereignissen neu.

- **Wartet auf dich**: je eine Zeile mit Zahl und Knopf für Wünsche, die auf Freigabe warten
  (seit wann der älteste, von wem; „Prüfen“), Wünsche mit dem Stand „Eingriff nötig“ oder
  „Fehlgeschlagen“ („Entscheiden“; beide Knöpfe öffnen den passenden Reiter der Seite
  „Wünsche“), offene Meldungen (die zuletzt geänderte mit Titel, Grund und Melder;
  „Ansehen“ führt bei genau einer direkt hin) und Vorschläge der Bibliotheksprüfung, über die
  noch niemand entschieden hat („Swipen“). Zeilen ohne Aufgabe fehlen; wartet nichts, steht das
  da.
- **Läuft gerade**: bis zu fünf Wünsche, an denen AudioARR arbeitet, die am weitesten
  fortgeschrittenen zuerst (M4B, Import, Download, Suche), mit Cover, „Wunsch von …“ und
  Restzeit unter dem Titel, Stufe, Balken und Prozent, wie sie der
  [Stand einer Anfrage](#stand-einer-anfrage-ap-190) liefert. Ist die Liste schmaler als 672 px,
  stehen Stufe, Balken und Prozent in einer zweiten Zeile. Jede Zeile führt zum Wunsch, „Alle
  ansehen“ zur Aktivität.
- **Dienste** (ganz oben, über die ganze Breite, wie in Filmarr): eine Kachel je eingerichteter
  Verbindung (Audiobookshelf, Prowlarr, qBittorrent, SABnzbd, MyAnonamouse, Websuche, Filmarr)
  mit Punkt, Name und der Version, die der Dienst nennt; ist ein Dienst nicht in Ordnung, steht
  statt der Version „Warnung“ oder „Fehler“. Darunter jede Prüfung der Systemseite, die nicht
  in Ordnung ist, mit ihrem vollen Text. „System“ führt zur Systemseite.
- **Speicher**: belegt und frei im Ordner der Bibliothek, darunter die Größe aller Hörbücher
  und ihr Anteil an der ganzen Festplatte (dunkler Teil des Balkens; der helle ist alles andere,
  was dort liegt). Die Größe stammt aus dem letzten Einlesen des Bestands und dem, was AudioARR
  seitdem angelegt hat. Fehlt, wenn sich der Ordner nicht messen lässt.
- **Neu in der Bibliothek**: die drei Bücher, deren Ordner zuletzt dazukamen, mit Cover; ein
  Klick sucht das Buch in der Bibliothek, „Bibliothek“ zeigt alle, das neueste zuerst.

## Bibliothek (`/library`)

Zeigt den Katalog mit dem Zustand jedes Buchs:

| Zustand | Bedeutung |
| --- | --- |
| Vorhanden | Ein Bibliothekseintrag (`library_items`) zeigt auf das Buch und fehlt nicht (`is_missing`) |
| Gewünscht | Ein offener Wunsch fragt nach dem Buch |
| Fehlt | Weder noch. Das Buch ist im Katalog, weil es über einen Wunsch oder eine Serie hineinkam |

- Oben der **Bestand** ([bibliothek.md](bibliothek.md)): Buchordner, davon mit einem Buch
  verknüpft und von AudioARR angelegt, verschwundene Ordner, wann zuletzt eingelesen wurde und
  wie Audiobookshelf dabei stand. „Jetzt einlesen“ startet einen Lauf (`POST
  /api/v1/inventory/scan`); solange er läuft, fragt die Seite alle 3 Sekunden nach und lädt
  danach die Listen neu. Auffälligkeiten des Laufs (Audiodatei lose im Bibliotheksordner,
  Ordner zu tief, unlesbare `metadata.json`) sind aufklappbar, ein Link führt zu den Ordnern
  ohne Buch.
- Ansicht **Autoren** mit Zählern und Balken (vorhanden, gewünscht, fehlt) oder **Bücher**,
  filterbar nach Zustand. Die Suche über Titel und Autor läuft beim Tippen mit; Groß- und
  Kleinschreibung, Akzente und Umlaute spielen keine Rolle. Ansicht, Filter, Sortierung und
  Suche stehen in der Adresse.
- **Sortierung**: Bücher nach Titel, „Zuletzt dazugekommen“, nach Autor oder nach
  Erscheinungsdatum (angekündigte zuerst, dann die neuesten); Autoren nach Name, „Zuletzt
  dazugekommen“ oder „Meiste Bücher“ (gezählt wird, was vorhanden ist). Sind Bücher nach einem
  Datum sortiert, steht es in der Zeile. „Dazugekommen“ ist der Tag, an dem AudioARR den Ordner
  zum ersten Mal gesehen hat; Bücher, die beim ersten Einlesen schon da waren, haben also alle
  denselben Tag. Was nicht in der Bibliothek liegt, steht am Ende.
- Ansicht **Lücken** (`GET /api/v1/gaps`): Serien, von denen mindestens ein Band vorhanden ist
  und andere fehlen, die mit dem wenigsten Fehlenden zuerst. Je Serie eine Karte mit einem
  Platz je Band (vorhanden, gewünscht, Lücke, weiterer Band), den fehlenden Bänden zum
  einzelnen Wünschen und „Fehlende wünschen“ oder „Nur die Lücken“ als Serienwunsch. Filter
  nach Sprache. Dieselbe Karte zeigt die Request-App unter „Lücken“
  ([bibliothek.md](bibliothek.md#die-seite-lücken)).
- Autorenseite (`/library/authors/{id}`): Serien mit Zählern und **Lücken** (fehlende Bände
  ohne Sammelausgaben, also das, was ein Serienwunsch wünschen würde), „Lücken wünschen“, dazu
  die Einzeltitel.
- Serienseite (`/library/series/{id}`): Bände in Lesereihenfolge, fehlende einzeln wünschen
  oder alle fehlenden über einen Serienwunsch.
- **Besser suchen** steht bei Büchern in der Bibliothek, die ihr Qualitätsprofil nicht erfüllen
  (`upgradable`, etwa MP3, wenn M4B an erster Stelle steht). Es legt einen Upgrade-Wunsch an,
  danach zeigt die Zeile „Upgrade: <Status>“ mit Link zum Wunsch
  ([wuensche.md](wuensche.md#duplikate-und-upgrades)).
- **Ordner ohne Buch** (`/library/unmatched`): Ordner der Bibliothek, die keinem Buch
  zugeordnet sind, mit dem, was im Ordner und in `metadata.json` steht. Zuordnen per ASIN aus
  `metadata.json`, per Suche bei Audible oder per eingetippter ASIN
  (`POST /api/v1/inventory/items/{id}/link`). Danach zählt das Buch als vorhanden, offene
  Wünsche dafür sind erfüllt.
- **Bestand zu M4B** (`/library/m4b`, Link „Mehrteilige Bücher zu M4B umwandeln“): Bücher mit
  mehreren Audiodateien, Auswahl bis 20, Werkzeug, Probelauf und Umwandeln, darunter die von
  Hand gestarteten Umwandlungen ([m4b.md](m4b.md#bestand-umbauen-ap-078)).
- **Qualität nachrüsten** (`/library/quality`, Link „Qualität nachrüsten“): alle Bücher unter
  der Grenze ihres Qualitätsprofils. Oben steht, ob die Automatik läuft, wie viele Bücher sie
  pro Tag nachschlägt und wie viele es in den letzten 24 Stunden waren, mit Link zu den
  Einstellungen. Reiter pro Stand mit Zahl (wartet auf Prüfung, wird ersetzt, nichts
  Besseres, nur von Hand, ausgenommen), Suche und Filter nach Grund. Pro Buch: was vorhanden
  ist und warum es nicht reicht, ab wann es gut genug wäre, Ordner, letzter Blick. **Besser
  suchen** legt den Upgrade-Wunsch von Hand an, **Ausnehmen** lässt die Automatik das Buch
  in Ruhe lassen, **Jetzt prüfen** schlägt sofort nach, so weit das Tageslimit reicht
  ([wuensche.md](wuensche.md#qualität-nachrüsten)).
- **Kapitelmarken** (`/library/chapters`, Link „Kapitelmarken prüfen und reparieren“): Bücher
  mit fehlenden oder kaputten Kapiteln, Ansichten mit Zahlen wie bei den Wünschen, pro Buch der
  Befund und was Audible anbietet, „Reparieren“, „Vergleichen“ (Kapitel von jetzt neben denen
  von Audible, andere ASIN), „Rückgängig“ und „So lassen“ ([kapitel.md](kapitel.md)).
- **Bibliothek prüfen** (`/library/review`, Link „Bibliothek prüfen und umsortieren“): Kacheln
  pro Zustand, Filter nach Zustand, Grund, neu und sicher, pro Buch Ist- und Sollpfad mit den
  geänderten Ordnernamen hervorgehoben, Gründe, woraus das Buch erkannt wurde, „So lassen“.
  Bücher mit Sollpfad lassen sich auswählen („Alle sicheren auswählen“), **Probelauf** zeigt,
  was passieren würde und was abgelehnt wird, **Jetzt verschieben** startet den Lauf
  ([bibliothek.md](bibliothek.md#bibliothek-prüfen-up-24)). Passt das zugeordnete Katalogbuch
  nicht zum Ordner (Grund „Das verknüpfte Katalogbuch passt nicht zum Ordner“), öffnet **Neu verknüpfen** unter dem Buch die
  Suche wie bei nicht erkannten Ordnern, ohne Papierkorb. Mit eingerichteter KI prüft
  **Mit KI prüfen** einen Ordner und **Nächste 10 mit KI prüfen** die noch ungeprüften; das
  Ergebnis steht unter dem Ordner, mit Treffern von Audible, **So zuordnen** und
  **Bandnummer übernehmen** ([ki.md](ki.md#bestand-prüfen-up-26)).
- **Swipen** (`/library/swipe`, Kasten oben auf „Bibliothek prüfen“): dieselben Vorschläge als
  Karten, eine pro Buch, mit Cover, Link zu Audible, Ist- und Sollpfad, Gründen, Probelauf und
  dem Urteil der KI. Nach rechts wischen (oder `→`) genehmigt den Umzug, nach links (`←`) lässt
  das Buch so; „Später“ (`S`) und „Zurück“ (`⌫`) dazu. Verschoben wird erst mit **Jetzt
  verschieben**, als ein Lauf. Mit eingerichteter KI erscheinen Karten erst nach deren Prüfung,
  die im Hintergrund vorausläuft. Sieht die KI ein anderes Buch als die Zuordnung, heißt die
  Karte nie „sicher“ und bietet **Neu verknüpfen** mit dem Buch der KI an; danach kommt sie mit
  dem richtigen Ziel wieder
  ([bibliothek.md](bibliothek.md#swipen-karte-für-karte-entscheiden)).
- **Doppelte Hörbücher** (`/library/duplicates`, Link „Doppelte Hörbücher finden“): Bücher, die
  mehrfach in der Bibliothek liegen, als Gruppen mit dem Grund („Dasselbe Buch“, „Andere
  Ausgabe“, „Andere Sprache“, „Gleicher Name“; alles außer dem ersten ist als Vermutung
  gekennzeichnet). Pro Ordner Pfad, Sprache, Format, Größe, Sprecher und wer ihn in
  Audiobookshelf gehört hat. Einen oder mehrere Ordner ankreuzen (etwa Deutsch und Englisch) und
  **Auswahl behalten, Rest in den Papierkorb**, nach einer Rückfrage; danach steht „Rückgängig“ in der Meldung, und der
  Papierkorb unten auf der Seite hat „Zurückholen“. **Alle behalten** nimmt die Gruppe aus der
  Liste, die Ansicht „Behalten“ zeigt sie wieder
  ([bibliothek.md](bibliothek.md#doppelte-hörbücher)).
- **Umsortieren** (`/library/moves`, Link „Läufe ansehen“): Läufe mit Zahlen, pro Lauf die
  Verschiebungen mit Zustand, Fehler, angelegten und entfernten Ordnern und was Audiobookshelf
  danach zeigt; „Rückgängig machen“ mit Rückfrage. Aktualisiert sich, solange ein Lauf offen ist
  ([bibliothek.md](bibliothek.md#umsortieren-up-25)).

API (nur lesend, `backend/src/audioarr/api/v1/library.py`):

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/authors?q=` | Autoren in Namensreihenfolge mit `books`, `owned`, `wished`, `missing`, Zahl der Serien und `added_at` (neuestes Buch) |
| `GET /api/v1/library/authors/{id}` | Autor mit `series_list` (Zähler, `gaps`, offener Serienwunsch) und `standalone` |
| `GET /api/v1/library/books?state=&q=&language=&sort=&limit=&offset=` | Bücher mit `state`, `wish`, `library_item_id`, `added_at`, `release_date`. `sort`: `title` (Vorgabe), `added`, `author`, `released` |

Bände einer Serie liefert `GET /api/v1/series/{id}` ([wuensche.md](wuensche.md)).

## Kalender (`/calendar`, nur Admins)

- **Gesucht** (`GET /api/v1/library/wanted`): Buchwünsche, an denen die Suche gerade nichts
  findet oder die noch warten (Status Wartet, Sucht, Nicht gefunden). Pro Wunsch wann zuletzt
  gesucht wurde und wann die regelmäßige Suche ihn wieder versucht (zuletzt gesucht plus
  `search.interval_hours`). Wünsche für angekündigte Bücher stehen am Ende mit „Wartet auf den
  Erscheinungstag“: Die regelmäßige Suche fasst sie vorher nicht an
  ([downloads.md](downloads.md#ablauf)).
- **Demnächst**: Bücher im Katalog mit Erscheinungstag in den nächsten 12 Monaten, nach Monat
  gruppiert, mit Zustand (vorhanden, gewünscht, fehlt). Sie kommen über Serien, Wünsche und die
  Überwachung von Autoren in den Katalog ([wuensche.md](wuensche.md#überwachung-von-serien-und-autoren)).
  „Überwacht“ steht bei fehlenden Büchern, die eine überwachte Serie oder ein überwachter Autor
  am Erscheinungstag von selbst wünscht.
- **Kürzlich erschienen**: dasselbe für die letzten 30 Tage, neueste zuerst.
- „Nur was noch fehlt“ blendet Vorhandenes und Gewünschtes aus.
- Die Request-App hat ihren eigenen Kalender unter `/app/calendar`, der auch zeigt, was Audible
  ankündigt und noch nicht im Katalog steht ([entdecken.md](entdecken.md#kalender)).

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/calendar?days_back=30&days_ahead=365` | Bücher mit Erscheinungstag im Zeitraum, mit `state`, `wish`, `monitored` |
| `GET /api/v1/library/wanted` | Wartende Buchwünsche mit `last_searched_at`, `next_search_at`, `waiting_for_release` |

## Wünsche (`/wishes`)

Eine Liste aller Wünsche mit Reitern, Suche und Sammelaktionen. Wer nur eigene Wünsche sieht,
bekommt dieselbe Seite mit den eigenen.

- **Kopf**: unter dem Titel steht, wie viele Wünsche es gibt und wie viele auf Freigabe warten.
  Rechts „Wunsch anlegen“ und, für Admins mit eingerichteter KI, „Aus Text anlegen“
  ([ki.md](ki.md#wünsche-in-eigenen-worten-ap-104)).
- **Reiter** mit der Zahl der Wünsche: Alle, Wartet auf Freigabe, Läuft (wartet, sucht, nicht
  gefunden, lädt, importiert, wandelt um), Eingriff nötig (auch fehlgeschlagene), In der
  Bibliothek, Abgelehnt, Abgebrochen. Der Reiter steht in der Adresse (`?view=awaiting`,
  `running`, `attention`, `fulfilled`, `rejected`, `cancelled`), andere Seiten verlinken so auf
  eine Ansicht. „Alle“ zeigt zuerst, was auf Freigabe wartet, dann was einen Eingriff braucht,
  dann was läuft, dann den Rest, darin jeweils das Neueste oben (`sort=urgency`). In den
  anderen Reitern steht das Neueste oben.
- **Eingrenzen**: Admins und Freigeber wählen eine Person; „In Wünschen suchen“ findet Titel,
  Autor, Serie und Person (`q`, sucht beim Tippen). Die Zahlen an den Reitern gelten für die
  Eingrenzung (`GET /api/v1/wishes/counts`, nur für Admins und wer alle Wünsche sieht).
- **Liste**: ab 848 px Breite eine Tabelle mit Hörbuch (Cover, Titel, Sprache, Autor, Serie,
  die Meldung zum Stand), Von, Status, Fortschritt (Balken, Prozent, Restzeit, bei einer Serie
  die Bände, sonst der Hinweis aus dem [Stand einer Anfrage](#stand-einer-anfrage-ap-190)),
  Angelegt (ab 1056 px) und Aktionen. Schmaler stehen dieselben Angaben untereinander. Der Kreis
  vor dem Namen hat eine von vier Farben, immer dieselbe für dieselbe Person. Hat ein Wunsch
  eine [Rückfrage](portal.md#rückfragen-statt-ablehnen), steht unter dem Titel eine Zeile mit
  dem Grund und „Noch keine Antwort“ (gelbes Fragezeichen) oder der Antwort (grünes), bei
  eigenen Worten diese; bei „Geht gerade nicht“ ohne Antwort nur der Grund (graues), denn
  darauf wartet kein Admin. Eine Serie ohne eigene Frage nennt, wie viele Bände eine haben
  (`lib/wishes/QuestionLine.svelte`).
- **Aktionen**: In der Zeile steht nur, was der Wunsch von einem Menschen braucht: „Freigeben“
  und das Fragezeichen zum Nachfragen statt Ablehnen (Grund wählen, „Geht gerade nicht“ lehnt
  ab, [portal.md](portal.md#rückfragen-statt-ablehnen)), „Entscheiden“
  bei „Eingriff nötig“ oder einer angebotenen Ausweichsprache (führt zur Entscheidung auf der
  Seite des Wunschs oder zum Wunsch), „Erneut versuchen“ bei einem fehlgeschlagenen. Alles andere steht hinter
  „⋯“: „Wunsch öffnen“, „Jetzt suchen“, „Abbrechen“ (fragt einmal nach) und „In Audiobookshelf
  öffnen“.
- **Mehrere auf einmal** (Admins und Freigeber, AP-181): Wartende Wünsche haben ein Kästchen,
  das Kästchen im Kopf wählt alle wartenden der Liste. Über der Liste erscheint dann eine
  Leiste mit der Zahl, „Auswahl aufheben“, „Geht gerade nicht“ (mit einem gemeinsamen,
  optionalen Grund) und „Freigeben“.
  Seit den Sammelaktionen für Eingriffe haben auch Wünsche, auf die „Erneut versuchen“ oder
  „Abbrechen“ passt, ein Kästchen; das Kästchen im Kopf wählt alle Wünsche der Liste. Die Leiste
  zeigt nur die Knöpfe, die auf mindestens einen gewählten Wunsch passen, jeden mit der Zahl der
  Wünsche, die er trifft: „Freigeben (n)“ und „Geht gerade nicht“ für wartende, „Erneut
  versuchen (n)“ für fehlgeschlagene, abgebrochene und Wünsche mit angehaltenem Import,
  „Abbrechen (n)“ für offene. „Abbrechen“ fragt einmal nach (Titel der Wünsche, Hinweis, dass
  laufende Downloads im Download-Client bleiben und „Erneut versuchen“ den Wunsch wieder öffnet).
  Jeder Wunsch zählt für sich: Was nicht geht, bleibt angekreuzt und steht mit Titel und Grund
  unter der Leiste, was geklappt hat, als „Erledigt: n“.
- **Grund** (nur im Reiter „Eingriff nötig“, für Admins und wer alle Wünsche sieht): unter den
  Reitern stehen „Alle“, „Import angehalten“, „Download-Problem“ und „Fehlgeschlagen“, jeder mit
  seiner Zahl. Der Grund steht in der Adresse (`?view=attention&cause=import`, `download`,
  `failed`). Ein Wunsch zählt dort, wo ihn `core/attention.py` einordnet: der Import ist
  angehalten oder fehlgeschlagen, der Download braucht einen Menschen (kein Import oder ein
  neuerer Download danach), oder der Wunsch ist fehlgeschlagen; eine Serie mit den Gründen ihrer
  Bände. Ein Import, den jemand schon neu gestartet hat, hat keinen Grund mehr.
- Die Liste lädt 50 Wünsche und mit „Weitere laden“ je 50 mehr. Solange AudioARR an einem
  Wunsch arbeitet, lädt sie alle 10 Sekunden neu, dazu bei jedem Live-Ereignis zu Wünschen,
  Treffern, Downloads und Importen.

### Wunsch anlegen

„Wunsch anlegen“ klappt die Suche bei Audible über der Liste auf; `/wishes?add` öffnet die Seite
gleich so, eine Suche in der Adresse (`?q=`) auch.

- Suche mit Sprachwahl. Vorausgewählt ist die Standardsprache aus den Einstellungen
  (`general.default_language`). Suchbegriff und Sprache stehen in der Adresse, die Zurück-Taste
  führt also zu denselben Treffern.
- Jeder Treffer zeigt, ob das Buch in der Bibliothek oder schon gewünscht ist. „Wünschen“ legt
  einen Buchwunsch an, „Nur diese Fassung“ setzt `pin_edition` (etwa für ein Hörspiel).
- Ein Klick auf die Serie eines Treffers öffnet die Serienansicht (`/wishes/series/{asin}`):
  alle Bände in Lesereihenfolge, wie viele fehlen, „Serie wünschen“ oder einzelne Bände.
- Der Umschalter **Bücher / Serien** vor dem Suchfeld sucht gezielt nach Serien
  (`GET /api/v1/catalog/series-search`, in der Adresse `type=series`). Audible hat keine eigene
  Seriensuche: Die Serien kommen aus den Büchern, die Audible zum Suchbegriff findet, gruppiert
  nach Serien-ASIN. Serien mit den Suchwörtern im Namen stehen vorn, dann die mit den meisten
  Treffern. Jede Serie zeigt Autor, Sprache, Zahl der Bände bei Audible und einen offenen
  Serienwunsch; „Bände ansehen“ öffnet die Serienansicht.
- **Wünschen für** (Admins und Freigeber): neue Wünsche im Namen einer Person
  ([portal.md](portal.md#schnell-freigeben-ap-181)).

## Request-App (Nutzer)

Nutzer ohne Admin-Rechte ([portal.md](portal.md)) haben eine eigene Oberfläche unter `/app`
(AP-183), im selben Build wie der Admin-Bereich (`frontend/src/routes/app/`). Jede Seite
außerhalb von `/app` leitet sie dorthin um (`appAllows` und `appPathFor` in
`lib/api/auth.ts`, alte Links auf `/wishes/{id}` und `/reports/{id}` landen auf der Anfrage oder
Meldung in der App, andere unter `/wishes` bei „Meine Hörbücher“), die API sperrt sie
ohnehin. Wohin jemand gehört, steht in `area` von `/api/v1/auth/status` (`usesAdminArea`).

- **Rahmen** (`app/+layout.svelte`): drei Tabs, „Entdecken“ (`/app`, ein Kompass), „Meine
  Hörbücher“ (`/app/mine`, Bücher im Regal) und „Profil“ (`/app/profile`, eine Person). Unter
  900 px stehen sie unten als Leiste in drei gleichen Spalten, auf dem Grund der Seite (zu 94 %
  deckend, nicht weichgezeichnet); der Tab, auf dem man ist, steht in Papierfarbe und trägt oben
  einen Strich von 2 px über die mittleren 40 %. Ab 900 px (Breakpoint `desktop`) stehen dieselben
  drei in einer Seitenleiste von 256 px, der aktive auf `surface-raised`, unten in ihr „So
  funktioniert AudioARR“ (zeigt die vier Schritte der Einführung, wie im Profil). Oben bleiben das Zeichen (am
  Handy) und rechts das eigene Kürzel, das zum Profil führt; am Handy bleibt diese Zeile oben
  stehen, ab 900 px scrollt sie mit der Seite weg, ohne Linie darunter (wie `.top` im Prototyp).
  Eine Suche hat die obere Leiste nicht mehr: Gesucht wird auf „Entdecken“ ([entdecken.md](entdecken.md#suche-auf-entdecken)). Merkliste,
  Kalender, Lücken, Listen, Meldungen und der Admin-Bereich stehen im Profil unter „Mehr“, die
  Nachrichten im Profil unter ihrer eigenen Überschrift.
  - Der Tab trägt `aria-current="page"` auf seiner eigenen Seite und `true` auf einer Seite darin
    (eine Liste im Profil, eine Anfrage, die Suchseite). Die Seite eines Hörbuchs gehört zu keinem
    Tab: Markiert bleibt der, von dem es kam, ohne `aria-current` (`tabOf` in `lib/app/tabs.ts`).
  - Ein Tippen auf den Tab, auf dessen Seite man steht, scrollt nach oben (mit weniger Bewegung
    sofort); auf „Entdecken“ schließt es auch eine Suche. Sonst ist ein Tab ein gewöhnlicher Link:
    Die Zurück-Taste führt von „Meine Hörbücher“ oder „Profil“ durch den gewöhnlichen Verlauf
    dorthin zurück, wo man vorher war, meist nach „Entdecken“. `/app/requests` (die alte Liste „Meine Anfragen“) leitet ohne eigenen Eintrag im
    Verlauf auf `/app/mine` um; so gehen ältere Links aus Nachrichten weiter.
  - Was am Handy den Fokus bekommt oder hineingescrollt wird (die Tab-Taste, `focus()`,
    `scrollIntoView`), bleibt über der Leiste stehen statt dahinter: Solange sie da ist
    (`data-tab-bar`), hat die Seite unter 900 px ein `scroll-padding-bottom` aus der Höhe der
    Leiste mit ihrer Linie, dem sicheren Bereich unten und 12 px Luft für den Fokusring
    (`routes/layout.css`). Ab 900 px bleibt es ohne.
  - **Das Abzeichen** an „Meine Hörbücher“ zählt die offenen Fragen an die Person und die
    Hörbücher, die seit dem letzten Blick auf „Meine Hörbücher“ angekommen sind (`questions` plus
    `fresh` von `GET /wishes/mine`, `badgeCount` in `lib/app/badge.ts`). Die Zahl steht in Tinte
    auf Papier, mindestens 18 × 18 px, am Handy über dem Symbol, in der Seitenleiste am Ende der
    Zeile; Bildschirmleser hören „3 neu“. Bei 0 fehlt es. Es folgt den Live-Ereignissen (`wish.`,
    `import.`), jeder Antwort auf eine Frage und jeder Anfrage, und es geht zurück, sobald jemand
    „Meine Hörbücher“ ansieht (`lib/app/badge.svelte.ts`); eine Karte „Bereit zum Hören“ im
    Rückblick ([Seit deinem letzten Besuch](#seit-deinem-letzten-besuch)) setzt es nicht zurück.
    Es pulsiert nicht.
  - Bei 900 px wechselt auch ein Hörbuch vom Blatt zur Seite ([Ein Hörbuch](#ein-hörbuch)); der
    Rahmen trägt das Blatt und den [Toast](#toast-und-rückgängig). Den Link „Admin-Bereich“ im
    Profil sieht nur, wer den Admin-Bereich benutzt (`usesAdminArea`); auf der eigenen Adresse der
    Request-App führt er zur „Adresse von AudioARR“ aus den Keycloak-Einstellungen (ohne sie fehlt
    er). Das Zeichen von AudioARR (vier Balken eines Pegels und der Name in Hanken Grotesk fett,
    in beiden Bereichen) ist
    `lib/components/BrandMark.svelte`; Favicon und App-Symbole zeigen dasselbe Zeichen.
- **Anmelden** (`/app/login`): nur „Mit Keycloak anmelden“, darunter der Weg zur Anmeldung für
  Admins. Fehler von Keycloak kommen hierher zurück, wenn die Anmeldung in der Request-App
  begann.
- **Entdecken** (`/app`): die Startseite, oben „Was möchtest du hören?“ mit dem Suchfeld, darunter
  die Kreise „Seit deinem letzten Besuch“, wenn seither etwas mit den eigenen Anfragen geschah
  ([unten](#seit-deinem-letzten-besuch)), und die Reihen von Covern ([entdecken.md](entdecken.md));
  während einer Suche stehen die Treffer an ihrer Stelle ([Suche auf „Entdecken“](entdecken.md#suche-auf-entdecken)).
  Jedes Cover öffnet sein Hörbuch; angefragt wird nur dort ([Ein Hörbuch](#ein-hörbuch)).
- **Meine Hörbücher** (`/app/mine`): Überschrift „Meine Hörbücher“ (Fokusziel der
  Seite), darunter „Alles, was du angefragt hast, und wie weit es ist.“ Jede eigene Anfrage (Bücher
  und ganze Serien, nicht deren Bände, ohne Upgrades) steht in genau einer Gruppe
  (`mineGroups` in `lib/mine/groups.ts`), in dieser Reihenfolge:
  - **„Fragen an dich“**: eine Karte je offener Frage zu einer eigenen Anfrage
    (`GET /questions?state=open&mine=true`, dazu offene Fragen, die bisher nur eine Anfrage oder
    einer ihrer Bände trägt; `lib/mine/QuestionCard.svelte`): Cover, der Grund als gelbe Pille,
    der Titel in Newsreader, die Frage und zwei gleich große Knöpfe, die Antwort „Ja“ hell, die
    andere umrandet. Ab 900 px in Spalten von mindestens 320 px. Was die Antwort tut, steht unter
    [Eine Frage beantworten](#eine-frage-beantworten). Eine Anfrage mit Frage steht nur hier, nicht
    noch einmal unter „Unterwegs“ oder „Früher“.
  - **„Bereit zum Hören“**: eigene Anfragen, die in den letzten 30 Tagen angekommen sind, neueste
    zuerst, als Karten in der Farbe ihres Covers (`lib/mine/ReadyCard.svelte`): Cover (92 px, ab
    900 px 140 px) und Titel öffnen das Hörbuch, daneben der helle Knopf „Jetzt hören“ nach
    Audiobookshelf. „Freischalten“ hat die Karte nicht: Eigene angefragte Bücher sperrt der Server
    nie (`locked_books` in `core/library/unlocks.py`), das eigene Konto in Audiobookshelf zeigt sie
    alle.
    Unter dem Titel steht leise, seit wann das Buch da ist (`arrivalLine` in `lib/mine/arrival.ts`,
    nach den Kalendertagen der Zeitzone des Geräts): „Seit heute da“, „Seit gestern da“, in den
    letzten sechs Tagen „Seit Montag da“, davor „Seit 3. November da“ (aus einem anderen Jahr mit
    der Jahreszahl); auf Englisch „Here since today“, „Here since yesterday“, „Here since Monday“,
    „Here since 3 November“. Die Zeile kommt nur aus `fulfilled_at`; ohne ihn fehlt sie. Für die 30
    Tage und die Reihenfolge heißt angekommen weiter `fulfilled_at`, ohne ihn `updated_at`.
  - **„Unterwegs“**, rechts die Zahl: jede eigene offene Anfrage, die nicht bereit ist und keine
    Frage hat, neueste zuerst (`lib/mine/WayRow.svelte`). Die ganze Zeile führt zum Hörbuch (eine
    Serie und ein Buch ohne ASIN zur Seite der Anfrage): Cover (56 px), Titel, ein Balken aus vier
    Teilen (erledigt in Papierfarbe, der jetzige zu 45 %, der Rest in der Farbe der Linien) und
    „Schritt 3 von 4: Wird besorgt“, aus denselben vier Schritten wie auf dem Hörbuch (`wayLine` in
    `lib/book/journey.ts`); nichts gefunden heißt dort „Noch nicht gefunden, wir suchen jeden Tag
    weiter“. Knöpfe hat die Zeile keine: Zurückgezogen wird auf dem Hörbuch (bei einer Serie auf
    der Seite der Anfrage).
  - **„Gemerkt“**: die gemerkten Bücher als Reihe der gewöhnlichen Cover, am Handy zum Wischen, ab
    900 px umbrechend (`lib/mine/SavedRow.svelte`, `savedHits` in `lib/mine/saved.ts`); ein Buch
    der Bibliothek heißt dort „In der Bibliothek“ wie auf der Merkliste. Leer: „Noch nichts
    gemerkt. Öffne ein Buch und wähle „Für später merken“.“ Gefolgte Serien und Autoren bleiben
    auf der Merkliste (`/app/watchlist`). Ohne das Recht `request` fehlt der Abschnitt.
  - **„Früher“**, leise am Ende: ältere bereite Anfragen und beendete (zurückgezogen, durch eine
    Antwort beendet, alte Ablehnungen), neueste zuerst, als kurze Zeilen mit ihrem Wort
    (`lib/mine/Earlier.svelte`). Zu, bis „Ältere Anfragen zeigen“ sie öffnet; dann geht der Fokus
    auf den ersten Titel.
  - Ist gar nichts da (keine Anfrage, keine Frage, nichts gemerkt), steht dort nur „Noch nichts
    angefragt. Auf „Entdecken“ findest du Hörbücher, die du anfragen kannst.“ und der Link „Zu
    „Entdecken““.
  - Ab 1200 px (Breakpoint `wide`) gehen die Fragen über die ganze Breite, darunter zwei Spalten
    mit 48 px Abstand: links „Bereit zum Hören“, rechts „Unterwegs“ und „Gemerkt“; „Früher“ folgt
    über die ganze Breite. Ist nichts bereit, bleibt es eine Spalte, ebenso unter 1200 px.
  - Die Seite lädt neu nach jeder Antwort und jedem „Antwort ändern“ (auch auf einem Hörbuch, das
    über ihr liegt), bei den Live-Ereignissen `wish.`, `release.`, `download.` und `import.` und
    wenn sich das Gemerkte ändert; Dankeskarten bleiben dabei an ihrem Platz.
  - Wer „Meine Hörbücher“ ansieht, hat gesehen, was bis dahin angekommen ist: einmal pro Besuch
    `POST /wishes/mine/seen`, danach geht das Abzeichen zurück. Ein Besuch endet mit einem anderen
    Tab; Zurück von einem Hörbuch (Blatt oder Seite) ist derselbe Besuch.
  - Auch Admins und Freigebende sehen hier nur, was sie selbst angefragt haben; die Anfragen
    aller stehen im Admin-Bereich unter „Wünsche“.
- **Eine Anfrage** (`/app/requests/{id}`, AP-190): Hat die Anfrage ein Buch mit ASIN
  (`book.asin`, auch ein Band einer Serie), ersetzt sich die Seite durch dessen Hörbuch
  (`/app/books/{asin}`, ohne eigenen Eintrag im Verlauf), das die Anfrage mit den vier Schritten
  zeigt und ihr live folgt; bis dahin steht dort „Wird geladen …“. Die Seite selbst bleibt für eine
  ganze Serie und ein Buch ohne ASIN: oben der Link zurück zu „Meine Hörbücher“, dann Cover, Autor,
  Serie und Sprache, der Stand in Worten mit den vier Schritten, Prozent und Restzeit, „Jetzt
  hören“ mit seinem Satz (auch für eine Serie, von der schon Bände bereit sind). Wartet eine Frage,
  sagt das Wort „Frage an dich“; beantwortet wird sie in „Meine Hörbücher“. Einen Grund des Admins
  zeigt die Seite nicht mehr: Wer ablehnt, stellt die Frage „Geht gerade nicht“.
  Darunter stehen in jedem Stand alle anderen Knöpfe in einer Reihe, 44 px hoch wie überall in
  der Request-App: „Nachricht, wenn es bereit ist“ (im Admin-Bereich „Benachrichtige mich“) und
  „Zurückziehen“ (sofort, mit „Rückgängig“ im Toast, danach der Fokus auf der Überschrift),
  solange sie läuft; „Okay“ (zurück zu „Meine Hörbücher“), wenn sie gerade nicht geht; **„Problem melden“**
  ([meldungen.md](meldungen.md)), wenn das Buch da ist. Ganz unten steht, wann sie angefragt
  wurde und wann das Buch ankam. Sind die Nachrichten zu ihr aus, sagt der Satz unter dem Stand
  „Du bekommst dazu keine Nachricht.“ statt „Wir melden uns, sobald du es hören kannst.“
  (`requestHint` in `lib/portal/state.ts`).
  Eine Serie listet ihre Bände; der Titel eines Bands öffnet dessen Hörbuch, ein Band ohne ASIN
  hat eine eigene Seite, die zurück auf die ganze Serie verlinkt. Live aktualisiert, solange
  etwas läuft zusätzlich alle 10 Sekunden. Fremde Anfragen antworten 404. Nachrichten an Nutzer
  führen auf das Hörbuch, ohne ASIN hierher ([benachrichtigungen.md](benachrichtigungen.md)).
- **Meine Meldungen** (`/app/reports`, `/app/reports/{id}`): eigene Problem-Meldungen mit der
  Unterhaltung ([meldungen.md](meldungen.md)).
- **Meine Listen** (`/app/profile/lists`, `/app/profile/lists/{id}`, Recht `request_advanced`):
  eigene Leselisten aus Goodreads und Hardcover oder den Audible-Merkzettel verbinden und ihre Einträge ansehen
  ([listen.md](listen.md)). Dieselben Bausteine wie die Admin-Seite (`lib/lists/`). Was aus
  einem Eintrag wurde, steht hier als Wort mit Punkt in den Farben der Request-App
  (`itemStateDot` in `lib/lists/labels.ts`): blau, was angefragt ist oder wartet, grün nur, was
  schon da ist, gelb nur „Unklar“, grau der Rest. „Liste trennen“ ist hier nicht rot, ebenso
  „du darfst gerade nicht anfragen“ auf der Merkliste.
- **Profil** (`/app/profile`), schlank wie im Prototyp: der eigene Name als
  Überschrift und darunter ein Satz, wie viele Hörbücher noch gehen („Du kannst diese Woche noch 6
  Hörbücher anfragen.“, „… noch ein Hörbuch …“, bei 0 mit dem Tag, ab dem es wieder geht), aus
  `quota` von `GET /users/me`, nie unter 0 (`lib/portal/quota.ts`); ohne Grenzen fehlt der Satz.
  „Deine Hörbuch-Sprachen“: „Deutsch, sonst Englisch“, „Nur Deutsch“, „Englisch, sonst Deutsch“
  und „Nur Englisch“, solange das gilt, sofort gespeichert über `PATCH /users/me`
  (`lib/app/languages.ts`), am Handy untereinander; ohne das Recht `request` nur die bevorzugte
  Sprache. „Aussehen“: Dunkel, Hell, Wie mein Gerät, dazu leise die Sprache der App und darunter das
  „Farbthema“ ([Farbthemen](#farbthemen)). Die ersten beiden Auswahlen
  sind Optionsfelder, als Segmente gezeichnet (`lib/portal/Choice.svelte`, eine `radiogroup`, die
  ihre Überschrift benennt): Tab erreicht die gewählte Möglichkeit, die Pfeiltasten wechseln und
  wählen, am Ende wieder von vorn. „Nachrichten“: „Wir melden uns, wenn ein Hörbuch bereit ist oder
  wir eine Frage an dich haben.“, „Nachrichten auf diesem Gerät“ als Schalter (Push) und einmal der
  Link „Nachrichten einstellen“ zu allen Einstellungen für Nachrichten
  (`/app/profile/notifications`). Geht Push auf diesem Gerät nicht, sagt ein Satz, was bleibt („Du
  siehst alles hier in AudioARR.“) oder was zu tun ist, nie etwas von HTTPS, Service Worker oder
  Fehlern des Browsers (`portalPushSupportText` und `portalPushProblem` in `lib/push/words.ts`).
  „Hilfe“: „So funktioniert AudioARR“ zeigt die vier Schritte der
  [Einführung](einfuehrung.md#request-app). Unter „Mehr“ leise der Rest, je
  nach Rechten: Merkliste, Meine Meldungen, Meine Listen, Kalender, Lücken, Admin-Bereich (nur für
  alle, die ihn benutzen) und Abmelden (auf Wunsch auch bei Keycloak). Rolle, Rechte,
  Anmeldeweg, die Tabelle der Grenzen und das Konto in Audiobookshelf zeigt das Profil nicht mehr.
- **Lücken** (`/app/gaps`): die Serien der Bibliothek, denen Bände fehlen, mit „Fehlende
  anfragen“ für die ganze Serie und „Nur die Lücken“ (Recht `request_series`); lesen darf jeder
  Angemeldete ([bibliothek.md](bibliothek.md#die-seite-lücken)). Beide Knöpfe fragen an wie
  „Ganze Serie anfragen“ auf dem Hörbuch: sofort, und der Toast „Angefragt“ mit dem Namen der
  Serie bietet 6 Sekunden lang „Rückgängig“ ([Toast](#toast-und-rückgängig)); die Karte bleibt
  an ihrem Platz und zeigt den Stand. Einzelne Bände haben hier keinen Knopf: Ihr Titel öffnet
  das Hörbuch, angefragt wird dort, und darunter steht ihr Stand in Worten. Ein Band ohne ASIN
  lässt sich in der Request-App nur mit der Serie anfragen. Der Admin-Bereich behält „Wünschen“
  je Band, und seine Knöpfe für die Serie wünschen wie bisher sofort, ohne Toast.
- **Merkliste** (`/app/watchlist`, Recht `request`): die gemerkten Bücher und die gefolgten
  Serien (`lib/watchlist/Watchlist.svelte`). Ein angekündigtes Buch, das nur gemerkt ist, heißt
  dort „Noch nicht erschienen“; „Wird am Erscheinungstag angefragt“ steht nur, wo das stimmt
  (ältere Einträge, Bände gefolgter Serien). Leer sagt sie „Noch nichts gemerkt. Öffne ein Buch
  und wähle „Für später merken“.“
- **„Für später merken“** und **Serie folgen** (AP-182, `lib/watchlist/`): „Für später merken“
  steht auf jedem Hörbuch, das man noch anfragen kann oder das jemand anderes angefragt hat,
  nicht mehr auf den Covern, und merkt nur, ohne Anfrage am
  Erscheinungstag (`toggleSave`, `request_on_release: false`); gemerkt heißt der Knopf
  „Gemerkt“ (`aria-pressed`). „Serie folgen“ steht auf der Seite einer Serie und leise auf dem
  Hörbuch eines Bands. Was gemerkt ist, lädt der Rahmen einmal (`watching.svelte.ts`); ohne die
  Rechte fehlen die Knöpfe ([portal.md](portal.md#merkliste-und-serie-folgen-ap-182)).
- Im Admin-Bereich führt „Request-App“ unten in der Navigation dorthin, auf die eigene Adresse,
  wenn es eine gibt.

Vorgegeben sind: drei Tabs (Entdecken, Meine Hörbücher, Profil), die Seitenleiste ab
900 px, das Abzeichen aus offenen Fragen und neu Angekommenem, „zuletzt gesehen“ je Konto, Fragen
statt Ablehnen. Dazu gewählt:

- „Bereit zum Hören“ hält, was in den letzten 30 Tagen angekommen ist; Älteres und Beendetes steht
  unter „Früher“ hinter „Ältere Anfragen zeigen“, damit mit „Meine Anfragen“ nichts verschwindet.
- Die Karte sagt „Seit heute da“ statt „Seit heute Morgen da“ wie im Prototyp: Sie zählt
  Kalendertage, keine Tageszeiten, und nur aus `fulfilled_at`. Fehlt der (ältere Anfragen, die
  angekommen sind, bevor AudioARR ihn setzte), fehlt die Zeile, statt aus `updated_at` einen
  falschen Tag zu nennen. Für die 30 Tage und die Reihenfolge gilt `fulfilled_at`, ohne ihn
  `updated_at`.
- „Gemerkt“ zeigt nur gemerkte Bücher; gefolgte Serien und Autoren bleiben auf der Merkliste, die
  das Profil verlinkt.
- Merkliste, Kalender, Lücken, Listen, Meldungen und der Admin-Bereich stehen im Profil unter
  „Mehr“, nicht in der Navigation. Die Nachrichten stehen dort nur einmal, unter ihrer eigenen
  Überschrift mit dem Schalter für Push, nicht noch einmal unter „Mehr“.
- Den Link zum Admin-Bereich gibt es nur noch im Profil, nicht mehr in der Seitenleiste oder oben
  am Handy; der Rahmen des Prototyps hat keinen.
- „So funktioniert AudioARR“ behält in der Seitenleiste sein Symbol (Doktorhut), bis die Hilfe
  ihr eigenes bekommt.
- Das Abzeichen pulsiert nicht, und seine Zahl hat keinen Tooltip: Bildschirmleser hören „3 neu“.
- `/app/requests` leitet im Browser auf `/app/mine` um (`goto` mit `replace`), ohne eigenen
  Eintrag im Verlauf.
- Die Seite eines Hörbuchs gehört zu keinem Tab; markiert bleibt der, von dem es kam.
- Ein Besuch von „Meine Hörbücher“ endet mit einem anderen Tab, nicht mit dem Öffnen eines
  Hörbuchs: Zurück von einem Hörbuch behält die Dankeskarten und zählt nicht neu als gesehen.
- Zwei Spalten ab 1200 px nur, wenn etwas bereit ist, damit „Unterwegs“ nicht neben einer leeren
  Spalte steht.

Einstellungen dazu im Admin-Bereich: Tab **Wunsch-Portal** (Freigabe nötig, Vorgaben für die
Grenzen, Adresse der Request-App) und Tab **Rollen** (`/settings/roles`, AP-180): die Rollen
mit ihren Rechten als Häkchen, eigene Rollen anlegen und entfernen, die Zuordnung aus Keycloak
(Gruppe oder Keycloak-Rolle → Rolle, erste passende Zeile gilt, sortierbar) und die
Standardrolle. Solange sie nie gespeichert wurde, zeigt die Seite die Zuordnung aus den alten
Gruppenfeldern und einen Hinweis.

- **Nutzer** (`/users`, Navigation, für Admins und wer „Nutzer verwalten“ hat;
  `lib/settings/UserList.svelte`) listet jeden, der sich schon angemeldet hat: Rolle,
  Anzeigename, E-Mail, letzte Anmeldung, Verbrauch. Für Nutzer lassen sich eigene Grenzen,
  Sprache und unter „Rechte“ einzelne Rechte abweichend von der Rolle setzen („wie die Rolle“,
  „erlaubt“, „nicht erlaubt“); leere Felder zeigen die Vorgabe. Ist Audiobookshelf
  eingerichtet, hat jede Zeile die Auswahl „Audiobookshelf-Konto“ (automatisch, kein Konto oder
  ein Konto von Hand, `lib/settings/AbsLink.svelte`) und der Kopf den Knopf „Mit Audiobookshelf
  abgleichen“ ([portal.md](portal.md#audiobookshelf-konten-ap-173)).
- **Freigeber** und andere Rollen mit „Anfragen verwalten“ arbeiten im Admin-Bereich, sehen dort
  aber nur **Wünsche** (mit dem Reiter „Wartet auf Freigabe“, Freigeben, Ablehnen, Abbrechen,
  Erneut) und
  die Request-App; „Nutzer verwalten“ bringt die Seite Nutzer dazu. Alle anderen Seiten leiten
  sie auf ihre Startseite (`adminAreaAllows`, `homeFor` in `lib/api/auth.ts`). Suchen von
  Releases, Importe und Verlauf auf der Seite eines Wunschs bleiben Admins.

### Ein Hörbuch

Ein Hörbuch der Request-App ist eine Ansicht in zwei Hüllen (`lib/book/BookView.svelte`, im
Prototyp „Buch als Bühne“): unter 900 px ein Blatt, das von unten über die Ansicht fährt
(Bottom Sheet, `BookSheet.svelte`), ab 900 px die Seite `/app/books/{asin}` neben der
Seitenleiste. Jeder Link auf ein Hörbuch öffnet es so, wo immer sein Cover steht: Reihen und
Raster, der Vorschlag oben, Suche, Serien-, Autoren- und Sprecherseiten, Kalender, Lücken,
„Weiterhören“, die Reihe der KI, „Meine Hörbücher“ und die Titel im Hörbuch selbst (andere
Lesungen, ähnliche Titel). Angefragt und geantwortet wird nur hier und in „Meine Hörbücher“, mit
einem hellen Knopf.

**Aufbau.** Oben die Bühne in der Farbe des Covers (`tint.ts`): im Blatt ein Griff und ein X, das
beim Scrollen oben stehen bleibt, auf der Seite „Zurück“; das große Cover, Serie und Band als
Link, der Titel in Newsreader, „von …, gelesen von …“ mit Links zu Autor und Sprecher, kleine
Angaben (Länge, Sprache, „Ungekürzt“) und der helle Knopf mit dem, was zu ihm gehört. Darunter
auf dem Grund der Seite „Sprache und Fassung wählen“ zum Aufklappen (nur vor einer Anfrage), die
vier Schritte und leise der Rest: „Ganze Serie anfragen“ und „Serie folgen“ bei Büchern einer Serie,
„Nachricht, wenn es bereit ist“ an der eigenen offenen Anfrage, „Problem melden“ bei Büchern in der
Bibliothek, auf der Seite ab 900 px die Angaben als Liste (Autor, Sprecher, Länge, Sprache, Fassung,
Serie, Erscheinungstag, Verlag), „Worum es geht“, „Andere Lesungen“ und „Ähnliche Titel“. Das Blatt
endet mit „Schließen“. Am Ende bleibt so viel Platz, dass der Toast nie das Letzte verdeckt.

**Der helle Knopf** (`lib/book/actions.ts`, eine Tabelle mit Tests in `actions.spec.ts`):

| Lage | Wo der Knopf steht | Satz darunter | Außerdem |
| --- | --- | --- | --- |
| Eigene Anfrage, eine Frage wartet | die Antwort „Ja“ der Frage, etwa „Ja, gekürzt“; darunter als leiser Knopf die andere („Nein, lieber warten“) | – | darüber der Grund als gelbe Pille und die Frage; die Angaben zeigen, was die Frage anbietet ([Eine Frage beantworten](#eine-frage-beantworten)) |
| Gerade beantwortet, die Antwort lässt sich noch ändern | was die Anfrage jetzt ist („Angefragt“, „Anfragen“, „Jetzt hören“) | „**Danke!**“ und der Dank der Antwort | „Antwort ändern“ |
| Nicht angefragt | „Anfragen“ | „Du bekommst eine Nachricht, sobald du es hören kannst.“ | „Für später merken“, „Hörprobe“, „Sprache und Fassung wählen“ |
| Angekündigt (erscheint später) | „Anfragen, sobald es erscheint“ | „Erscheint am 04.02.2027.“ | „Für später merken“ (merkt nur), „Sprache und Fassung wählen“ |
| Eigene Anfrage, wartet oder wird besorgt | „Angefragt“, ohne Wirkung | der Satz des Stands, treu zum Schalter für die Nachricht („Wir melden uns, sobald du es hören kannst.“ oder „Du bekommst dazu keine Nachricht.“; „Ein Admin schaut sich das an.“ bei einem Problem) | „Anfrage zurückziehen“ |
| Eigene Anfrage, nichts gefunden | „Angefragt“ | „Noch nicht gefunden. Wir suchen jeden Tag weiter, du musst nichts tun.“ | „Anfrage zurückziehen“ |
| Eigene Anfrage nach einem „Nein“, mit dem AudioARR weitersucht | „Angefragt“ | was noch fehlt, an der Stelle von „Noch nicht gefunden.“, etwa „Die ungekürzte Fassung gibt es noch nicht. Wir suchen jeden Tag weiter, du musst nichts tun.“ ([Ein „Nein“, nach dem AudioARR weitersucht](#eine-frage-beantworten)) | „Anfrage zurückziehen“ |
| Eigene Anfrage für ein angekündigtes Buch | „Angefragt“ | „Erscheint am …“ und der Satz des Stands | „Anfrage zurückziehen“ |
| Anfrage eines anderen | das Wort des Stands, etwa „Wartet auf Freigabe“ | „Das hat schon jemand angefragt. Du musst nichts tun.“ | „Für später merken“ |
| Bereit zum Hören | „Jetzt hören“ (öffnet Audiobookshelf in einem neuen Tab) | „Öffnet die App Audiobookshelf.“ | – |
| Bereit, aber ohne Link nach Audiobookshelf | „Bereit zum Hören“ als Wort | – | – |
| In der Bibliothek, aber nicht im eigenen Konto in Audiobookshelf (`locked`, solange [jede Person nur ihre Bücher sieht](bibliothek.md#jede-person-sieht-nur-ihre-bücher)) | „Freischalten“ | „Dann siehst du es auch in deiner App Audiobookshelf.“ | – |
| Gerade freigeschaltet | „Jetzt hören“ | „Öffnet die App Audiobookshelf. Es kann eine Minute dauern, bis es dort erscheint.“ | – |
| Gerade freigeschaltet, ohne Link | „Bereit zum Hören“ als Wort | „Freigeschaltet. Es kann eine Minute dauern, bis es in deiner App Audiobookshelf erscheint.“ | – |
| Gesperrt, ohne das Recht `request` | „In der Bibliothek“ als Wort | – | – |
| Ohne das Recht `request` | nichts, auch keine Schritte | – | – |

- „Anfragen“ schickt die Anfrage sofort, mit `undoable: true`, und dreht im Knopf einen kleinen
  Kreis, bis der Server antwortet; weitere Tipps fragen nichts zweimal an. Wer das Blatt
  währenddessen schließt, fragt trotzdem an, der Toast kommt danach
  (`lib/book/requesting.svelte.ts`). Danach steht „Angefragt“ da, der Toast „Angefragt“ mit dem
  Titel bietet „Rückgängig“.
- „Freischalten“ ruft sofort `POST /unlocks` und dreht im Knopf denselben Kreis wie „Anfragen“,
  die Worte bleiben unsichtbar darunter, damit der Knopf seine Breite hält; Bildschirmleser hören
  „Wird freigeschaltet“. Ein zweiter Tipp schaltet nichts zweimal frei, und wer das Blatt
  währenddessen schließt, schaltet trotzdem frei (`lib/book/unlocking.svelte.ts`). Danach steht
  „Jetzt hören“ mit dem Link aus der Antwort an seiner Stelle und bekommt den Fokus (ein zweiter
  Tipp eines Doppeltipps öffnet ihn in den ersten 400 ms nicht);
  Bildschirmleser hören „Freigeschaltet. Es kann eine Minute dauern, bis es in deiner App
  Audiobookshelf erscheint.“ Kein Toast und kein „Rückgängig“: Eine Freischaltung nimmt niemand
  zurück. Was dieser Tab freigeschaltet hat, gilt sofort auch für die Cover darunter und bleibt,
  wenn ein Neuladen, das vorher begann, noch `locked` sagt. Solange ein Buch gesperrt ist, gibt
  es nirgends einen Link nach Audiobookshelf, auch nicht aus der Anfrage eines anderen.
- „Anfrage zurückziehen“ (unterstrichener Text) wirkt sofort, ohne Nachfrage, nur wo
  „Rückgängig“ die Anfrage zurückholen kann (`mayWithdraw`, wie auf der Seite einer Anfrage); der Toast
  „Anfrage zurückgezogen“ bietet „Rückgängig“, der Fokus geht auf „Anfragen“.
- „Für später merken“ und „Gemerkt“ sind ein Schalter (`aria-pressed`), Bildschirmleser hören
  „Gemerkt“ oder „Nicht mehr gemerkt“. Bei der eigenen Anfrage fehlt er, das Buch ist ja
  angefragt. Die leisen Schalter unter den Schritten, „Serie folgen“ / „Du folgst“ und „Nachricht,
  wenn es bereit ist“, sehen genauso aus: an zeigen sie nur am Wort und am gefüllten Symbol, nie
  mit einem Hintergrund.
- „Hörprobe“ steht neben den Knöpfen, wenn Audible eine hat und solange das Buch nicht in der
  Bibliothek ist ([entdecken.md](entdecken.md#hörprobe)).
- Was schiefging, steht an der Stelle des Satzes, ohne roten Kasten: „Das hat nicht geklappt.
  Versuch es gleich noch einmal.“, ohne Verbindung der Satz dazu, bei einer erreichten Grenze der
  Satz aus dem Profil („Du kannst diese Woche keine Hörbücher mehr anfragen. Ab Donnerstag, 27.
  November geht es wieder.“, [portal.md](portal.md#grenzen-pro-nutzer)). Ist das Buch inzwischen
  in der Bibliothek oder angefragt, lädt das Hörbuch neu und zeigt das. Beim Freischalten
  ebenso; ist das Buch nicht mehr in der Bibliothek (409), steht dort „Das Buch ist nicht mehr in
  der Bibliothek. Du kannst es anfragen.“, und das Hörbuch lädt neu und bietet „Anfragen“ an.
- Beim Laden steht eine ruhige Skizze da (Bühne, Cover, drei Balken), ein Fehler beim Laden sagt
  einen Satz mit „Noch einmal versuchen“.

**„Sprache und Fassung wählen“** (`RequestFold.svelte`, `lib/book/fold.ts`), ein Bereich zum
Aufklappen, ist bei jedem Öffnen eines Hörbuchs zu und neu vorbelegt; alles darin ist freiwillig:

- **Sprache:** die zwei Möglichkeiten, die zur gezeigten Ausgabe passen, bei einer deutschen
  „Deutsch, sonst Englisch“ und „Nur Deutsch“, bei einer englischen „Englisch, sonst Deutsch“
  und „Nur Englisch“. Vorbelegt ist, was die eigenen Sprachen für dieses Buch täten
  (`fallback_language` der Buchseite): bei einem Buch in der bevorzugten Sprache die Wahl aus
  dem Profil, bei einem in der anderen Sprache „Nur …“. Wer das Werk in der anderen Sprache will,
  öffnet dessen Ausgabe.
- **Fassung:** „Egal“ (das Profil entscheidet) oder „Nur ungekürzt“.
- **Nachricht an den Admin:** freier Text, bis 500 Zeichen.

Geschickt wird nur, was von der Vorbelegung abweicht, eine Anfrage ohne Wahl bleibt also eine
ohne Vorgaben ([wuensche.md](wuensche.md#vorgaben-zur-anfrage)). Sprecher und „Nur genau diese
Lesung“ bietet die Request-App nicht mehr an; im Admin-Bereich gehen sie weiter. Die Auswahl sind
echte Optionsfelder, als Segmente gezeichnet, die Pfeiltasten wechseln zwischen ihnen.

**Die vier Schritte** (`Journey.svelte`, `lib/book/journey.ts`): vor einer Anfrage unter „So geht
es weiter“, danach unter „So weit ist es“, erledigte Schritte gefüllt, der jetzige mit Ring und
`aria-current="step"`. Unter den Schritten steht „Einmal auf „Anfragen“ drücken genügt.“, „Das
geht meist noch am selben Tag.“, „Suchen, laden, Kapitel ordnen. Du musst nichts tun.“ und „In
der App Audiobookshelf.“ Wer keine Freigabe braucht (`requires_approval` von `GET /users/me`),
sieht den zweiten Schritt von Anfang an erledigt, mit „Für dich nicht nötig, es geht gleich
los.“ Untereinander im Blatt, auf der Seite ab 900 px in vier Spalten.

**Live:** Das Hörbuch folgt seiner Anfrage über die Live-Ereignisse und, solange AudioARR daran
arbeitet, mit einem Blick auf die Anfrage alle 10 Sekunden (nie zu Audible). Was ein Hörbuch über
seine Anfrage erfährt (`lib/book/known.svelte.ts`), gilt sofort für jede Ausgabe des Buchs und
jedes Cover darunter: Nach „Anfragen“ im Blatt steht unter dem Cover in der Reihe gleich
„Wartet auf Freigabe“.

**Öffnen und Schließen unter 900 px** (`lib/book/open.svelte.ts`, Rahmen
`routes/app/+layout.svelte`):

- Ein Tippen auf einen Link zu einem Hörbuch öffnet das Blatt über der Ansicht. Es ist ein
  Eintrag im Verlauf ohne eigene Seite (Shallow Routing, `page.state.book`): Die Adresse zeigt
  `/app/books/{asin}`, die Ansicht darunter bleibt, wie sie war, und scrollt nicht mit.
- Ein ähnlicher Titel oder eine andere Lesung im Blatt ersetzt das Blatt, statt ein zweites
  darüberzulegen; ein Zurück schließt es also immer.
- Schließen: das X, „Schließen“, die abgedunkelte Fläche darüber, das Blatt nach unten wischen
  ([Bewegung](#bewegung)), `Esc` und die Zurück-Taste. `Esc`
  in einem Textfeld (etwa in der Nachricht an den Admin) schließt nichts, damit der Text nicht
  verloren geht; über einem Dialog des Hörbuchs schließt `Esc` erst den Dialog.
- Ein Tippen mit Strg, Umschalt oder Alt und ein Link in einen neuen Tab bleiben gewöhnliche
  Links. Wird das Fenster mit offenem Blatt 900 px breit, nimmt die Seite des Hörbuchs seinen
  Platz ein: Das Blatt geht erst aus dem Verlauf, dann kommt die Seite als eigener Eintrag, und
  „Zurück“ wie die Zurück-Taste führen zur Ansicht, die darunter lag.
- Ein zweites Tippen innerhalb von 400 ms trifft weder das gerade geöffnete Blatt noch, was
  unter dem gerade geschlossenen lag (`tapShield` in `lib/book/shield.ts`, einer für den ganzen
  Rahmen; derselbe schützt „Zurück zu „Entdecken““ nach einer Suche ohne Treffer). Der Toast ist
  davon ausgenommen, „Rückgängig“ geht sofort; die Tastatur wirkt immer.
- Fokus: beim Öffnen auf dem Titel; beim Schließen zurück auf dem Cover, das es geöffnet hat,
  sonst auf einem Link zu diesem Buch in der Ansicht, sonst auf deren Überschrift, ohne die
  Ansicht zu verschieben. Solange das Blatt offen ist, ist der Rahmen darunter träge (`inert`:
  Ansicht, Seitenleiste, Leiste unten). Das Blatt ist ein `role="dialog"` mit `aria-modal`, aber
  ohne `showModal()`, und liegt wie der Toast neben dem Rahmen: So bleibt „Rückgängig“ mit Maus
  und Tastatur erreichbar, was ein modaler Dialog verhindern würde.

**Ab 900 px** führt derselbe Link auf die Seite des Hörbuchs. Sie nimmt die ganze Breite neben der
Seitenleiste: Die Bühne reicht bis an den Rand des Fensters, ihr Inhalt und alles darunter stehen
höchstens 1180 px breit in der Mitte; die anderen Ansichten bleiben bei 76rem. „Zurück“ und `Esc`
gehen zur vorigen Seite der Request-App, gibt es keine (die Seite kam über einen Link von außen), zu
„Entdecken“. Nach der Zurück-Taste geht der Fokus auf den Link zu diesem Buch in der Ansicht, sobald
deren Cover geladen sind, bis dahin auf ihre Überschrift (höchstens 3 Sekunden, `focusBookInView`).
Ein Link von außen (eine Nachricht, ein Lesezeichen) und das Neuladen zeigen das Hörbuch auf jeder
Breite als Seite, am Handy mit „Zurück“ zu „Entdecken“.

Gewählte Lösungen: das Blatt als Eintrag im Verlauf, den ein
ähnlicher Titel ersetzt; ein Abfänger im Rahmen für alle Links auf Hörbücher statt eines je Stelle;
wächst das Fenster mit offenem Blatt über 900 px, geht erst das Blatt aus dem Verlauf und die Seite
kommt als eigener Eintrag, damit „Zurück“ zur Ansicht darunter führt; das Blatt ohne `showModal()`
mit trägem Rahmen; `Esc` schließt aus einem Textfeld nicht (der Prototyp schließt überall); der
Fokus wartet nach der Zurück-Taste bis zu 3 Sekunden auf die Cover; vorhandene Texte statt neuer,
etwa „Andere Lesungen“ statt „Weitere Ausgaben“. Was Claude zum Anfragen selbst entschieden hat,
steht in [portal.md](portal.md#in-der-request-app).

### Eine Frage beantworten

Eine Frage an die Person ([portal.md](portal.md#rückfragen-statt-ablehnen)) beantwortet sie an zwei
Stellen, mit denselben Wörtern (`questions.*`, aus Grund und `params` formuliert von
`lib/questions/words.ts`) und über denselben Ablauf (`lib/mine/answering.svelte.ts`): auf ihrer
Karte in „Meine Hörbücher“ und auf dem Hörbuch. Eine Karte und ein Hörbuch zeigen deshalb nie
verschiedene Antworten.

- **Auf dem Hörbuch** (`BookView.svelte`, `bookActions` in `lib/book/actions.ts`, welche Frage es
  zeigt: `bookQuestion` in `lib/book/question.ts`): Wartet zur eigenen Anfrage eine Frage, steht
  über dem hellen Knopf der Grund als Pille und die Frage. Auf der Bühne steht der Grund weiß auf
  dem dunklen Schleier wie die kleinen Angaben, mit einem gelben Punkt davor; gelbe Schrift auf
  Gelb erreicht dort auf manchen Covern nicht 4,5 : 1. Der helle Knopf trägt die Antwort „Ja“ der
  Frage, ein leiser Knopf darunter die andere; „Für später merken“, „Hörprobe“, Zurückziehen und
  „Sprache und Fassung wählen“ fehlen so lange. Die kleinen Angaben und ab 900 px die Liste der
  Angaben neben den Schritten zeigen, was die Frage anbietet (Länge, Sprache und Fassung der
  angebotenen Ausgabe; was die Frage nicht sagt, fehlt), auch nach einem „Ja“, solange das Hörbuch
  die Antwort kennt: Die Anfrage holt dann das Angebotene (wie im Prototyp). Die vier Schritte
  heißen „Wir brauchen deine Antwort“, der dritte ist gelb, mit „AudioARR hat eine Frage an dich.
  Antworte oben, dann geht es weiter.“, in welchem Stand die Anfrage auch ist. Wartet sie noch auf
  Freigabe (eine Frage eines Admins), behält der zweite Schritt seinen Ring als der, an dem die
  Anfrage steht; der jetzige Schritt (`aria-current`, für Bildschirmleser „jetzt“) ist nur der
  dritte.
- **Antworten:** Ein Tippen schickt die Antwort sofort (`POST /questions/{id}/answer`), im Knopf
  dreht der Kreis, ein zweites Tippen schickt nichts zweimal. Danach lädt das Hörbuch seine Anfrage
  neu und zeigt, was sie jetzt ist. Der Satz unter dem Knopf wird zu „**Danke!**“ und dem Dank der
  Antwort (ohne zweites „Danke“, wenn der Dank schon damit beginnt, `thankYou` in
  `lib/mine/thanks.ts`), und solange sich die Antwort ändern lässt (`can_change`), steht „Antwort
  ändern“ darunter. Der Fokus bleibt auf dem hellen Knopf. Der Toast sagt „Antwort gespeichert“ mit
  dem Titel und bietet „Rückgängig“.
- **Eine Frage in eigenen Worten** (`own_question`): „Antworten“ öffnet erst das Pflichtfeld „Deine
  Antwort“ (bis 1000 Zeichen) mit dem Fokus darin, der helle Knopf heißt dann „Antwort schicken“.
  Leer abgeschickt steht „Schreib zuerst deine Antwort.“ da, und der Fokus geht ins Feld. „Ist mir
  egal“ antwortet sofort.
- **„Ja, jetzt hören“** (`in_library`) erfüllt die Anfrage mit dem Buch aus der Bibliothek, das
  ein anderes sein kann. Das Hörbuch zeigt danach „Jetzt hören“ mit dem Link aus der Antwort, als
  gewöhnlichen Link: Nach dem Warten auf den Server öffnet es keinen neuen Tab, das hielten
  Popup-Blocker auf. Dazu den Dank und „Antwort ändern“, obwohl die Anfrage jetzt am anderen Buch
  hängt: Der Ablauf merkt sich, zu welchem Buch er gefragt hat (der Server nennt nach der Antwort
  das neue Buch).
- **„Geht gerade nicht“** (`not_possible`): Die Anfrage ist abgelehnt. Das Hörbuch zeigt die Frage
  trotzdem (aus den offenen Fragen, `questionFor`), aber ohne die vier Schritte, denn hier geht es
  nicht weiter. „Für später merken“ merkt das Buch auf dem Server, der Schalter „Gemerkt“ und
  „Gemerkt“ in „Meine Hörbücher“ folgen; „Okay“ schließt die Frage. Danach bietet das Hörbuch
  wieder „Anfragen“ an.
- **Ein „Nein“, das die Anfrage beendet** (`not_released`, `long_not_found`, `audio_drama_only`):
  Danach steht „Anfragen“ wieder da, mit dem Dank und, solange es geht, „Antwort ändern“. Einen
  Satz für später gibt es nicht; das Hörbuch zeigt, was der Stand sagt.
- **Ein „Nein“, nach dem AudioARR weitersucht** (`abridged_only`, `other_language`, `in_library`,
  `other_narrator`, `collection_only`): Solange sich die Antwort ändern lässt, steht dort der
  Dank. Danach sagt der Satz unter „Angefragt“, was noch fehlt, etwa „Die ungekürzte Fassung gibt
  es noch nicht.“ (`laterWords` in `lib/questions/words.ts`), an der Stelle von „Noch nicht
  gefunden.“ und vor dem Satz des Stands, solange die Anfrage wartet, gesucht wird oder nichts
  gefunden hat und keine Frage an ihr offen ist (`answerBefore` in `lib/book/question.ts`; zählt
  nur die neueste Antwort, und nur, wenn sie „Nein“ war). Die Anfrage bringt ihre letzte Antwort
  nur mit, solange sie sich ändern lässt oder AudioARR mit ihr sucht. Danach fragt das Hörbuch
  selbst nach (`GET /questions?wish_id=…&state=answered&mine=true`, `asksForAnswers`): einmal je
  Öffnen und noch einmal nach einem Live-Ereignis zur Anfrage, nie für die Anfrage eines anderen.
  Geht das schief, bleibt der Satz des Stands. Die Zeilen unter „Unterwegs“ zeigen den Satz
  nicht: Die Liste der Anfragen trägt die Antwort nach dieser Zeit nicht mehr, und jede Zeile
  bräuchte eine eigene Abfrage, bei jedem Neuladen der Seite.
- **„Antwort ändern“** und **„Rückgängig“** im Toast tun dasselbe: Sie nehmen die Antwort zurück
  (`DELETE /questions/{id}/answer`), und die Frage steht wieder offen da, mit dem Fokus auf ihrem
  ersten Knopf; „Antwort ändern“ nimmt auch den Toast weg. Der Server erlaubt das, solange
  `can_change` gilt, nicht nur die 6 Sekunden des Toasts. Lehnt der Server ab (409), schaut die
  App nach, was jetzt gilt (`GET /questions/{id}` und die Anfrage): Sucht AudioARR gerade mit der
  Antwort, geht es gleich wieder, „Antwort ändern“ bleibt, und dort (oder im Toast) steht
  „AudioARR sucht gerade danach. Versuch es gleich noch einmal.“ Steht die Antwort fest,
  verschwindet „Antwort ändern“, dort steht „Die Antwort lässt sich nicht mehr ändern.“, und das
  Hörbuch lädt seine Anfrage neu. Ging der Fokus mit dem Knopf, steht er danach auf dem hellen
  Knopf des Hörbuchs oder auf der Karte.
- **Was schiefgeht**, steht an der Stelle des Satzes, ohne Rot: ohne Verbindung der Satz dazu; hat
  sich die Frage inzwischen erledigt (409), lädt das Hörbuch neu, zeigt, was jetzt gilt, und sagt
  „Die Frage hat sich inzwischen erledigt.“; sonst „Das hat nicht geklappt. Versuch es gleich noch
  einmal.“ Verschwindet eine Karte in „Meine Hörbücher“ mit ihrer Frage, sagt es der Toast. Kommt
  der Satz unter einer Karte neu dazu, scrollt die Seite so weit, dass er über der Leiste unten
  steht.
- **In „Meine Hörbücher“** wird die Karte nach der Antwort an ihrem Platz zur Dankeskarte
  („**Danke!**“, der Dank und „Antwort ändern“, solange es geht), mit dem Fokus auf ihrem ersten
  Knopf, ohne Knopf auf der Karte selbst. Dankeskarten bleiben, bis die Person einen anderen Tab öffnet; ein Hörbuch dazwischen
  beendet den Besuch nicht. „Antwort ändern“ oder „Rückgängig“ machen sie wieder zur Frage.
- Jede Antwort und jede zurückgenommene bringt das Abzeichen, den Rest der Grenzen und das Wort auf
  allen Covern sofort auf den neuen Stand, auch wenn die Anfrage dabei zu einem anderen Buch
  umzieht (`in_library`).

### Seit deinem letzten Besuch

Was seit dem letzten Besuch mit den eigenen Anfragen geschah (`GET /me/recap`,
[portal.md](portal.md#rückblick-seit-deinem-letzten-besuch)), zeigt „Entdecken“ als Reihe runder
Cover. Ein Tippen auf eines öffnet darüber eine Geschichte wie bei Instagram: eine Karte je
Eintrag, am Ende eine Zusammenfassung. Von selbst startet sie nie. Code in `lib/recap/`: die Regeln
als reine Module mit Specs (`cards.ts` die Karten, `summary.ts` die Zusammenfassung, `timing.ts`
die Zeit, `seen.ts` das Gesehene, `day.ts` die Tage), der Speicher `recap.svelte.ts`, der Eintrag
im Verlauf `open.svelte.ts` und die Bausteine `Circles.svelte`, `Story.svelte`, `StoryBody.svelte`,
`StoryActions.svelte` und `StorySummary.svelte`; die Texte in `lib/i18n/messages/recap.de.ts` und
`recap.en.ts`.

- **Die Kreise** (`Circles.svelte`) stehen über den Reihen und verschwinden mit ihnen während einer
  Suche ([entdecken.md](entdecken.md#seit-deinem-letzten-besuch)). Oben „Seit deinem letzten
  Besuch“, rechts leise der Tag des letzten Besuchs (`visitDay` in `day.ts`, nach den Kalendertagen
  des Geräts wie `calendarDay` in `lib/mine/arrival.ts`): „Heute“, „Gestern“, in den letzten sechs
  Tagen der Wochentag („Montag“), davor das Datum („3. November“, aus einem anderen Jahr mit der
  Jahreszahl). Darunter ein Knopf je Eintrag in der Reihenfolge des Servers: ein Ring um das Cover,
  innen 68 px (ab 900 px 72 px, ab 1200 px 80 px), mit 3 px Abstand und 2,5 px Rand wie im
  Prototyp, unter ihm in höchstens zwei Zeilen, was geschah:
  „Bereit zum Hören“, „Frage an dich“, „Wird besorgt“, „Noch nicht gefunden“, „Neu für dich“, nach
  einer Antwort „Beantwortet“, nach dem Zurückziehen „Zurückgezogen“. Ungesehen stehen Ring und
  Wort in der Farbe der Schrift, gesehen ist der Ring in der Farbe der Linien und das Wort leise.
  Bildschirmleser hören „Momo: Bereit zum Hören“, gesehen „Momo: Bereit zum Hören, gesehen“. Am
  Handy steht eine Reihe bis an die Ränder, die sich wischen lässt; mit einer Maus unter 900 px
  bricht sie um. Ohne Cover steht das Symbol eines Hörbuchs im Kreis. Ohne Einträge fehlt alles,
  auch die Überschrift. Nimmt ein neues Laden den Kreis mit dem Fokus weg, geht der Fokus auf den
  Kreis, der jetzt an seiner Stelle steht, sonst auf die Überschrift der Seite.
- **Laden:** einmal je Besuch von „Entdecken“ und nach den Live-Ereignissen `wish.`, `import.` und
  `release.` (neue Bände), nie während die Geschichte offen ist: Dann lädt der Rückblick einmal,
  sobald sie zu ist, damit sich keine Karte unter dem Finger ändert. Bis die neuen Daten da sind,
  bleiben die alten stehen. Schlägt das erste Laden fehl, fehlen die Kreise, ohne Meldung; schlägt
  ein späteres fehl, bleiben die Kreise, die schon da sind.
- **Die Geschichte** (`Story.svelte`, im Rahmen der Request-App wie das Blatt eines Hörbuchs) ist
  ein Dialog „Seit deinem letzten Besuch“ (`role="dialog"`, `aria-modal`): am Handy über den
  ganzen Bildschirm, von 600 bis 899 px eine Karte mit 20 px Ecken (höchstens 480 px breit), ab
  900 px eine Karte im Format eines Handys (9 : 16, höchstens 440 px breit) in der Mitte, links und
  rechts daneben die runden Knöpfe „Zurück“ und „Weiter“. Dahinter dunkelt `backdrop` (Schwarz zu
  82 %, in beiden Designs) die Seite ab. Der Rahmen ist so lange `inert`, der Toast bleibt
  erreichbar.
  - Oben ein Balken je Karte und einer für die Zusammenfassung, darunter das Zeichen, „Seit deinem
    letzten Besuch“ mit dem Tag, „Pausieren“ (angehalten „Weiter abspielen“) und das X
    „Schließen“. In der Mitte das Cover, das Wort mit seinem Punkt, der Titel in Newsreader
    (`title-story`, Fokusziel), der Text und, wo es passt, die vier Teile des Wegs; unten die
    Knöpfe.
  - Der Grund jeder Karte ist die Farbe ihres Covers (`coverTint` aus `lib/discover/tint.ts`, wie
    die Bühne eines Hörbuchs), die Schrift darauf weiß. Die Zusammenfassung steht auf
    `surface-raised`, im hellen Design also hell.
- **Die Karten** (`storyCard` in `cards.ts`, über `cardFor` in `recap.svelte.ts` mit dem, was
  dieser Tab weiß; die Kreise lesen dieselben Karten):

  | Karte | Wort | Text | Knöpfe |
  | --- | --- | --- | --- |
  | angekommen | Bereit zum Hören | „Seit heute in Audiobookshelf. Viel Spaß beim Hören.“ (gestern, ein Wochentag oder „Seit dem 3. November …“) | „Jetzt hören“ öffnet Audiobookshelf; ohne Link keiner |
  | Frage | Frage an dich | die Frage, mit denselben Wörtern wie in „Meine Hörbücher“ | die Antwort „Ja“ hell, die andere leise; eine Frage in eigenen Worten öffnet erst ihr Feld |
  | beantwortet | Beantwortet | „**Danke!**“ und der Dank der Antwort | „Antwort ändern“, solange es geht |
  | unterwegs | Wird besorgt | „Ein Admin hat freigegeben. AudioARR besorgt es gerade.“; wer ohne Freigabe anfragt, liest nur den zweiten Satz | keine, dafür die vier Teile des Wegs |
  | nichts gefunden | Noch nicht gefunden | „Wir haben es noch nirgends gefunden und suchen jeden Tag weiter. Du musst nichts tun.“; schickt der Server mit dem Eintrag eine Frage, auf die die Person „Nein“ sagte und mit der AudioARR weitersucht, erst der Satz, was noch fehlt (`laterWords`). Das tut er bisher nicht: Er schickt Fragen nur, solange sie offen sind | keine, dafür die vier Teile |
  | neuer Band | Neu von {Autor} | „Du hast „{Titel}“ angefragt. Möchtest du auch Band 4?“, ohne Nummer „… auch „{Titel}“?“ | „Anfragen“ hell, „Nein, danke“ leise |
  | nach „Anfragen“ | Neu von {Autor} | „**Angefragt.** Ein Admin gibt es frei.“, ohne Freigabe „**Angefragt.** Du bekommst eine Nachricht, sobald du es hören kannst.“ | „Rückgängig“, dazu die vier Teile |
  | zurückgezogen | Zurückgezogen | „Du hast die Anfrage zurückgezogen.“ | keine |

  - Antworten gehen über denselben Ablauf wie in „Meine Hörbücher“ und auf dem Hörbuch
    (`lib/mine/answering.svelte.ts`, [Eine Frage beantworten](#eine-frage-beantworten)), aber ohne
    Toast: Die Karte sagt den Dank, Bildschirmleser hören „Danke! …“. Ein Fehler steht unter den
    Knöpfen.
  - „Anfragen“ fragt den Band an wie das Hörbuch (`requestBook` in
    `lib/book/requesting.svelte.ts`, mit `undoable`), ebenfalls ohne Toast; „Rückgängig“ auf der
    Karte nimmt die Anfrage zurück (`POST /wishes/{id}/undo`), Bildschirmleser hören „Anfrage
    zurückgezogen.“. „Angefragt.“ mit „Rückgängig“ gilt, solange die Karte zu sehen ist; kommt sie
    wieder, heißt es „**Schon angefragt.**“ ohne Knopf. Ist eine Grenze erreicht, steht ihr Satz
    wie auf dem Hörbuch unter den Knöpfen („Du kannst diese Woche keine Hörbücher mehr anfragen. Ab
    … geht es wieder.“); ist das Buch inzwischen da, „Das Hörbuch ist schon da. Du findest es in
    Audiobookshelf.“
  - „Nein, danke“ speichert die Absage (`POST /me/recap/offers/{book_id}/dismiss`) und zeigt die
    nächste Karte. Der Kreis des Bands und seine Zeile in der Zusammenfassung gehen sofort; die
    Karte bleibt in der offenen Geschichte stehen, damit sich die Balken nicht verschieben.
    Schlägt das Speichern fehl, bleibt es still, und der Band kommt wieder.
  - Die Anfrage eines anderen, der die Person folgt (`wish.mine` ist `false`), kommt nur als
    „Bereit zum Hören“, ohne „Du hast … angefragt“ und ohne Knöpfe, die der anfragenden Person
    gehören.
  - Knöpfe zählen in den ersten 400 ms einer Karte nicht, ein Doppeltippen nur einmal. Antworten
    und Anfragen bringen das Abzeichen, die Grenzen und die Wörter auf den Covern sofort auf den
    neuen Stand wie überall.
- **Zeit** (`timing.ts`, ein Zustandsautomat ohne Timer; die Geschichte treibt ihn mit
  `requestAnimationFrame`): Der Balken einer Karte füllt sich in 5 Sekunden, dann kommt die nächste
  von selbst; der der Zusammenfassung in 6 Sekunden, aber sie schließt nie von selbst. Eine Karte
  **wartet** (ihr Balken steht voll, „Pausieren“ fehlt), wenn sie fragt (eine offene Frage, ein
  Band, der nicht angefragt ist), wenn die Person auf ihr etwas getan hat, wenn das Gerät um
  weniger Bewegung bittet (dann jede Karte) und wenn ihr Inhalt mehr als 16 px zu hoch ist. Unter
  den Knöpfen steht dann, wie es weitergeht:

  | Gerät | Karte fragt | Karte wartet sonst |
  | --- | --- | --- |
  | Finger | Antworte oder tippe rechts, um weiterzublättern. | Tippe rechts, um weiterzublättern. |
  | Maus unter 900 px | Antworte oder klicke auf die rechte Seite, um weiterzublättern. | Klicke auf die rechte Seite, um weiterzublättern. |
  | Maus ab 900 px | Antworte oder klicke auf den Pfeil rechts. | Weiter mit dem Pfeil rechts. |

  Anhalten: „Pausieren“, die Leertaste oder K, ein Finger oder die Maus 450 ms auf der Karte (das
  Loslassen blättert dann nicht), die Maus über den Knöpfen und der Fokus in ihnen. Jede neue Karte
  läuft wieder.
- **Blättern und schließen:** Vor geht es mit einem Tippen auf die rechten 70 % der Karte, dem
  Pfeil rechts, Enter (nicht auf einem Knopf oder Link) und „Weiter“, zurück mit den linken 30 %,
  dem Pfeil links und „Zurück“; auf der ersten Karte zeigt „Zurück“ sie noch einmal. Ein gehaltener
  Pfeil blättert nur einmal. Kopf und Knöpfe bleiben frei vom Tippen. Vor nach der Zusammenfassung
  schließt die Geschichte, ebenso Esc, das X, ein Klick neben die Karte und am Handy die
  Zurück-Taste. Im Feld einer Antwort in eigenen Worten gehören alle Tasten dem Feld, auch Esc und
  die Pfeile; mit Alt, Strg oder Meta gehören sie dem Browser (Alt + Pfeil links geht zurück, Strg
  + K sucht). Eine abgelaufene Anmeldung (401) schließt sie mit allem anderen.
- **Verlauf und Fokus:** Ein Tippen auf einen Kreis schreibt einen Eintrag in den Verlauf
  (`page.state.story` mit dem Schlüssel des Eintrags, ohne eigene Seite, wie das Blatt eines
  Hörbuchs) und öffnet die Geschichte bei diesem Eintrag. Der Fokus geht auf die Karte, nach jedem
  Blättern der Person auf den neuen Titel. Nach dem Öffnen und Schließen trifft ein Tippen 400 ms
  lang nichts darunter (`tapShield` in `lib/book/shield.ts`). Danach geht der Fokus ohne Scrollen
  zurück auf den Kreis, der sie öffnete (sonst auf den Kreis des Eintrags, sonst auf den Kreis,
  der jetzt an seiner Stelle steht, etwa nach „Nein, danke“, sonst auf die Überschrift der
  Seite), wenn er in der Geschichte oder nirgends war.
- **Bewegung:** Die Karte öffnet aus 96 % ihrer Größe mit einem Einblenden (320 ms). Beim
  Öffnen, nach einem Blättern der Person und wenn ihre Antwort, „Anfragen“ oder „Rückgängig“ die
  Worte der Karte ändert, steigt der Inhalt in 420 ms auf; kommt eine Karte von selbst, steht er
  still. Der Grund wechselt zwischen zwei Karten in 420 ms die Farbe, beim Öffnen sofort; die
  Schrift wechselt sofort, damit sie nie in einem Grund verschwindet, der noch unterwegs ist. Mit
  weniger Bewegung bewegt sich nichts, und jede Karte wartet.
- **Die Zusammenfassung** (`summaryRows` in `summary.ts`, `StorySummary.svelte`): „Das war alles
  seit Montag.“ (heute „Das war alles von heute.“, gestern „… seit gestern.“, früher „… seit dem
  3. November.“), darunter eine Zeile je Gruppe mit bis zu drei überlappenden kleinen Covern, die
  Zahl in Worten bis zwölf („Zwei“, „Drei“ …), danach in Ziffern:

  | Gruppe | eine Karte | mehrere | darunter |
  | --- | --- | --- | --- |
  | angekommen | Bereit zum Hören | Zwei Hörbücher bereit zum Hören | die Titel |
  | offene Fragen | Eine Frage an dich | Zwei Fragen an dich | In „Meine Hörbücher“ |
  | beantwortet (nur ohne offene Frage) | Eine Frage beantwortet | Zwei Fragen beantwortet | Danke, wir machen weiter |
  | unterwegs | Wird besorgt | Zwei werden besorgt | die Titel |
  | nichts gefunden | Noch nicht gefunden | Zwei noch nicht gefunden | die Titel · wir suchen jeden Tag weiter |
  | zurückgezogen | Zurückgezogen | Zwei zurückgezogen | die Titel |
  | neue Bände, eine Zeile je Autor | Neu von {Autor} | Neu von {Autor} | je Band „{Titel} · wartet auf Freigabe“ (das Wort der Anfrage) oder „{Titel} · noch nicht angefragt“ |

  Der helle Knopf „Zu meinen Hörbüchern“ schließt die Geschichte und öffnet „Meine Hörbücher“:
  Erst geht der Eintrag der Geschichte aus dem Verlauf wie mit Zurück, dann bekommt „Meine
  Hörbücher“ einen eigenen (`storyToMine` und `mineAfterStory` in `open.svelte.ts`); Zurück führt
  von dort nach „Entdecken“. War der Fokus in der Geschichte, steht er danach auf der Überschrift
  „Meine Hörbücher“.
- **Gesehen** (`recap.svelte.ts`, `seen.ts`): Eine Karte ist gesehen, sobald sie da war, die
  Zusammenfassung zählt nicht. Ihr Kreis wird grau, wenn die Geschichte schließt. Den Zeiger auf
  dem Server (`POST /me/recap/seen` mit `until`, einmal je Rückblick) rückt die Request-App nur,
  wenn die Zusammenfassung kommt und jede Karte gesehen ist, in diesem Browser auch über mehrere
  Öffnungen, oder mit „Zu meinen Hörbüchern“. Bis dahin merkt sich der Browser je Login, was
  gesehen ist (`localStorage` unter `audioarr.recap.seen.<login>`: der Beginn `since` des
  Rückblicks und je Eintrag Schlüssel und Zeit des Ereignisses; geht das Speichern nicht, gilt es
  nur, solange der Tab offen ist). So bleiben die gesehenen Kreise beim nächsten Besuch grau und
  die anderen hell. Ein neueres Ereignis unter demselben Schlüssel ist wieder neu. Rückt der
  Zeiger, auch auf einem anderen Gerät, beginnt der nächste Rückblick woanders, und das Gemerkte
  geht. Bis zum nächsten Laden bleiben die Kreise dann grau; danach bringt der Rückblick nur Neues
  und die Fragen, die noch offen sind (Regel des Servers). Liegt der Zeiger mehr als 30 Tage
  zurück, beginnt der Rückblick 30 Tage vor dem Laden, und sein `since` rückt mit jedem Laden mit,
  obwohl der Zeiger bleibt. Die Request-App erkennt das daran, dass `since` 30 Tage vor `until`
  liegt (`capped` und `continues` in `seen.ts`), und behält das Gemerkte; was aus den 30 Tagen
  gefallen ist und nicht mehr kommt, vergisst sie (`seenWithin`).
- **Was die Person hier tat** (`mergeItems` in `cards.ts`), bleibt im Kreis stehen, auch wenn der
  Rückblick neu lädt, solange es derselbe Rückblick ist (dasselbe `since`, oder bei 30 Tagen der
  mitrückende Beginn):
  - Zurückgezogen: Der Server lässt zurückgezogene Anfragen weg. Was die Person in diesem Tab
    zurückgezogen hat (`withdrawnHere` in `lib/book/known.svelte.ts`), behält seinen Kreis mit
    „Zurückgezogen“; bringt der Server die Anfrage wieder, gilt seine.
  - Beantwortet: Der Server schickt nur offene Fragen und die Anfrage danach unter einem anderen
    Schlüssel, etwa als „Noch nicht gefunden“. Eine in diesem Tab beantwortete Frage behält ihren
    Kreis „Beantwortet“, grau, wenn ihre Karte gezeigt wurde, auch nach einem Besuch von „Meine
    Hörbücher“ (`noteQuestion` in `recap.svelte.ts`); der Eintrag, den der Server für dieselbe
    Anfrage schickt, fehlt dann. Ist das Buch inzwischen da oder wartet eine andere Frage, gilt
    der Eintrag des Servers.
  - Angefragt: Ein Band, der hier angefragt wurde, kommt nicht mehr als Angebot. Sein Kreis bleibt
    „Neu für dich“, seine Karte sagt „**Schon angefragt.**“, und die Anfrage fehlt unter ihrem
    eigenen Schlüssel.

Vorgegeben sind: der Rückblick als Geschichte wie bei Instagram, die nur von den
Kreisen auf „Entdecken“ startet; ein Zeiger „zuletzt gesehen“ je Konto; die Bewegung des Prototyps
(die Balken, das Aufsteigen und Einblenden der Karte, der Wechsel der Farbe), die mit weniger
Bewegung entfällt; flach, ohne Namen eines Admins, Wörter statt Zeichen; Zurück schließt Ebenen.
Dazu gewählt:

- Der Zeiger rückt nur, wenn die Person jede Karte gesehen hat (die Zusammenfassung erreicht und
  jede Karte gezeigt, nicht schon, wenn eine Geschichte ab dem dritten Kreis bis zum Ende lief),
  oder wenn sie über „Zu meinen Hörbüchern“ geht. Wer früher schließt, findet beim nächsten
  Besuch, was nicht gezeigt wurde; was gezeigt wurde, bleibt in diesem Browser grau. Weil es einen
  Zeiger je Konto gibt, leert ein Zeiger, der am Handy rückt, auch die Kreise am Computer.
- Eine gezeigte Karte „Bereit zum Hören“ nimmt dem Buch das „neu“ im Abzeichen nicht: Das
  Abzeichen hat einen eigenen Zeitpunkt je Konto (`mine_seen_at`), keinen je Buch; erst ein Besuch
  von „Meine Hörbücher“ setzt es zurück.
- Die Farben kommen aus den Covern wie überall. Die Zusammenfassung steht auf `surface-raised`,
  im hellen Design also hell; der Prototyp zeigt dort nur den dunklen Wert.
- „Nein, danke“ wird gespeichert, anders als in der Vorführung des Prototyps.
- Der Tag des letzten Besuchs heißt „Heute“ und „Gestern“, dann bis sechs Tage zurück wie der
  Wochentag, davor das Datum: Ein Wochentag für heute („Donnerstag“ an einem Donnerstag) läse sich
  wie vor einer Woche.
- Die Karte „Bereit zum Hören“ sagt „Seit heute in Audiobookshelf“ statt „Seit heute Morgen“: Sie
  zählt Kalendertage wie „Seit heute da“ in „Meine Hörbücher“.
- Ohne Link nach Audiobookshelf hat die Karte „Bereit zum Hören“ keinen Knopf; das Wort über dem
  Titel sagt es schon, wie auf dem Hörbuch.
- „Ein Admin hat freigegeben.“ liest nur, wessen Anfragen eine Freigabe brauchen: Die anderen hat
  niemand freigegeben.
- Ein neuer Band ohne Nummer (der Server kennt keine) fragt nach seinem Titel.
- „Zurückgezogen“ gilt für Anfragen, die die Person in diesem Tab zurückgezogen hat; sonst
  verschwände ihr Kreis, statt es zu sagen. Ebenso bleiben eine hier beantwortete Frage
  („Beantwortet“) und ein hier angefragter Band an ihrem Platz, statt zu verschwinden oder unter
  anderem Schlüssel hell wiederzukommen; Neues zur selben Anfrage („Bereit zum Hören“, eine andere
  Frage) geht vor.
- „Nein, danke“ nimmt den Kreis des Bands und seine Zeile in der Zusammenfassung sofort weg; in
  der offenen Geschichte bleibt seine Karte stehen.
- Ein Rückblick, dessen Beginn auf 30 Tage gekürzt ist, gilt als derselbe, auch wenn sein `since`
  mit jedem Laden mitrückt: Der Server sagt der Request-App den Zeiger nicht, und sonst würden die
  gesehenen Kreise bei jedem Laden wieder hell.
- Der Inhalt einer Karte steigt wie im Prototyp auch beim Öffnen und nach einer Antwort oder
  Anfrage auf ihr auf, nicht nur nach einem Blättern.
- Die Zusammenfassung zählt je Gruppe („Zwei Hörbücher bereit zum Hören“) statt einer Zeile je
  Eintrag wie im Prototyp, weil ein Rückblick bis zu 20 Einträge hat; neue Bände stehen je Autor,
  Zurückgezogenes in einer eigenen Zeile nach „Noch nicht gefunden“. Sind noch Fragen offen,
  steht nur ihre Zeile, nicht auch die der beantworteten.
- Angehalten bleibt nur die Karte, auf der es geschah; die nächste läuft wieder, wie im Prototyp.
- Antworten und Anfragen in der Geschichte kommen ohne Toast; „Rückgängig“ steht auf der Karte,
  und Fehler sagen ihren Satz wie sonst. „Angefragt.“ mit „Rückgängig“ steht nur, solange die
  Karte zu sehen ist, danach „Schon angefragt.“
- „Zu meinen Hörbüchern“ nimmt erst den Eintrag der Geschichte aus dem Verlauf und öffnet dann
  „Meine Hörbücher“ mit eigenem Eintrag, statt den Eintrag zu ersetzen: Ersetzt teilte die Seite
  den Platz von „Entdecken“ im Verlauf, und Zurück änderte dann die Adresse, ließe aber „Meine
  Hörbücher“ stehen.
- Die Kreise laden auch bei `release.` neu, damit ein neuer Band ohne Neuladen kommt. Ein Fehler
  beim Laden zeigt keine Meldung: Der Rückblick ist ein Gruß, keine Aufgabe.

### Toast und „Rückgängig“

Der Toast (`lib/portal/toast.svelte.ts`, `Toast.svelte`, einmal im Rahmen der Request-App) sagt
kurz, was gerade geschehen ist, und bietet „Rückgängig“ an:

- „Angefragt“ mit dem Titel nach „Anfragen“, auch für eine ganze Serie (dann mit ihrem Namen),
  ob auf dem Hörbuch oder mit „Fehlende anfragen“ und „Nur die Lücken“ auf der Seite „Lücken“;
  „Anfrage zurückgezogen“ mit dem Titel nach dem Zurückziehen, auf dem Hörbuch und auf der Seite
  einer Anfrage; „Antwort gespeichert“ mit dem Titel nach einer Antwort auf eine Frage, auf dem
  Hörbuch und in „Meine Hörbücher“. Dort nimmt „Rückgängig“ die Antwort zurück, wie „Antwort
  ändern“ ([Eine Frage beantworten](#eine-frage-beantworten)). In der Geschichte „Seit deinem
  letzten Besuch“ kommen Antworten und Anfragen ohne Toast: Die Karte sagt es selbst und trägt
  „Rückgängig“ ([oben](#seit-deinem-letzten-besuch)).
- Er steht 6 Sekunden; solange die Maus auf ihm liegt oder der Fokus in ihm ist, wartet er und
  zählt danach neu. Es gibt immer nur einen: Ein neuer ersetzt den alten in derselben Fläche.
- Am Handy steht er über der Leiste unten, höchstens 440 px breit in der Mitte, ab 900 px unten
  mittig im Inhalt neben der Seitenleiste. Papier auf Tinte, ohne Schatten.
- Bildschirmleser hören ihn höflich („Angefragt. Der Marsianer. Du kannst es 6 Sekunden lang
  rückgängig machen.“). Über dieselbe Stelle sagt das Hörbuch „Gemerkt“ und „Nicht mehr
  gemerkt“; die Request-App hat nur diese eine.
- „Rückgängig“ mit der Tastatur: Danach steht der Fokus auf dem hellen Knopf des Hörbuchs (ist
  es noch offen), nach einer Antwort in „Meine Hörbücher“ auf dem ersten Knopf der Frage, die
  wieder offen ist, sonst auf der Überschrift der Ansicht.
- Geht „Rückgängig“ nicht mehr, sagt der Toast den Satz des Servers, etwa „Das lässt sich nicht
  mehr rückgängig machen“ (deutsch, auch in der englischen Oberfläche). Fehlt einer, nimmt er
  seinen eigenen. Was auf dem Server geschieht:
  [portal.md](portal.md#rückgängig-zurückziehen-wiederherstellen).

### Aussehen der Request-App

Die Request-App folgt dem Prototyp des Portals: flach, Bücher bringen die Farbe, Wörter statt
Symbolen. Die Werte stehen in `frontend/src/routes/layout.css`; `data-area="app"` am
Wurzelelement (gesetzt in `app.html` vor dem ersten Bild) gibt der Request-App ihr helles Papier.

- **Dunkel ist die Vorgabe.** Wer nie gewählt hat, bekommt unter `/app` das dunkle Design, der
  Admin-Bereich folgt weiter dem Gerät. „Dunkel“, „Hell“ und „Wie mein Gerät“ (im Profil und in
  der Einführung) bleiben in diesem Browser gespeichert, „Wie mein Gerät“ ausdrücklich, und gelten
  dann in beiden Bereichen (`lib/theme.svelte.ts`, dieselbe Regel im Skript in `app.html`).
- **Flach:** keine Verläufe, kein Leuchten, keine Schatten, nichts ist weichgezeichnet. Die
  Bühne eines Hörbuchs steht auf festen Farben (`stage`, `on-stage`), die Leiste unten am Handy
  auf `surface` zu 94 % wie im Prototyp, ohne Weichzeichner; Cover tragen keine Knöpfe mehr.
  Dialoge und die Karten der Einführung heben sich nur durch ihren Rand ab; hinter einem Dialog und dem Blatt eines Hörbuchs dunkelt
  `scrim` die Seite ab, hinter den Karten der Einführung ab 900 px Schwarz zu 70 % wie im Prototyp, hinter der Geschichte „Seit deinem letzten Besuch“ das dunklere
  `backdrop` des Prototyps (Schwarz zu 82 %, in beiden Designs). Der Toast ist Papier auf Tinte,
  ebenfalls ohne Schatten.
- **Auf einer Bühne** (Grund in der Farbe eines Covers, Klasse `on-cover`) nimmt leiserer Text
  `on-stage`, Weiß zu 86 %: `tint.ts` macht jede Bühne dunkel genug für 7:1 mit Weiß, damit
  bleiben für ihn mindestens 5,6:1 (ein festes Grau fiele auf hellen Bühnen auf 4,1:1).
- **Zwei Schriften:** Buchtitel und große Überschriften in Newsreader, mittelstark
  (`title-page`, `title-book`, `title-section`); alles, was man antippt oder überfliegt, in Hanken
  Grotesk, auch Abzeichen neben einem Seitentitel und der Name im Zeichen von AudioARR. Der
  Admin-Bereich hat dieselben zwei Schriften ([Schriften im Admin-Bereich](#schriften-im-admin-bereich)).
- **Maße:** Ecken von 6, 10, 16 und 20 px (`rounded-cover`, `rounded-panel`, `rounded-card`,
  `rounded-sheet`), Knöpfe 52 px hoch für die Hauptsache einer Ansicht und 44 px für alles
  andere (`h-button`, `h-button-sm`) mit 12 px Ecken (`rounded-button`). Ab dem Breakpoint
  `desktop` (900 px) zeigt der Rahmen die Seitenleiste und ein Hörbuch seine Seite statt des
  Blatts; `wide` (1200 px) steht bereit. Der Admin-Bereich wechselt weiter bei 1024 px.
- **Farben im Hellen:** das Papier des Prototyps. Grün und Blau behalten die Werte des
  Admin-Bereichs, weil die des Prototyps auf diesem Grund als Schrift zu wenig Kontrast haben
  (4,0:1 und 4,5:1); Gelb nimmt das dunklere des Prototyps.
- **Bewegung** antwortet nur auf das, was jemand tut, und entfällt, wenn das Gerät um weniger
  Bewegung bittet. Platzhalter beim Laden stehen still; was ohne Tippen läuft, dreht sich nicht
  (auch nicht der Abgleich einer Liste, das Wort sagt es). Zeiten und Regeln:
  [Bewegung](#bewegung).

### Farbthemen

Neben „Hell“ und „Dunkel“ gibt es das **Farbthema**: eine zweite, eigene Wahl. Jedes Farbthema
hat eine helle und eine dunkle Fassung, beides mischt sich frei („Rosé“ in Dunkel, „Wald“ in „Wie
mein Gerät“ …). „Graphit“ ist der Auftritt, den AudioARR immer hatte, bleibt die Vorgabe und ist
das einzige Thema ohne Eintrag am Wurzelelement; alle anderen setzen `data-palette="<id>"` dort.

| Kennung    | Name        | Vorbild                                                                                  | Hell: Grund / Akzent | Dunkel: Grund / Akzent |
| ---------- | ----------- | ---------------------------------------------------------------------------------------- | -------------------- | ---------------------- |
| `graphit`  | Graphit     | der Auftritt von AudioARR                                                                | `#f5f4ef` / `#18191a` | `#141516` / `#f1efe9`  |
| `espresso` | Espresso    | Flame, Thema „espresso“ (`#21211F`, `#D1B59A`) und die Kaffee-Palette von Coolors         | `#f6eee6` / `#7f5539` | `#21211f` / `#d1b59a`  |
| `hermes`   | Petrol      | Hermes-Dashboard, „Hermes Teal“ (`#041c1c`, Text `#ffe6cb`, Gold `#ffbd38`)              | `#f7f0e4` / `#0b6460` | `#041c1c` / `#ffbd38`  |
| `nous`     | Kobalt      | Hermes-Dashboard, „Nous Blue“ (hell `#E8F2FD` mit `#0053FD`, dunkel im Ton von GitHub)    | `#eaf3fd` / `#0053fd` | `#0d1117` / `#4a84fe`  |
| `midnight` | Midnight    | Hermes-Dashboard, „Midnight“ (`#08081c`, Text `#ddd6ff`, `#8b80e8`)                       | `#f4f1fc` / `#5b45d1` | `#08081c` / `#8b80e8`  |
| `ember`    | Ember       | Hermes-Dashboard, „Ember“ (`#160800`, Text `#ffd8b0`, `#d97316`)                          | `#fbf1e6` / `#af450a` | `#160800` / `#d97316`  |
| `rose`     | Rosé        | Hermes-Dashboard, „Rosé“ (`#1a0f15`, Text `#ffd4e1`, `#f9a8d4`)                          | `#fff4f7` / `#89023e` | `#1a0f15` / `#f9a8d4`  |
| `wald`     | Wald        | eigene Idee nach den Salbei-Paletten von Coolors (`#84a98c`, `#52796f`, `#354f52`)         | `#f2f5ee` / `#3f665c` | `#1d292c` / `#84a98c`  |

Die Dunkelwerte der Hermes-Themen sind die ihrer Dashboards, die hellen Fassungen sind abgeleitet
(gleiche Farbfamilie, helles Papier). Nicht übernommen sind „Mono“ (ist Graphit),
„Cyberpunk“ (Neongrün auf Schwarz, leuchtet und ist auf Dauer anstrengend) und „Slate“ (fast
dasselbe wie „Kobalt“ in Dunkel); „Hermes Teal (Large)“ ist nur eine größere Schrift. Die
Kennungen `hermes` und `nous` stammen von den früheren Namen und bleiben, damit eine
gespeicherte Wahl weiter gilt.

- **Gewählt** wird unter „Profil → Aussehen → Farbthema“ (`lib/components/PaletteChoice.svelte`,
  eine Liste mit kleiner Vorschau in Hell und Dunkel) und im Menü des Kontos im Admin-Bereich
  (Vorschauen nebeneinander). Das Farbthema liegt im Browser (`localStorage`, `audioarr.palette`)
  und am Konto (`users.palette`, Migration 0041; `PATCH /users/me` mit `palette`, `null` heißt
  Graphit): Es folgt der Person auf jedes Gerät, und das Konto hat das letzte Wort, außer die
  Person wählt in diesem Browser, bevor es antwortet (dieselbe Regel wie für Design und Sprache,
  [einfuehrung.md](einfuehrung.md#am-konto-gemerkt)).
- **Vor dem ersten Bild** setzt das Skript in `app.html` das Farbthema und die Farbe der
  Browserleiste (`theme-color`); der Seite bleibt so jedes Aufblitzen in Graphit erspart. Die
  Tabelle dort (`grounds`) und `PALETTE_COLOURS` in `lib/palettes.ts` halten dieselben Gründe
  wie `layout.css`; `lib/palettes.spec.ts` prüft, dass alle drei übereinstimmen.
- **Flach**, wie der ganze Auftritt: nur einfarbige Flächen, kein Verlauf, kein Leuchten. Ein
  Test lässt jede Farbe ohne `#rrggbb` durchfallen.
- **Lesbar** ist keine Frage des Geschmacks, sondern ein Test (`lib/palettes.spec.ts`): Für jedes
  Thema, hell und dunkel, braucht Text auf allen vier Gründen (`surface`, `surface-raised`,
  `surface-sunken`, `surface-hover`) mindestens 7:1; leiser und blasser Text, Erfolg, Warnung,
  Info und Fehler mindestens 4,5:1; der Akzent mindestens 4,5:1 auf den Gründen und auf
  `accent-soft`, ebenso Schrift auf dem Akzent (`accent-fg`). Die Werte stammen aus den Vorbildern
  und wurden dort angepasst, wo sie diese Grenzen verfehlten (etwa der Ton für blasse Schrift);
  die vier Meldefarben leiten sich aus Graphits ab und bleiben als Farbfamilie erkennbar.
- **Ein neues Thema** braucht: die Kennung in `Palette` (`backend/src/audioarr/core/users.py`)
  und in `palettes` (`lib/palettes.ts`), die zwei Blöcke samt Medienabfrage in `layout.css`
  (hell, dunkel, `prefers-color-scheme: dark`), `PALETTE_COLOURS`, die Tabelle in `app.html`,
  Name und Satz in `de.ts` und `en.ts` (`palette.<id>.name`, `palette.<id>.text`). Die Tests
  melden, was fehlt oder zu blass ist.

### Bewegung

Bewegung in der Request-App antwortet nur auf ein Tippen, einen Klick oder eine Taste; beim
Laden einer Ansicht bewegt sich nichts (außer im Bücherregal), und keine Farbe blendet, weil Daten ankommen. Alle Zeiten
stehen einmal in `MOTION` (`frontend/src/lib/motion.ts`). CSS liest sie als `--motion-…` aus
`routes/layout.css`, Skripte über `transitionOf` und `animationOf`. Der Prototyp hat drei
Kurven: „antworten“ (`cubic-bezier(.2, .8, .2, 1)`) für alles, was auf ein Tippen antwortet oder
hereinkommt, „reisen“ (`cubic-bezier(.65, 0, .35, 1)`) für etwas, das von einem Ort oder einer
Farbe zur nächsten geht, und „gehen“ (`cubic-bezier(.4, 0, 1, 1)`) für etwas, das verschwindet.
Farbwechsel, die der Prototyp dem Browser überlässt, nehmen `ease`; der Grund hinter dem Blatt
und der Kreisel laufen gleichmäßig.

- **Drücken:** Ein Cover und der helle Knopf werden beim Drücken in 120 ms auf 97 % kleiner.
  Unter einer Maus wechselt der helle Knopf seine Farbe in 120 ms, solange er sich drücken lässt.
- **Ein Hörbuch öffnen und schließen:** Das angetippte Cover fliegt in 460 ms auf das große Cover
  des Hörbuchs, das bis zur Landung unsichtbar bleibt. Am Handy fährt das Blatt in 440 ms hoch
  und in 320 ms hinunter, die Fläche dahinter blendet in 260 ms ein und in 240 ms aus. Ab 900 px
  kommt die Seite in 360 ms (sie blendet ein und steigt 18 px), und die Ansicht, aus der sie
  kommt, verschwindet zugleich: wie im Prototyp kommt in 260 ms der Grund über sie. Ein Abbild
  der Ansicht blendet dafür über der Seite aus, die schon jedes Tippen annimmt. Beim Verlassen
  sinkt ein Abbild der Seite in 220 ms um 18 px und blendet über der nächsten Ansicht aus, sein
  Grund in 240 ms. Lädt die Seite mit dem Dokument (ein Link von außen, neu laden), steht sie
  sofort da.
- **Wischen (Handy):** Steht das Blatt oben, folgt es einem Finger nach unten. Wer nach mehr als
  100 px loslässt oder schneller als 0,6 px pro Millisekunde (im Schnitt seit der Berührung),
  schließt es, genau wie mit dem X: Verlauf, Fokus und die 400 ms danach sind dieselben. Sonst
  springt es in 200 ms zurück. Geht der Finger zuerst nach oben, scrollt das Blatt; ein zweiter
  Finger beendet das Wischen, und das Blatt springt zurück. Fährt das Blatt noch hoch oder
  springt es zurück, nimmt es ein Finger, der nach unten geht, dort, wo es gerade steht. Das
  Blatt fährt von dort hinunter, wo der Finger es ließ.
- **Anfragen:** Die Wörter des hellen Knopfs blenden in 140 ms, der Kreisel dreht sich in 700 ms
  einmal (jeder Kreisel der Request-App), das Häkchen von „Angefragt“ zeichnet sich nach 60 ms
  in 360 ms vom kurzen zum langen Strich, und die Farben des Knopfs wechseln in 240 ms. Das
  Häkchen zeichnet sich nur, wenn ein Tippen hier „Angefragt“ bringt („Anfragen“, „Rückgängig“
  nach dem Zurückziehen); ein früher angefragtes Hörbuch zeigt es stehend. Die Schritte darunter halten 200 ms an, dann wächst die Linie zum
  nächsten Schritt in 480 ms, und die Kreise wechseln ihre Farben in 240 ms.
- **Zu „Meine Hörbücher“:** Wer ein Hörbuch schließt, das er gerade angefragt hat, sieht dessen
  großes Cover in 720 ms in einem Bogen zum Symbol von „Meine Hörbücher“ fliegen (unten in der
  Leiste, ab 900 px in der Seitenleiste). Unterwegs wird es 28 px groß und blasst auf 20 % ab.
  Beim Landen pulsiert das Symbol einmal (360 ms, bis 125 %); so antwortet es auch, wenn man in
  der Geschichte „Seit deinem letzten Besuch“ ein Angebot anfragt. „Rückgängig“ im Toast hält
  den Flug sofort an, ohne Pulsieren; nach einem Zurückziehen fliegt nichts.
- **Toast:** kommt in 360 ms und geht in 240 ms.
- **Kleines:** Der Pfeil einer Aufklappliste dreht sich in 200 ms. Ein Kreis des Rückblicks nimmt
  die Farbe „gesehen“ in 240 ms an. Die Karte des Vorschlags auf „Entdecken“ wechselt ihre Farbe
  in 600 ms, aber nur, wenn man einen anderen Vorschlag wählt. Der Schalter für
  Push-Nachrichten im Profil springt um, ohne zu gleiten, wie die Auswahlen daneben.
- **Seit deinem letzten Besuch:** Die Geschichte öffnet in 320 ms, ihr Inhalt steigt beim Öffnen,
  nach einem Blättern und nach einer Antwort in 420 ms auf, ihr Grund wechselt die Farbe in
  420 ms, und ihre Balken füllen sich in 5 Sekunden, der der Zusammenfassung in 6
  ([oben](#seit-deinem-letzten-besuch)).
- **Einführung:** Die nächste Karte steigt in 360 ms auf (sie blendet ein, steigt 12 px und
  wächst von 97 %), nach „Zurück“ fächern sich die Cover über der ersten Karte in 600 ms wieder
  auf, und die Punkte darunter wandern in 240 ms. Beim Öffnen bewegt sich nichts. Die Tipps
  erscheinen und gehen ohne Bewegung ([einfuehrung.md](einfuehrung.md#tipps)).
- **Bücherregal:** Ein angetipptes Buch dreht sich in 520 ms mit dem Cover nach vorn, ein Nachbar
  dreht sich zugleich zurück. Unter der Maus und mit der Tab-Taste dreht sich ein Buch nur ein
  Stück, sein Cover schaut hervor. Als einzige Ansicht bewegt sich das Regal auch beim Laden: Die
  Bücher setzen sich nacheinander aufs Brett (je 360 ms).
- **Design wechseln:** Zwischen „Dunkel“ und „Hell“ blendet nichts, auch nicht, wenn das Gerät
  unter „Wie mein Gerät“ selbst wechselt. Für zwei Bilder trägt das Wurzelelement die Klasse
  `theming`, die unter `/app` jeden Übergang anhält (`lib/theme.svelte.ts`).

**Bewegung hält niemanden auf.** Ein fliegendes Cover ist eine Kopie, die keinen Finger annimmt
(`pointer-events: none`) und verschwindet, wenn sie landet oder abgebrochen wird. Sie zieht wie im
Prototyp über Blatt und Toast hinweg; „Rückgängig“ darunter wirkt trotzdem. Fokus und
Verlauf warten nie auf sie, und ein Tippen während eines Flugs wirkt sofort. Die einzige Sperre
bleibt die von 400 ms nach dem Öffnen und Schließen eines Hörbuchs (`tapShield`).

**Weniger Bewegung** (`prefers-reduced-motion`): Unter `/app` hält eine Regel in `layout.css`
jeden Übergang und jede Animation in CSS an. Skripte fragen `lib/motion.ts` in dem Moment, in
dem eine Bewegung beginnen würde, und bekommen 0 ms. Dann fliegt kein Cover, nichts pulsiert,
Blatt und Seite stehen sofort da, und die Schritte halten nicht an. Beim Wischen folgt das Blatt
weiter dem Finger, weil der Finger es bewegt, und steht nach dem Loslassen sofort an seinem Platz
oder ist zu. Das Häkchen von „Angefragt“ steht da, ohne sich zu zeichnen. Die Geschichte steht
sofort da, und jede Karte wartet, bis die Person weiterblättert. Die Karten der Einführung
wechseln, ohne zu steigen, und die Cover stehen aufgefächert da.

Gewählte Lösungen:

- Ab 900 px wechselt die Seite ohne View Transitions. Eine laufende View Transition schluckt
  jeden Klick, auch mit `pointer-events: none`, und das große Cover ist am Ende der Navigation
  noch nicht gezeichnet. Stattdessen fliegt dasselbe Cover wie am Handy, und ein Abbild der Seite
  blendet aus.
- Das Cover fliegt an jedem Ort mit einem Cover: auch ab 900 px in die Seite und im Blatt, wenn
  ein ähnlicher Titel dasselbe Blatt füllt. Zu „Meine Hörbücher“ fliegt es auch, wenn man am
  Handy die Seite eines Hörbuchs verlässt, nicht nur das Blatt.
- Das fliegende Cover wartet auf seinem Platz bis zu 500 ms auf das Bild des großen Covers. Es
  folgt dem Platz einmal, wenn die Daten des Hörbuchs ihn verschieben.
- Die Karte des Vorschlags hat kein „Nächster Vorschlag“ und keine Punkte, weil sie eine Auswahl
  darunter hat. Nur ihr Farbwechsel folgt dem Prototyp.
- Das Häkchen zeichnet sich nur nach einem Tippen hier, nicht beim Öffnen oder Laden eines
  früher angefragten Hörbuchs und nicht nach einem Live-Ereignis. Mit weniger Bewegung bleibt es
  sichtbar; im Prototyp bleibt es dann unsichtbar.
- Ab 900 px blendet beim Öffnen einer Seite ein Abbild der Ansicht über ihr aus, statt dass ein
  Grund über der Ansicht einblendet. Es sieht gleich aus, und die Seite darunter nimmt sofort
  jedes Tippen an.
- Der helle Knopf wechselt seine Farben in 240 ms, unter einer Maus in 120 ms.
- `theming` wirkt nur unter `/app`, damit der Admin-Bereich bleibt, wie er war.
- Die Kreise der Schritte wechseln ihre Farbe weich nur nach einem Tippen, nicht bei einer
  Änderung über die Live-Ereignisse.
- Nimmt ein Finger das Blatt, während es noch hochfährt oder zurückspringt, endet diese Bewegung
  dort, wo das Blatt steht. Ob es schließt, entscheidet der Weg des Fingers, nicht die Stelle, an
  der er es nahm. Ein zweiter Finger lässt es zurückspringen; im Prototyp springt es sofort.
- Der Schalter für Push-Nachrichten gleitet nicht: Der Prototyp hat keinen Schalter, seine
  Auswahlen im Profil springen um.
- Ohne geladenes Bild des Covers fliegt nichts zu „Meine Hörbücher“; das Symbol pulsiert nur.
- Wer ein Hörbuch schließt, während „Anfragen“ noch läuft, sieht keinen Flug, denn erst die
  Antwort des Servers macht daraus eine Anfrage. Der Prototyp fliegt, weil er sofort anfragt.

### Stand in Worten

Die Request-App sagt den Stand einer Anfrage in einem Wort mit einem Punkt davor, nie nur mit
einer Farbe oder einem Symbol (`lib/portal/state.ts`, `lib/portal/StateWord.svelte`). Cover
zeigen das Wort unter dem Titel, „Früher“ in „Meine Hörbücher“ neben dem Titel, die Seite einer
Anfrage einmal oben; „Unterwegs“ sagt den Schritt („Schritt 3 von 4: Wird besorgt“). Ein Hörbuch sagt es mit seinem hellen Knopf und den vier Schritten: „Angefragt“ für die
eigene Anfrage, das Wort selbst bei der Anfrage eines anderen und bei einem bereiten Buch ohne
Link nach Audiobookshelf ([Ein Hörbuch](#ein-hörbuch)).

| Wort | Punkt | Wann |
| --- | --- | --- |
| Wartet auf Freigabe | blau | Ein Admin muss die Anfrage noch freigeben. |
| Wird besorgt | blau | AudioARR sucht, lädt, importiert oder wandelt um. Muss ein Admin eingreifen oder schlug etwas fehl, steht dabei „Ein Admin schaut sich das an.“ Wartet der Download, steht dabei, worauf: „wartet in der Warteschlange“, „ist pausiert“ oder „Gefunden, der Download startet später“ (Tagesgrenze, Seed-Schutz, Download-Programm nicht erreichbar). |
| Noch nicht gefunden | blau | Nichts Passendes gefunden, dazu „Wir suchen jeden Tag weiter, du musst nichts tun.“ Auch eine Serie, deren offene Bände alle nichts gefunden haben. |
| Erscheint am … | blau | Ein angekündigtes Buch wartet auf seinen Tag; die Anfrage sucht ab dann. |
| Bereit zum Hören | grün | In der Bibliothek, mit „Jetzt hören“ (öffnet Audiobookshelf). Auch während Audiobookshelf noch eine M4B daraus macht; „Jetzt hören“ kommt dann, sobald die Bibliothek das Buch verlinkt. |
| In der Bibliothek | grün | Das Buch ist da, aber das eigene Konto in Audiobookshelf zeigt es nicht, solange [jede Person nur ihre Bücher sieht](bibliothek.md#jede-person-sieht-nur-ihre-bücher) (`locked`). Kein Link nach Audiobookshelf; das Hörbuch bietet „Freischalten“ an, danach heißt es „Bereit zum Hören“. |
| Frage an dich | gelb | Eine Frage wartet auf die Person: `asks_you` an einem Treffer, die offene `question` einer Anfrage oder eines ihrer Bände (`wishAsks` in `state.ts`). Das Wort liegt über jedem Stand außer „Bereit zum Hören“ und „Nicht mehr angefragt“, auch über „Geht gerade nicht“, solange dessen Frage offen ist (dann ohne Schritt). |
| Geht gerade nicht | grau | Abgelehnt, und die Frage „Geht gerade nicht“ ist beantwortet, oder eine alte Ablehnung von vor den Rückfragen. Ohne den Grund des Admins und nie mit seinem Namen; die Seite einer Anfrage hat dazu „Okay“. Ein Hörbuch zeigt nur offene Anfragen und bietet danach wieder „Anfragen“ und „Für später merken“ an. |
| Nicht mehr angefragt | grau | Zurückgezogen oder von einem Admin abgebrochen; die Daten sagen nicht, wer. |

- Rot gibt es in der Request-App nicht: Probleme sind Sache der Admins.
- Jede Stelle (Cover, Weiterhören, Kalender, Lücken, Hörbuch, Meine Hörbücher) fragt dieselbe
  Funktion `portalState` mit dem, was sie weiß, auch dem Erscheinungstag; dasselbe Buch hat
  darum überall dasselbe Wort. Was dieser Tab gerade auf einem Hörbuch erfahren hat
  (`knownWishes`), geht dem vor, was eine Reihe vorher geladen hat. Wo das Wort schon
  „Erscheint am …“ sagt, steht der Tag nicht noch einmal daneben.
- Die Schritte heißen „Du fragst an“, „Ein Admin gibt frei“, „AudioARR besorgt es“ und „Du
  hörst es“ (`lib/portal/StepWords.svelte`, auf dem Hörbuch `lib/book/Journey.svelte`).
- Feste Wörter: anfragen, merken, folgen (Serien und Autoren). „Wunsch“ und „wünschen“ bleiben
  im Admin-Bereich. Statt „Ausgabe“ steht „Lesung“ oder „Fassung“; die Art „Lesung“ fällt weg,
  nur ein Hörspiel sagt, dass es eins ist. Neue Texte der Request-App stehen in
  `lib/i18n/messages/portal.de.ts` und `portal.en.ts`.
- Der Admin-Bereich behält seine Stufen und Abzeichen ([unten](#stand-einer-anfrage-ap-190)).
- Über den Prototyp hinaus entschieden (diese Punkte stehen dort nicht): „Nicht mehr angefragt“ für zurückgezogene und abgebrochene Anfragen, weil die
  Daten nicht sagen, wer es war; „War schon angefragt“ für Listen-Einträge in der Request-App;
  Dunkel als Vorgabe nur unter `/app`; in Problem-Meldungen sehen nur Admins Namen
  ([meldungen.md](meldungen.md)).

## Sprachkennzeichnung

Die Sprache steht überall als Kürzel vor dem Titel (`lib/components/LanguageBadge.svelte`):
Suchtreffer, Serien in der Suche, Serienansicht, Wunschliste und Wunsch-Seite, Releases, Bücher,
Serien, Autoren, Lücken und nicht zugeordnete Ordner der Bibliothek.

| Kürzel | Bedeutung |
| --- | --- |
| **DE** / **EN** (gefüllt) | Sprache bekannt |
| **EN** (gelb umrandet) | Weicht von der erwarteten Sprache ab: ein Release in anderer Sprache als der Wunsch, ein Audible-Treffer in anderer Sprache als der Ordner |
| **?** (gestrichelt) | Sprache unbekannt, etwa wenn der Release-Name keine verrät |

Der ausgeschriebene Name steht im Tooltip und für Bildschirmleser.

## Stand einer Anfrage (AP-190)

Jeder Wunsch bringt in `progress` mit, wo er steht, in Stufen, die auch Nicht-Admins verstehen
(`backend/src/audioarr/core/progress.py`, im Admin-Bereich `lib/wishes/RequestProgress.svelte`).
Die Request-App macht daraus ihre eigenen Wörter ([Stand in Worten](#stand-in-worten)):

| Stufe | Wann | Dazu |
| --- | --- | --- |
| Wartet auf Freigabe | Wunsch eines Portal-Nutzers, noch nicht freigegeben | |
| Wird gesucht | wartet, sucht oder hat noch nichts gefunden | „Noch kein passendes Release gefunden. Nächste Suche in 4 Stunden.“ (Suchabstand aus den Einstellungen, Upgrades wöchentlich); „Erscheint am …“ bei angekündigten Büchern |
| Lädt | Download läuft | Prozent und Restzeit aus qBittorrent; „kommt gerade nicht voran“ nach 30 Minuten ohne Fortschritt |
| Wird importiert | Import und Prüfung in Audiobookshelf | |
| M4B wird erstellt | nur während der Encoder von Audiobookshelf läuft (und die Prüfung danach), mit Prozent | Wartet die Umwandlung auf das Ende des Seedens oder auf die Prüfung der Kapitel, ist das Buch schon verfügbar |
| Verfügbar | Wunsch erfüllt | Knopf „In Audiobookshelf öffnen“ ([bibliothek.md](bibliothek.md#links-in-audiobookshelf-ap-191)) |
| Abgelehnt, Abgebrochen | Ende | |

- Probleme behalten die Stufe, in der sie passiert sind, und bekommen einen Satz: „Ein Admin
  schaut sich das an.“ (Eingriff nötig) oder „Das hat nicht geklappt. Ein Admin schaut sich das
  an.“ (fehlgeschlagen).
- **Serienwünsche**: „5 von 12 Bänden verfügbar, 2 im Download, 1 mit Problem“ und jeder Band
  einzeln mit seiner Stufe. Die Stufe der Serie ist die der Arbeit, die am weitesten ist
  (Laden vor Umwandeln vor Importieren vor Suchen). Der Link führt zur Serie in Audiobookshelf.
- Zu sehen in der Wunschliste (Stufe, Balken, Prozent, Restzeit, Satz), auf der Wunsch-Seite
  zusätzlich als Schritte und als Balken auf dem Cover.
- Portal-Nutzer sehen statt des Status von AudioARR nur den Stand in Worten, nie Release-Namen,
  Indexer, Tracker oder Pfade. Admins sehen beides.
- Aktuell bleibt alles über die Live-Ereignisse (bei jedem neuen Eintrag im Verlauf zum Wunsch)
  und das Neuladen alle 10 Sekunden, solange AudioARR am Wunsch arbeitet; Prozent und Restzeit
  stehen nicht im Verlauf.
- Ein Treffer der Suche, der schon in Audiobookshelf liegt, zeigt „In der Bibliothek“ und den
  Knopf „In Audiobookshelf öffnen“. Serien- und Autorenseiten der Bibliothek haben ihn oben
  rechts. Zeigt das eigene Audiobookshelf-Konto das Buch nicht (`locked`,
  [Jede Person sieht nur ihre Bücher](bibliothek.md#jede-person-sieht-nur-ihre-bücher)), fehlt
  der Knopf, auch an den Anfragen anderer und an Meldungen.

## Ein Wunsch (`/wishes/{id}`)

- Status mit der Meldung des Backends und nur den Knöpfen aus `actions`. „Abbrechen“ fragt
  einmal nach. „Entscheiden“ (`decide`) gibt es nur in der Liste; auf der Seite des Wunschs
  steht die Entscheidung gleich darunter.
- **Entscheidung nötig** (`#decision`, Buchwünsche im Stand „Eingriff nötig“): eine Karte
  direkt unter dem Wunsch, damit man auf einen Blick entscheiden kann (`lib/imports/ImportDecision.svelte`,
  Zahlen aus `GET /api/v1/imports/{id}/review`). Von oben nach unten: *Warum der Import
  angehalten hat* (jedes Problem mit „Lässt sich bestätigen“ oder „Muss behoben werden“ und
  seinen Zahlen), *Katalog und Download im Vergleich* (Laufzeit mit Abweichung in Prozent,
  Sprache, Titel laut Tags, Sprecher, Fassung, Dateien mit Format, Größe und Bitrate), das
  *geladene Release* (Indexer, Größe, Seeder, Stand und Seedzeit), Quelle und Zielordner. Darunter
  die Wege, jeder mit einem Satz dazu: **Trotzdem importieren** (bestätigt alle bestätigbaren
  Probleme; gibt es unbestätigbare, bleibt „Import erneut versuchen“), **Anderes Release
  wählen** (springt zu den Treffern) und **Anderen Ordner importieren** (klappt das Feld auf).
  Ohne wartenden Import (zum Beispiel ein Fehler in qBittorrent) zeigt die Karte die Meldung
  und die beiden letzten Wege. Die Liste aller Importe unter „Aktivität“ führt per „Entscheiden“
  hierher, statt selbst Häkchen anzubieten.
- **Treffer** (Buchwünsche): gespeicherte Suchergebnisse, „Jetzt suchen“ fragt Prowlarr, auf
  Wunsch mit eigenen Suchbegriffen. Pro Treffer Bewertung, Sicherheit der Zuordnung,
  Ablehnungsgründe und aufklappbar die Punkte. Abgelehnte Treffer sind zunächst ausgeblendet und
  lassen sich nach Rückfrage trotzdem laden. Während eines Downloads gibt es weder Suche noch
  Auswahl. „Sperren“ (mit Rückfrage) setzt einen Treffer auf die Sperrliste
  (`POST /api/v1/blocklist`), gesperrte Treffer tragen das Abzeichen „Gesperrt“. Liegt der
  Download des Wunschs schon fertig da (der Import wartet auf eine Entscheidung), hat sein Treffer
  keinen Knopf „Herunterladen“, sondern sagt, dass er bereitliegt; jeder andere Treffer heißt
  „Stattdessen laden“ und fragt vorher nach, ob der geladene Download ersetzt werden soll
  (`POST /api/v1/releases/{id}/grab` mit `replace`, siehe [downloads.md](downloads.md)).
- **Sperrliste** des Wunschs, sobald etwas gesperrt ist: Grund, wer und wann, „Entsperren“
  (`DELETE /api/v1/blocklist/{id}`). Danach lädt die Trefferliste ihre Ablehnungen neu.
- Serienwünsche zeigen statt der Treffer ihre Bände mit eigenen Knöpfen.
- **Importe** (Buchwünsche, `#imports`): die übrigen Importe des Wunschs als Karten (siehe
  unten; was auf eine Entscheidung wartet, steht oben in der Karte „Entscheidung nötig“) und
  „Ordner importieren“: ein Ordner oder eine Datei unterhalb des Download-Ordners von
  qBittorrent, so wie AudioARR den Pfad sieht, wird als dieses Buch importiert
  (`POST /api/v1/imports` mit `wish_id`). Das Feld ist mit der Quelle des letzten Imports
  vorbelegt. Geht nur, solange der Wunsch offen ist und kein Import läuft.
- **M4B** (Buchwünsche, `#m4b`): die Umwandlungen des Buchs mit Zustand, Modus (ohne
  Neukodierung oder AAC mit Bitrate), Mängeln aus der Prüfung und Schritten. Knöpfe:
  „Abbrechen“, „Erneut umwandeln“ (bei Übersprungenem mit „Neu kodieren erlauben“), „Jetzt
  umwandeln“ für eine wartende. „Kapitel“ klappt die Kapitel mit Zeit und Namen auf; die Namen
  sind änderbar außer während der Umwandlung. Wartet die Umwandlung auf die Prüfung der Kapitel,
  ist die Liste offen und „Bestätigen und umwandeln“ lässt sie weiterlaufen. Mit eingerichteter
  KI schlägt „Namen vorschlagen“ Namen für nichtssagende Kapitel vor und trägt sie auf Wunsch in
  die Felder ein, ohne zu speichern ([ki.md](ki.md#kapitelnamen-ap-102)). Ist der Wunsch
  erfüllt und gibt es noch keine Umwandlung, startet „In eine M4B umwandeln“ eine sofort. Neu
  geladen wird alle 15 Sekunden, solange eine läuft. Siehe [m4b.md](m4b.md).
- **Rückfragen** (für Admins und wer alle Wünsche sieht), sobald es zum Wunsch oder einem
  seiner Bände eine gibt (`GET /api/v1/questions?wish_id=…&state=all`), die neueste oben: Stand
  (Offen, Beantwortet, Zurückgezogen, Erledigt), Grund, bei einem Band dessen Titel, die Frage
  so, wie die Person sie liest, wer gefragt hat und wann, „Erinnert“, dann die Antwort mit
  ihrer Zeit oder „Noch keine Antwort“. Bei einer offenen Frage ändert „Worte ändern“ den Text
  (leer: AudioARR formuliert die Frage; eine Frage in eigenen Worten braucht Text), und
  „Zurückziehen“ nimmt sie zurück, bei „Geht gerade nicht“ mit dem Zusatz, dass der Wunsch
  wieder auf Freigabe wartet (nur mit `manage_requests`).
- Darunter Downloads und Verlauf des Wunschs.
- Ist der Buchwunsch erfüllt, steht unter dem Status **„Problem melden“** (Grund und Text) und
  darüber offene Meldungen zum Buch ([meldungen.md](meldungen.md)).
- Wartet der Wunsch auf eine Freigabe, gibt es weder Suche noch Auswahl noch Import, erst
  „Freigeben“. Davor zeigt „Vor der Freigabe ändern“ Ausgabe, Qualitätsprofil und eine Suche nach
  dem Buch in einer anderen Sprache oder Ausgabe (AP-181).

## Problem-Meldungen (`/reports`, Admins und wer Probleme verwalten darf)

Alle Meldungen mit Filter offen, erledigt, alle und „Nur meine“; eine Meldung unter
`/reports/{id}` mit Unterhaltung, „Erledigt“, „Wieder öffnen“ und „Neu suchen“ (mit
Rückfrage). Die Navigation zeigt „Meldungen“ Admins und allen mit dem Recht `manage_issues`.
Nutzer finden ihre eigenen unter `/app/reports`, verlinkt im Profil („Meine Meldungen“).
Siehe [meldungen.md](meldungen.md).

## Listen (`/lists`, nur Admins)

Alle verbundenen Listen aus Goodreads, Hardcover und Audible mit Person, Stand des Abgleichs und
Zählern.
„Liste verbinden“ öffnet das Formular (Quelle, Person, Link oder Token, was mit neuen Büchern
geschieht, Sprache, Qualitätsprofil, Abstand, „Prüfen“). Eine Liste unter `/lists/{id}`: Stand,
„Jetzt abgleichen“, Bearbeiten, Trennen, beim Goodreads-Export das Hochladen der Datei, beim
Audible-Merkzettel die Anmeldung bei Amazon in zwei Schritten (`lib/lists/AudibleConnect.svelte`), darunter
die Einträge mit Filter nach Zustand. Unklare Einträge zeigen die Vorschläge von Audible mit „Das
ist es“, dazu „Andere ASIN“, „Erneut suchen“ und „Ignorieren“. Solange ein Abgleich läuft, lädt
die Seite alle 4 Sekunden neu. Siehe [listen.md](listen.md).

## Statistik (`/stats`, nur Admins)

Speicher, Bibliothek, Anfragen pro Person, Downloads und Hörzeit aus Audiobookshelf. Siehe
[statistik.md](statistik.md).

## Aktivität (`/activity`)

- Downloads, wie AudioARR sie zuletzt in qBittorrent gesehen hat, mit Fortschritt, Ratio und
  Seed-Zeit gegen die Mindest-Seedzeit. „Auch entfernte zeigen“ nimmt fertig aufgeräumte dazu.
- Importe: alle, die eine Entscheidung brauchen, dann die zehn neuesten.
- Sperrliste: die 50 neuesten Sperren mit Buch, Grund und „Entsperren“.
- Verlauf, neueste zuerst, nach Art filterbar (Wünsche, Auswahl von Treffern, Downloads,
  Importe, Bibliothek), ältere Einträge seitenweise.
- Neu geladen wird alle 10 Sekunden, solange ein Download oder Import läuft, sonst alle 30
  Sekunden.
- Jeder neue Eintrag im Verlauf lädt die Seite zusätzlich sofort neu
  ([Live-Aktualisierung](#live-aktualisierung)).

„Vorhandene Downloads übernehmen“ (bei **Importe**) führt zur Seite `/activity/existing`: was im
Download-Ordner liegt, mit Pfad zum Anklicken, Namensfilter und „Öffnen“ für Ordner mit
Unterordnern. Pro Eintrag „Als Wunsch … importieren“, wenn ein offener Wunsch passt, und „Buch
bei Audible suchen“ wie bei den Ordnern ohne Buch. Der gewählte Ordner steht in der Adresse
(`?path=`). Einzelheiten in [downloads.md](downloads.md#vorhandene-downloads-übernehmen-ap-056).

### Eine Import-Karte

- Name der Quelle, Status, Quelle und Ziel in der Bibliothek.
- **Lässt sich nicht bestätigen**: Probleme, die erst behoben werden müssen (Katalog, Dateien
  oder Einstellungen). Danach „Erneut ausführen“.
- **Trotzdem importieren, wenn du bestätigst**: bestätigbare Probleme, je Art ein Häkchen.
  „Bestätigen und importieren“ schickt die Arten als `accept` an
  `POST /api/v1/imports/{id}/run`. Bestätigtes bleibt für diesen Import bestätigt.
- Hinweise (zum Beispiel kein Cover) halten den Import nicht auf.
- Aufklappbar die Schritte mit Zeit und Meldung.
- „Erneut ausführen“ gibt es bei „Entscheidung nötig“, „Fehlgeschlagen“ und „Abgebrochen“.

Probleme, Hinweise und Schritte übersetzt die Oberfläche nach ihrem Code; unbekannte Codes
zeigen den Text des Backends.

Meldungen des Backends (Status, Ablehnungsgründe, Verlauf) sind deutscher Klartext und
erscheinen auch in der englischen Oberfläche so.

## Live-Aktualisierung

Neue Einträge im Verlauf schickt der Server sofort an offene Seiten, als Server-Sent Events
unter `GET /api/v1/events`. Die Seiten laden dann neu, was sie zeigen:

| Seite | lädt neu bei |
| --- | --- |
| Aktivität | jedem Eintrag (Downloads, Importe, Sperrliste, erste Seite des Verlaufs) |
| Wünsche | Einträgen zu Wünschen, Treffern, Downloads und Importen (Liste und Zahlen der Reiter) |
| Ein Wunsch | Einträgen zu diesem Wunsch oder einem seiner Bände |

- Ein Browser-Tab hat höchstens eine Verbindung (`frontend/src/lib/live.ts`). Sie ist offen,
  solange eine Seite zuhört, und bricht sie ab, verbindet der Browser nach 3 Sekunden neu.
  Mit `Last-Event-ID` schickt der Server dann nach, was fehlt. Fehlen mehr als 200 Einträge,
  kommt `event: reset` und die Seiten laden alles neu.
- Mehrere Einträge kurz nacheinander lösen ein Neuladen aus (300 ms).
- Der Server liest den Verlauf jede Sekunde einmal für alle Verbindungen
  (`backend/src/audioarr/core/live.py`), nicht pro Verbindung. Alle 15 Sekunden kommt ein
  Kommentar (`: ping`), damit Proxys die Verbindung nicht schließen.
- Admins bekommen den ganzen Eintrag, Portal-Nutzer nur Einträge eigener Wünsche und davon
  nur Nummer, Zeit, Art und Wunsch.
- Download-Fortschritt steht nicht im Verlauf, dafür bleibt das Neuladen alle 10 oder 30
  Sekunden.
- Hinter einem Reverse Proxy muss die Antwort ungepuffert durchgehen. Der Server setzt dafür
  `X-Accel-Buffering: no` (nginx, Nginx Proxy Manager); Traefik und Caddy reichen
  `text/event-stream` ohnehin sofort durch.

Ein Ereignis sieht so aus:

```text
id: 812
event: history
data: {"id": 812, "occurred_at": "2026-11-18T17:30:00Z", "event_type": "import.completed", "wish_id": 41, ...}
```

