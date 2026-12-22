# Entdecken

Die Startseite der Request-App (`/app`, der Tab „Entdecken“): oben „Was möchtest du hören?“ mit
dem Suchfeld ([Suche auf „Entdecken“](#suche-auf-entdecken)), darunter die Kreise „Seit deinem
letzten Besuch“ ([unten](#seit-deinem-letzten-besuch)) und Reihen mit Covern wie bei Seerr; dazu die Suche nach Serien, Autoren und Sprechern (`/app/search`) und Seiten für ein Buch,
eine Serie, einen Autor und einen Sprecher. Jedes Cover öffnet sein Hörbuch, am Handy als Blatt über der Ansicht, ab 900 px
als Seite; angefragt und gemerkt wird dort ([Das Hörbuch](#das-hörbuch)). Unter dem Cover steht
in einem Wort, wie weit es ist, bei einem laufenden Download mit Fortschrittsbalken
([oberflaeche.md](oberflaeche.md#stand-in-worten)).

Arbeitspakete: AP-170 (Startseite), AP-171 (Detailseiten, Anfrage-Dialog, Serie komplett
anfragen), AP-176 (Sprache und Sprecher filtern, Lieblingssprecher), AP-172 (mobil und als App
installierbar), AP-175 (Reihen aus den eigenen Anfragen und dem Hörverlauf in Audiobookshelf),
UP-27 mit AP-270 bis AP-274 (Vorschläge der KI, [unten](#für-dich-von-der-ki-up-27)).

## Woher die Bücher kommen

Alles, was nicht in AudioARR liegt, kommt aus dem Katalog von Audible, ohne Token:

| Was                    | Anfrage an Audible                                                           |
| ---------------------- | ---------------------------------------------------------------------------- |
| Bestseller             | `products_sort_by=BestSellers`, vier Seiten zu 50, sechs Stunden im Speicher |
| Bücher eines Sprechers | `narrator=<Name>`, neueste zuerst                                            |
| Ähnliche Titel         | `/catalog/products/{asin}/sims?similarity_type=RawSimilarities`              |
| Bücher eines Autors    | `author=<Name>`, neueste zuerst, alle Seiten zu 50 (siehe unten)             |
| Ausgaben eines Buchs   | Suche nach Titel und erstem Autor, gleiche Sprache                           |

`products_sort_by=-ReleaseDate` taugt nicht für „Neuerscheinungen“: Es liefert zuerst
Vorbestellungen, quer durch alles, was Audible je veröffentlicht. Neuerscheinungen und
„Demnächst“ kommen deshalb aus den Bestsellern, nach dem Erscheinungsdatum gefiltert.

**Alle Bücher eines Autors.** Ein Marktplatz von Audible verkauft jede Sprache, und die Liste
zu einem Autorennamen lässt sich nicht nach Sprache filtern: Von 235 Einträgen zu Brandon
Sanderson bei audible.de sind 42 deutsch, verteilt über alle fünf Seiten, unter den neuesten 50
nur sieben. Die Autorenseite und die Suche nach Autoren lesen deshalb die ganze Liste
(`author_catalog`): die erste Seite nennt die Zahl der Einträge (`total_results`), die übrigen
Seiten kommen nebeneinander, so schnell das Limit von drei Anfragen pro Sekunde es erlaubt. Jede
Seite bleibt eine Stunde im Speicher; der Klick von der Suche auf die Autorenseite kostet so
keine weitere Anfrage, und nach einem Fehler wird nur die fehlende Seite neu geholt. Die
Autorenseite liest höchstens 1000 Einträge (20 Seiten), die Suche 500. Führt Audible mehr, sind
es die neuesten, und die Seite sagt das dazu (`complete: false`). Eine Seite ist nicht die
letzte, nur weil sie weniger als 50 Einträge hat: Audible lässt einzelne weg. Die Überwachung von
Autoren und die Reihe „Mehr von …“ sehen weiter nur die neuesten 50 Einträge (`author_works`).

Auf der Autorenseite steht jedes Buch einmal: Von mehreren Produktionen (neue Lesung, gekürzte
Fassung, Hörspiel) bleibt die beste, erst die mit Serie, dann ungekürzte Lesungen, Hörspiele,
gekürzte, bei Gleichstand die längere. Dasselbe Buch heißt hier: gleicher Titel (Zusätze in
Klammern zählen nicht, was nach einem Doppelpunkt steht schon) und nicht zwei Bände derselben
Serie. Die anderen Produktionen stehen auf dem Hörbuch unter „Andere Lesungen“. Die Suche
zählt die Bücher eines Autors genauso („Hörbücher: 40“); konnte sie die Liste nicht ganz
lesen, steht dort „Titel in den Treffern“, wie bei den Sprechern.

Fällt Audible aus, zeigt die betroffene Reihe einen Fehler, die anderen laden weiter. Die Suche
von Audiobookshelf springt nur für die Suche ein ([architektur.md](architektur.md)), Reihen kann
sie nicht füllen.

## Suche auf „Entdecken“

Oben auf „Entdecken“ steht „Was möchtest du hören?“ in Newsreader (ab 900 px höchstens 14 Zeichen
breit, Fokusziel der Seite), rechts daneben der Sprachschalter, darunter das Suchfeld
(`lib/discover/SearchField.svelte`): Das ganze Feld ist ein Etikett mit Lupe und dem Platzhalter
„Titel, Autor oder Sprecher“, für Bildschirmleser „Hörbücher suchen“, 52 px hoch, ab 900 px 56 px
und höchstens 620 px breit, mit einem Fokusring um das ganze Feld. Steht etwas darin, löscht es
das X „Suche löschen“ (44 × 44 px), und der Fokus bleibt im Feld. Enter schließt nur die
Tastatur des Handys.

- **Treffer:** Ab zwei Zeichen (ohne Leerzeichen am Rand, nach 250 ms Pause) treten die Treffer an
  die Stelle des Vorschlags und der Reihen (`lib/discover/SearchResults.svelte`): „{n} Treffer“
  über denselben Covern mit demselben Stand in Worten wie in den Reihen, umbrechend. Gesucht wird
  mit der Buchsuche des Katalogs (`GET /catalog/search`) in der Sprache des Schalters. Darunter
  steht leise „Auch suchen nach: Serien · Autorinnen und Autoren · Sprecherinnen und Sprecher“,
  Links auf `/app/search` mit derselben Suche und Sprache. Unter zwei Zeichen kommen die Reihen
  sofort zurück, so wie sie waren.
- **Nichts gefunden:** „Zu „{Suchtext}“ haben wir nichts gefunden.“, der umrandete Knopf „Zurück
  zu „Entdecken““ und leise drei Tipps: „Prüf die Schreibweise.“, „Such nur nach dem Namen der
  Autorin oder des Autors.“, „Viele Bücher heißen auf Englisch anders.“ „Zurück“ leert das Feld,
  schließt die Suche, scrollt nach oben und setzt den Fokus auf die Überschrift; ein zweites Tippen
  in den ersten 400 ms trifft nichts darunter (`tapShield` in `lib/book/shield.ts`, derselbe Schutz
  wie beim Blatt eines Hörbuchs).
- **„Meintest du „{Vorschlag}“?“:** Kennt der Katalog einen Titel, eine Autorin oder eine Serie
  nah an der Suche (`GET /catalog/suggest`, `lib/discover/suggestions.ts`), steht dieser helle
  Knopf vor dem umrandeten „Zurück“ (am Handy darüber, ab 900 px in derselben Reihe). Gefragt
  wird einmal je Suche, solange der Tab offen ist (höchstens 50 Suchen bleiben gemerkt); eine
  Antwort, die erst kommt, wenn eine andere Suche dasteht, zeigt nichts, ein Fehler auch nicht,
  und dieselbe Suche fragt dann beim nächsten Mal neu. Ist der Vorschlag die Suche selbst oder
  kürzer als zwei Zeichen, fehlt der Knopf. Da er erst mit der Antwort kommt und „Zurück“ dann
  weiterrückt, zählt ein Tippen auf ihn in den ersten 400 ms nicht (es galt „Zurück“); die
  Tastatur zählt immer. Ein Tippen sucht nach dem Vorschlag, als wäre er getippt: Er steht im
  Feld, ersetzt den einen Eintrag der Suche im Verlauf (die Zurück-Taste schließt weiter die ganze
  Suche), und der Fokus geht auf die Überschrift der Treffer, bei einem Fehler auf „Noch einmal
  versuchen“, außer die Person hat ihn inzwischen woandershin gesetzt. Bildschirmleser hören zur
  Suche ohne Treffer weiter nur „Nichts gefunden“; der Knopf kommt still dazu. Nach dem Tippen
  sagt die Überschrift mit dem Fokus, was die Suche fand („1 Treffer“), und die Live-Region
  schweigt zu dieser Suche, damit es nicht zweimal kommt.
- **Laden und Fehler:** Während eine neue Suche lädt, bleiben die Treffer der vorigen stehen
  (`aria-busy`). Ein Fehler sagt einen Satz, ohne Verbindung den dazu, mit „Noch einmal
  versuchen“. Bildschirmleser hören 500 ms nach den Treffern „{n} Treffer“, „1 Treffer“ oder
  „Nichts gefunden“, für dieselbe Suche nach dem Zurückkommen nicht noch einmal.

**Die Suche steht in der Adresse** (`?q=` auf `/app`, `lib/discover/search.ts` und
`lib/discover/searching.ts`), damit die Zurück-Taste sie schließt:

- Beginnt eine Suche, kommt genau ein Eintrag in den Verlauf (markiert mit `page.state.search`);
  weiteres Tippen ersetzt ihn, ebenso „Meintest du“. Geht der Text unter zwei Zeichen, ebenso das
  X und „Zurück zu „Entdecken““, geht die Suche diesen Eintrag zurück. Die Zurück-Taste schließt
  die Suche genauso, ohne dass die Ansicht springt; „Vorwärts“ öffnet sie wieder.
- Neu geladen bleibt die Suche stehen. Davor liegt dann kein Eintrag der Suche: Das Leeren ersetzt
  den Eintrag durch `/app`, statt zurückzugehen. Ebenso nach einem Link mit `?q=`.
- Ein Tippen auf den Tab „Entdecken“ schließt die Suche auf demselben Weg und scrollt nach oben.
- Eine andere Sprache behält die Suche und ihren Eintrag.
- Ein Cover in den Treffern öffnet sein Hörbuch am Handy als Blatt mit eigenem Eintrag über den
  Treffern: Zurück schließt erst das Blatt (die Treffer bleiben, der Fokus geht auf das Cover),
  dann die Suche. Solange ein Blatt offen ist, schreibt die Suche nichts in die Adresse; endet die
  Pause in der Zeit, schreibt sie, sobald das Blatt zu ist. Ab 900 px zeigt Zurück von der Seite
  eines Hörbuchs die Treffer sofort wieder: Die letzte Suche bleibt je Login, Sprache und Suchtext
  gemerkt, solange der Tab offen ist.
- Die einzelnen Schritte im Verlauf laufen nacheinander, der neueste Text zuletzt; solange die
  Suche schließt, öffnet ein spätes Zeichen sie nicht wieder.

Die Seite `/app/search` bleibt für Serien, Autoren und Sprecher und die Liste der
Lieblingssprecher, ohne eigenen Eintrag in der Navigation; ihr Suchfeld steht jetzt auf jeder
Breite. Nur sie sagt, wenn die Treffer bei einem Ausfall von Audible aus Audiobookshelf kommen.

Über den Prototyp hinaus gewählt: Die Suche auf
„Entdecken“ findet Bücher; Serien, Autorinnen und Sprecher sind einen Tipp entfernt auf der
Suchseite. „Auch suchen nach“ steht nur unter Treffern, nicht unter „Nichts gefunden“. Die Treffer
der vorigen Suche bleiben stehen, bis die neuen da sind, statt einer Zeile „Wird gesucht …“. Der
Rückblick „Seit deinem letzten Besuch“ bekommt seinen Platz über den Reihen, nicht zwischen Feld und
Reihen, und verschwindet so mit ihnen während einer Suche, wie im Prototyp. Die Notiz zum Ausfall
von Audible fehlt auf „Entdecken“, weil sie Produkte nennt. Sprachschalter und „Reihen anpassen“
stehen rechts neben der Überschrift, damit das Feld am Handy direkt unter ihr folgt.

## Seit deinem letzten Besuch

Zwischen dem Suchfeld und den Reihen stehen runde Cover für das, was seit dem letzten Besuch mit
den eigenen Anfragen geschah (`GET /me/recap`, [portal.md](portal.md#rückblick-seit-deinem-letzten-besuch)):
was angekommen ist (auch bei Anfragen, denen man folgt), welche Frage wartet, was besorgt wird, wo
noch nichts gefunden ist und welcher neue Band einer Serie dazukam, aus der man angefragt hat
(`lib/recap/Circles.svelte`, der erste Block der Startseite in `routes/app/+page.svelte`).

- Oben „Seit deinem letzten Besuch“, rechts der Tag des letzten Besuchs („Heute“, „Gestern“,
  „Montag“ oder „3. November“). Unter jedem Kreis in einem Wort, was geschah: „Bereit zum Hören“,
  „Frage an dich“, „Wird besorgt“, „Noch nicht gefunden“, „Neu für dich“, nach einer Antwort
  „Beantwortet“, nach dem Zurückziehen „Zurückgezogen“. Gesehene Kreise sind grau. Was die Person
  hier beantwortet, angefragt oder zurückgezogen hat, behält seinen Kreis, auch wenn neu geladen
  wird; ein Band, zu dem sie „Nein, danke“ sagte, verliert ihn sofort.
- Ein Tippen öffnet über „Entdecken“ die Geschichte bei diesem Eintrag, die Zurück-Taste schließt
  sie wieder ([oberflaeche.md](oberflaeche.md#seit-deinem-letzten-besuch)). Von selbst startet sie
  nie.
- Ohne Einträge fehlen Kreise und Überschrift, ebenso, wenn das erste Laden fehlschlägt; schlägt
  ein späteres fehl, bleiben die Kreise, die da sind. Während einer Suche verschwinden sie mit den
  Reihen.
- Geladen wird einmal je Besuch von „Entdecken“ und nach den Live-Ereignissen `wish.`, `import.`
  und `release.`, solange die Geschichte zu ist; ist sie offen, einmal danach.
- Am Handy bilden die Kreise eine Reihe bis an die Ränder, die sich wischen lässt und die Seite
  nicht breiter macht; mit einer Maus unter 900 px brechen sie um.

## Reihen der Startseite

| Reihe                             | Schlüssel            | Inhalt                                                                                                                                                                       |
| --------------------------------- | -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Weiterhören                       | `continue_listening` | was der Nutzer in Audiobookshelf gerade hört oder zuletzt beendet hat, mit Hörfortschritt und dem nächsten Band der Serie; nur mit verknüpftem Konto ([unten](#weiterhören)) |
| Neuerscheinungen                  | `new_releases`       | Bestseller der letzten 90 Tage, neueste zuerst                                                                                                                               |
| Weiter in der Serie               | `continue_series`    | pro Serie aus den eigenen Anfragen und dem Gehörten der Band nach dem höchsten, auch wenn er schon in der Bibliothek liegt                                                   |
| Weil du „…“ angefragt hast        | `because_requested`  | ähnliche Titel zur neuesten eigenen Anfrage                                                                                                                                  |
| Beliebt                           | `popular`            | Bestseller, die schon erschienen sind                                                                                                                                        |
| Neu in Serien der Bibliothek      | `new_in_series`      | Bände von Serien mit etwas in der Bibliothek, erschienen im letzten Jahr oder mit Termin angekündigt, noch nicht vorhanden; keine Sammelbände                                |
| Neu von deinen Lieblingssprechern | `favorite_narrators` | Bücher der zehn zuletzt gefolgten Sprecher aus dem letzten Jahr, neueste zuerst; nur wer jemandem folgt                                                                      |
| Mehr von …                        | `more_by_author`     | weitere Bücher des Autors, den der Nutzer zuletzt am häufigsten angefragt oder gehört hat, neueste zuerst                                                                    |
| Mehr mit …                        | `more_with_narrator` | weitere Bücher des Sprechers, den der Nutzer zuletzt am häufigsten angefragt oder gehört hat, neueste zuerst                                                                 |
| Zuletzt angefragt                 | `recent_requests`    | Buchwünsche, neueste zuerst, ohne zurückgezogene und abgelehnte. Nutzer sehen nur ihre eigenen, Admins alle                                                                  |
| Neu in der Bibliothek             | `recently_added`     | zuletzt eingelesene Bücher                                                                                                                                                   |
| Demnächst                         | `upcoming`           | angekündigte Bestseller, früheste zuerst                                                                                                                                     |
| Für dich von der KI               | `ai_recommendations` | Vorschläge des Sprachmodells passend zum Gehörten und Angefragten, mit Begründung; nur mit eingerichtetem KI-Anbieter (UP-27)                                                |

Jede Reihe zeigt nur Bücher in einer Sprache. Der Schalter „Nur Deutsch / Nur Englisch“ steht
oben auf jeder Seite und landet in der Adresse (`?language=de`). Ohne ihn gilt die Sprache aus
dem Profil des Nutzers, sonst die allgemeine Sprache aus den Einstellungen. Reihen aus der
Datenbank zeigen nur Bücher mit ASIN, weil die Detailseiten eine brauchen. Die Ausnahme ist
„Weiterhören“: Was jemand gerade hört, steht dort in jeder Sprache.

Admins legen unter „Reihen anpassen“ auf der Startseite fest, welche Reihen alle sehen und in
welcher Reihenfolge (Einstellungsabschnitt `discover`, Feld `rows`). Leere Reihen bleiben weg.
Wer die Reihen schon einmal gespeichert hat, schaltet neue Reihen dort selbst ein.

### Vorschlag oben und Karten der letzten Anfragen

**Vorschlag für dich** (`lib/discover/Featured.svelte`): Über den Reihen steht ein Buch groß, auf
einer Fläche in der Farbe seines Covers, mit Autor, Sprecher und Länge. Ein Tippen irgendwo auf
die Fläche öffnet das Hörbuch, angefragt wird dort; ist es angefragt, steht der Stand in Worten
auf der Fläche. Es stammt aus der ersten dieser Reihen, die etwas zum Anfragen hat (nicht in der
Bibliothek, nicht angefragt, mit Cover): „Für dich von der KI“ (dann steht die Begründung dabei),
„Weil du „…“ angefragt hast“, „Weiter in der Serie“, „Mehr von …“, „Neuerscheinungen“, „Beliebt“.
Ausgeblendete Reihen zählen nicht. Bis zu drei Bücher stehen zur Wahl, ab Tablet-Breite als
kleine Cover rechts. Der Vorschlag stellt keine eigene Abfrage: Er liest, was die Reihen ohnehin
laden, und zeigt wie sie sofort, was auf einem Hörbuch gerade angefragt wurde.

**Zuletzt angefragt** (`lib/discover/RequestCards.svelte`): breite Karten statt Covern, jede in
der Farbe ihres Covers, mit Autor, Titel und Stand wie in „Meine Hörbücher“, beim Laden mit
Prozent und einem Balken am unteren Rand. „Alle ansehen“ führt zu „Meine Hörbücher“. Wer die Karten
direkt unter dem Vorschlag haben will, zieht die Reihe unter „Reihen anpassen“ nach oben.

**Farbe aus dem Cover** (`lib/discover/tint.ts`): Der Browser liest das Cover verkleinert aus
(24 × 24 Punkte) und nimmt den Farbton, der den größten Teil der farbigen Fläche füllt. Zwei
Farben werden nicht gemischt, die größere gewinnt; Weiß, Schwarz und Grau zählen nicht. Die
Fläche wird so weit abgedunkelt, dass weiße Schrift darauf mindestens den Kontrast 7:1 hat.
Auslesen darf der Browser ein Bild von einem anderen Server nur mit dessen Zustimmung (CORS).
Fehlt sie oder hat das Cover keine Farbe, bleibt die Fläche neutral dunkel (Token
`stage`). Die Fläche ist im hellen wie im dunklen Design dunkel; die Punkte für den Stand
haben darauf deshalb immer die Farben des dunklen Designs (Klasse `on-cover`), und leiserer
Text nimmt `on-stage` (Weiß zu 86 %, auf jeder Fläche mindestens 5,6:1).

### Weiterhören

Die Reihe `continue_listening` (`core/discover/continue_listening.py`,
`lib/discover/ContinueListening.svelte`) zeigt den Hörfortschritt aus Audiobookshelf, für alle,
die mit einem Konto dort verknüpft sind ([portal.md](portal.md), AP-173). Sie steht in der
Grundeinstellung ganz oben. Woher der Fortschritt kommt, steht unter „Hörverlauf“ weiter unten;
neu gelesen wird er höchstens alle fünf Minuten.

**Was in der Reihe steht**, der neueste Fortschritt zuerst:

- **Angefangene Bücher**: alles mit Fortschritt, das nicht fertig ist, wie das Regal „Continue
  Listening“ in Audiobookshelf. Was jemand dort aus dem Regal genommen hat
  (`hideFromContinueListening`), fehlt auch hier, ebenso Bücher, deren Dateien nicht mehr da
  sind.
- **Beendete Bücher**, wenn die Serie weitergeht und das Buch in den letzten 180 Tagen beendet
  wurde: Die Karte ist für den nächsten Band da. Beendete Einzelbände und letzte Bände fehlen.

Es zählt nur, was AudioARR aus der Bibliothek kennt (`library_items.abs_item_id`) und eine ASIN
hat. Die Sprache der Seite spielt keine Rolle.

**Der nächste Band** ist der Band mit der nächsthöheren Nummer in der Serie des Buchs (bei
mehreren Serien die erste mit Bandnummer), in der Sprache des Buchs, ohne Sammelbände. Er steht
nur beim höchsten Band, den jemand in der Serie angefangen oder beendet hat: Wer Band 3 hört,
bekommt bei Band 1 keinen Band 2 mehr vorgeschlagen. AudioARR fragt die Serie bei Audible ab,
höchstens acht Serien pro Aufruf; fällt eine aus, fehlt nur ihr nächster Band, die Reihe selbst
bricht nie mit einem Fehler ab.

**Die Karte** steht wie „Zuletzt angefragt“ auf einer Fläche in der Farbe des Covers: Autor,
Titel (öffnet das Hörbuch), darunter „42 % · noch 3 Std 6 Min“ oder „Fertig gehört“. Die
Restzeit kommt aus Position und Länge, die Audiobookshelf meldet, sonst aus der Laufzeit der
Ausgabe. Das Cover mit dem Abspielzeichen öffnet das Buch in Audiobookshelf. Die Linie unter dem
Buch ist der Fortschritt. Darunter steht der nächste Band mit Bandnummer; sein Titel öffnet sein
Hörbuch, angefragt wird dort. Daneben steht „Jetzt hören“, wenn er schon in der Bibliothek
liegt, sonst der Stand seiner Anfrage in Worten; bei angekündigten Bänden steht der
Erscheinungstag dabei. Zeigt das eigene Konto in Audiobookshelf einen Band der Bibliothek noch
nicht, steht dort „In der Bibliothek“ ohne Link; freigeschaltet wird auf seinem Hörbuch. Hat ein
angefangenes Buch keinen nächsten Band, steht dort „In Audiobookshelf weiterhören“.

### Reihen aus den eigenen Anfragen (AP-175)

`continue_series`, `because_requested`, `more_by_author` und `more_with_narrator` stützen sich
auf den Geschmack des Nutzers: die Bücher, die er selbst angefragt hat (die letzten 100 in der
Sprache der Seite, ohne zurückgezogene und abgelehnte), und was er in Audiobookshelf gehört hat.
Beides zusammen zählt nach Datum, das Neueste zuerst. Autor und Sprecher zählen nur aus den
letzten 20; bei Gleichstand gewinnt das Neuere. Angaben wie „Ensemble“ oder „Full Cast“ zählen
nicht als Sprecher. Was der Nutzer schon angefragt oder gehört hat, taucht in diesen Reihen nicht
wieder auf, auch nicht in einer anderen Ausgabe. „Weil du … angefragt hast“ folgt nur der
neuesten Anfrage. Wer nichts angefragt hat und kein verknüpftes Konto hat, sieht die Reihen
nicht, ebenso der API-Key. „Weiter in der Serie“ fragt bei Audible höchstens sechs Serien ab;
fällt eine aus, fehlt nur sie.

**Hörverlauf.** Für Nutzer, die mit einem Konto in Audiobookshelf verknüpft sind
([portal.md](portal.md), AP-173), liest AudioARR mit dem Admin-Token den Fortschritt dieses
Kontos (`GET /api/users/{id}`, `mediaProgress`; das Token des Kontos wird dabei weder gespeichert
noch geloggt). Ein Buch zählt als gehört, sobald es fertig ist oder zu mindestens 5 % gehört
wurde; Podcastfolgen zählen nicht. Es zählt nur, was AudioARR aus der Bibliothek kennt
(`library_items.abs_item_id`) und in der Sprache der Seite vorliegt; das Datum ist der letzte
Fortschritt. Die Antwort bleibt fünf Minuten im Speicher, für alle vier Reihen. Antwortet
Audiobookshelf nicht, kommen die Reihen nur aus den Anfragen, und AudioARR fragt erst nach einer
Minute wieder.

## Für dich von der KI (UP-27)

Die Reihe `ai_recommendations` fragt das Sprachmodell aus [ki.md](ki.md), was dem Nutzer noch
gefallen könnte: ähnliche Bücher und Serien zu dem, was er gehört und angefragt hat. Unter jedem
Cover steht eine kurze Begründung („Weil dir „Der Name des Windes“ gefallen hat: …“), und das Cover
öffnet das Hörbuch wie überall. Die Reihe sieht nur, wer die Reihen des Geschmacks sieht (etwas
angefragt oder ein verknüpftes Konto in Audiobookshelf) und nur, wenn ein KI-Anbieter eingerichtet
ist. Der API-Key bekommt keine.

**Material.** Ein Lauf ist ein KI-Aufruf (Job `ai.recommendations`, Code
`core/ai/recommendations.py`). Das Modell bekommt den Geschmack wie oben, in der Sprache der
Seite: die letzten 40 Bücher mit Titel, Autor, Serie und Band, Sprecher, Hörspiel oder nicht und
dem Stand („finished“, „heard 40 %“, „requested“, mit Datum). Früh abgebrochene Bücher (unter
30 %) sind als solche markiert. Dazu die Lieblingssprecher und was der Nutzer mit „Nicht
interessiert“ ausgeblendet hat (die letzten 50). Ist unter Einstellungen „Websuche
dazunehmen“ an und SearXNG eingerichtet, sucht AudioARR zwei Mal nach „Hörbücher ähnlich wie
‹Titel› ‹Autor›“ (englisch: „audiobooks like …“) für die zuletzt gehörten Bücher; das Modell
sieht nur Titel und Ausschnitte der Treffer, keine Seiten. Alles geht als Daten an das Modell,
mit den Leitplanken aus [ki.md](ki.md#leitplanken-ap-105). Ist in Einstellungen → Verbindungen,
Kasten „Filmarr“, „Gesehene Filme und Serien in die Vorschläge einbeziehen“ an, kommen die
zuletzt gesehenen Filme und Serien des Nutzers aus Filmarr dazu (bis zu 40, nur Titel, Jahr und
Stand), erkannt über seinen Login: [vorschlaege-gemeinsam.md](vorschlaege-gemeinsam.md).

**Antwort und Abgleich.** Das Modell nennt etwas mehr Bücher als die Reihe zeigt (bei 12 sind es
18), je mit Titel und Autor, wie das Hörbuch in der Sprache der Seite heißt, bei Übersetzungen
dazu dem Originaltitel, der Serie und der Begründung. AudioARR sucht jedes Buch selbst bei
Audible, in der Sprache der Seite, erst mit Titel und Autor, dann mit Originaltitel und Autor. Es
zählt nur ein Treffer, dessen Titel passt (auch ohne Untertitel oder ohne den Teil nach einem
Doppelpunkt) und dessen Autor denselben Nachnamen hat; Sammelbände nur, wenn sonst nichts passt.
Dann:

- Ist das Buch Band 2 oder später einer Serie, die der Nutzer noch nicht kennt, steht der erste
  Band der Serie da.
- Weg fällt, was der Nutzer gehört oder angefragt hat (auch in einer anderen Ausgabe), weitere
  Bände einer Serie, in der er schon ist (dafür gibt es „Weiter in der Serie“), was er
  ausgeblendet hat, doppelte Bücher und das dritte Buch desselben Autors.
- Bücher, die schon in der Bibliothek liegen, bleiben drin: Sie zeigen „Bereit zum Hören“ und
  den Link nach Audiobookshelf, so findet man sie zum Hören.

Gefundenes kommt mit allen Angaben von Audible in die Tabelle `ai_recommendations` (eine Zeile
pro Nutzer und Sprache, Migration 0027) und wird ohne neue Anfrage an Audible gezeigt.

**Im Hintergrund vorbereitet.** Damit niemand auf die KI wartet, prüft der Job
`ai.recommendations_schedule` jede Stunde (und gleich nach dem Start), wessen Vorschläge fällig
sind, und stellt für jeden einen Lauf `ai.recommendations` ein; die Läufe kommen nacheinander
dran. Fällig sind Vorschläge, die es noch nicht gibt, die älter als „Neue Vorschläge nach
Tagen“ sind (1 = täglich, 7 = wöchentlich, Standard 7) oder deren letzter Lauf vor über einer
Stunde fehlschlug. Ein Lauf darf bis zu einer Stunde früher starten, damit die Vorschläge ihre
Uhrzeit behalten, statt mit jedem Lauf um bis zu eine Stunde später zu kommen.

Im Hintergrund bekommt nur Vorschläge, wer in den letzten 30 Tagen angemeldet war oder die
Reihe geöffnet hat (`ai_recommendations.seen_at`, Migration 0028, höchstens stündlich
geschrieben), und das in seiner Sprache (aus dem Profil, sonst der allgemeinen) und in jeder
anderen, deren Reihe er in der Zeit geöffnet hat. Dazu muss er in der Sprache etwas gehört oder
angefragt und heute noch Läufe frei haben. Der Job startet nichts, wenn „Im Hintergrund
vorbereiten“ aus ist, die Reihe ausgeblendet ist, kein KI-Anbieter eingerichtet ist oder eine
Grenze für Tokens oder Kosten erreicht ist.

**Beim Öffnen.** Die Reihe ruft nie selbst die KI auf: Sie zeigt, was gespeichert ist, meist
schon im Hintergrund gemacht. Ist trotzdem ein Lauf fällig (Hintergrund aus, jemand war über 30
Tage weg, ein Lauf schlug fehl), stellt sie einen ein. Solange einer wartet oder läuft, auch
einer aus dem Hintergrund, zeigt die Reihe die alten Vorschläge (oder Platzhalter) und fragt
alle fünf Sekunden nach. „Neue Vorschläge“ startet einen Lauf sofort.

**Grenzen.** Pro Nutzer gibt es höchstens „Läufe pro Person und Tag“ (Standard 3) in 24
Stunden, im Hintergrund, beim Öffnen und von Hand zusammen, gezählt im Protokoll der KI
(`ai_calls`, Funktion `recommendations`, Nutzer als `actor`); Aufrufe, die eine Grenze
verhindert hat, zählen nicht. Die Grenzen für Tokens und Kosten aus den KI-Einstellungen gelten
wie für jede Funktion. Ein fehlgeschlagener Lauf (Grenze erreicht, Anbieter nicht erreichbar,
Audible antwortet nicht) lässt die alten Vorschläge stehen, die Reihe nennt den Grund.

**Nicht interessiert.** Der Knopf unter einem Cover blendet den Vorschlag aus (Tabelle
`dismissed_recommendations`, höchstens 200 pro Nutzer, die ältesten fallen raus) und sagt dem
Modell beim nächsten Lauf, dass der Nutzer das nicht will. „Rückgängig“ holt ihn zurück,
solange die Seite offen ist.

**Einstellungen** (Abschnitt `discover`, unter Einstellungen → KI und Websuche → KI-Empfehlungen):

| Feld              | Standard | Wirkung                                                                               |
| ----------------- | -------- | ------------------------------------------------------------------------------------- |
| `ai_count`        | 12       | Vorschläge in der Reihe höchstens (4 bis 30)                                          |
| `ai_background`   | an       | Vorschläge im Hintergrund vorbereiten; aus: erst, wenn jemand Entdecken öffnet        |
| `ai_refresh_days` | 7        | Neue Vorschläge nach so vielen Tagen, 1 = täglich, 7 = wöchentlich (1 bis 90)         |
| `ai_runs_per_day` | 3        | Läufe pro Nutzer in 24 Stunden (1 bis 20), Hintergrund und „Neue Vorschläge“ zusammen |
| `ai_web_search`   | aus      | Suchtreffer von SearXNG als Hinweise dazu                                             |

## Seiten

| Adresse                          | Inhalt                                                                                                                                                             |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `/app?q=&language=`              | „Was möchtest du hören?“, Suchfeld und Reihen; mit `q` (ab zwei Zeichen) die Treffer der Buchsuche an der Stelle der Reihen                                        |
| `/app/search?q=&mode=&language=` | Treffer für Bücher (`books`), Serien (`series`), Autoren (`authors`) oder Sprecher (`narrators`); ohne Eintrag in der Navigation, erreicht über „Auch suchen nach“ |
| `/app/books/{asin}`              | das Hörbuch als Seite; am Handy öffnet ein Cover es als Blatt über der Ansicht, mit derselben Adresse (siehe „Das Hörbuch“)                                        |
| `/app/series/{asin}`             | alle Bände mit Zustand, „Teilweise vorhanden“, ganze Serie anfragen                                                                                                |
| `/app/authors/{name}`            | alle Bücher des Autors, jedes einmal: nach Serien (neueste Serie zuerst, Bände in Lesereihenfolge), dann Einzeltitel                                               |
| `/app/narrators/{name}`          | was der Sprecher liest, neueste zuerst; Folgen                                                                                                                     |
| `/app/calendar?language=`        | der Kalender: was demnächst erscheint, nach Monat und Tag (siehe „Kalender“)                                                                                       |

### Das Hörbuch

Ein Cover öffnet sein Hörbuch: am Handy als Blatt, das von unten über die Ansicht fährt, ab
900 px als Seite neben der Seitenleiste. Ein Link von außen (eine Nachricht, ein Lesezeichen)
zeigt es auf jeder Breite als Seite. Wie es sich öffnet und schließt, wohin der Fokus geht und was
der helle Knopf in welchem Stand sagt, steht in [oberflaeche.md](oberflaeche.md#ein-hörbuch).

Oben steht das Buch auf einer Fläche in der Farbe seines Covers (wie der Vorschlag auf der
Startseite): das große Cover, Serie und Band, der Titel, Autor und Sprecher als Links, Länge,
Sprache und Fassung. Darunter der helle Knopf: „Anfragen“ (bei angekündigten Büchern „Anfragen,
sobald es erscheint“), „Angefragt“ für die eigene Anfrage, „Jetzt hören“ für ein Buch in der
Bibliothek (öffnet Audiobookshelf) oder bei der Anfrage eines anderen der Stand in Worten,
jeweils mit einem Satz darunter. Daneben „Für später merken“ und, solange das Buch nicht in der
Bibliothek ist, „Hörprobe“. Unter der Fläche folgen „Sprache und Fassung wählen“ zum Aufklappen (vor
einer Anfrage) und die vier Schritte von „Du fragst an“ bis „Du hörst es“.

Dann leise der Rest: „Ganze Serie anfragen“ und „Serie folgen“ bei Büchern einer Serie, „Problem
melden“ für Bücher in der Bibliothek ([meldungen.md](meldungen.md)), ab 900 px die Angaben zum
Hörbuch als Liste (Autor, Sprecher, Länge, Sprache, Fassung „Ungekürzt, das ganze Buch“ oder
„Gekürzt“, „Art: Hörspiel“ nur bei einem Hörspiel, Serie, Erscheinungstag und Verlag), „Worum es
geht“ (die Beschreibung), „Andere Lesungen“ und am Ende „Ähnliche Titel“ als Reihe. Jeder Titel
darin öffnet sein Hörbuch an derselben Stelle.

### Hörprobe

Audible hält zu fast jedem Hörbuch ein paar Minuten der Aufnahme als MP3 bereit. „Hörprobe“
spielt sie direkt auf dem Hörbuch ab, damit man den Sprecher hört, bevor man anfragt: am Buch
selbst und an jeder weiteren Ausgabe, die eine Hörprobe hat. So lassen sich zwei Sprecher
desselben Buchs vergleichen. Solange das Buch nicht in der Bibliothek ist, bleibt der Knopf auch
nach der Anfrage stehen.

- Der Knopf zeigt beim Abspielen die gespielte Zeit und einen Balken, ein zweiter Druck hält an.
  Es spielt immer nur eine Hörprobe: Eine andere zu starten oder die Seite zu verlassen beendet
  die laufende.
- Der Browser holt die Hörprobe bei AudioARR (`GET /books/{asin}/sample`), AudioARR holt sie bei
  Audible und reicht sie durch, auch in Teilen (`Range`, ohne das spielt Safari nichts ab).
  Audible erfährt so weder, wer zuhört, noch unter welcher Adresse AudioARR läuft. Gespeichert
  wird nichts.
- Die Adresse der Hörprobe kommt mit der Katalogabfrage (Antwortgruppe `sample`, Feld
  `sample_url`). AudioARR ruft nur Adressen auf `samples.audible.<Land>` ab und folgt keinen
  Weiterleitungen (`integrations/metadata/samples.py`).
- Ohne Hörprobe bei Audible, und wenn Audible nicht antwortet und die Treffer aus der Suche von
  Audiobookshelf kommen, fehlt der Knopf. Lässt sich eine Hörprobe nicht abspielen, steht das
  am Knopf; der nächste Druck versucht es noch einmal.

### Anfragen

„Anfragen“ und „Für später merken“ sieht nur, wer das Recht `request` hat, „Ganze Serie
anfragen“ und „Serie folgen“ nur mit `request_series`
([portal.md](portal.md#rollen-und-rechte)). Ohne Recht zeigen die Seiten nur den Zustand.

**Was ein Cover zeigt** (`lib/discover/CoverTile.svelte`): bei einem laufenden Download unten
ein Balken, bei angekündigten Büchern unten der Erscheinungstag. Unter dem Cover stehen Titel,
Sprache und Autor und, sobald es einen gibt, der Stand in einem Wort mit seinem Punkt („Bereit
zum Hören“, „Wird besorgt“, [oberflaeche.md](oberflaeche.md#stand-in-worten)), nie nur ein
Zeichen. Cover und Titel sind ein Link, der das Hörbuch öffnet. Knöpfe trägt ein Cover nicht mehr:
kein Plus, kein Feld unter der Maus, kein Lesezeichen. Gedrückt gibt es ein wenig nach, unter der
Maus bekommt es einen Rahmen und der Titel einen Strich.

**Auf dem Hörbuch** fragt der helle Knopf „Anfragen“ das Buch an, sofort und ohne Dialog; jede
gute Ausgabe erfüllt die Anfrage, ungekürzte Lesungen zuerst. Danach bietet der Toast 6 Sekunden
lang „Rückgängig“ ([portal.md](portal.md#in-der-request-app)). Ob ein Admin freigeben muss, sagen
die vier Schritte darunter; ist eine Grenze erreicht, sagt ein Satz unter dem Knopf, wie viel noch
geht ([portal.md](portal.md#grenzen-pro-nutzer)). Geprüft werden die Grenzen im Backend.

Wer mehr sagen will, klappt „Sprache und Fassung wählen“ auf; der Bereich ist bei jedem Öffnen zu
und neu vorbelegt. Darin stehen die [Vorgaben zur Anfrage](wuensche.md#vorgaben-zur-anfrage), so
weit die Request-App sie anbietet:

- **Sprache:** die zwei Möglichkeiten, die zur gezeigten Ausgabe passen: bei einer deutschen
  „Deutsch, sonst Englisch“ oder „Nur Deutsch“, bei einer englischen „Englisch, sonst Deutsch“
  oder „Nur Englisch“. Vorbelegt ist, was die eigenen Sprachen oder die Einstellungen ohnehin
  täten (`fallback_language` aus `GET /books/{asin}`). Wer das Werk in der anderen Sprache
  will, öffnet dessen Ausgabe.
- **Fassung:** Egal oder Nur ungekürzt.
- **Nachricht an den Admin:** freier Text.

Geschickt wird nur, was von der Vorbelegung abweicht. Sprecher und „Nur genau diese Lesung“
bietet die Request-App nicht mehr an; im Admin-Bereich gehen sie weiter.

Ausgaben eines Buchs sind bei Audible eigene Produkte. AudioARR fasst sie zusammen, wenn
Sprache, ein Autor und der Titel übereinstimmen; Zusätze wie „(ungekürzt)“ oder „Hörspiel“
zählen dabei nicht. Wünsche und Bestand hängen am Buch, deshalb zeigt jede Ausgabe denselben
Zustand.

Das gilt auch für eine Ausgabe, deren ASIN AudioARR noch nie gesehen hat: Ein Cover in einer
Reihe, der Suche, auf einer Serien- oder Autorenseite zeigt „In der Bibliothek“ oder den Stand
der Anfrage, sobald das Buch dazu bekannt ist, nach denselben Regeln, nach denen eine Anfrage
die Ausgabe einem Buch zuordnet ([wuensche.md](wuensche.md)): gleiche Serie und Bandnummer,
ohne Serie gleicher Titel und erster Autor (`core/catalog.py`, `known_books`). Was
„Anfragen“ als schon vorhanden ablehnen würde, bietet es also gar nicht erst an. Lehnt die
Anfrage trotzdem so ab (das Buch kam herein, während es offen war), lädt das Hörbuch neu und zeigt
„Jetzt hören“ oder den Stand der Anfrage, statt einen Fehler zu zeigen.

### Ganze Serie anfragen

Die Serienseite hakt alle fehlenden Bände an: nicht vorhanden, nicht angefragt, mit Bandnummer,
kein Sammelband. Was der Nutzer abwählt, schickt die Seite als `skip_asins` mit:

```http
POST /api/v1/wishes
{"series_asin": "B0…", "skip_asins": ["B0…", "B0…"], "follow": true}
```

Abgewählte Bände erscheinen im Serienwunsch als übersprungen mit dem Grund `deselected`. Ist
nach dem Abwählen nichts mehr übrig, antwortet die API mit 422.

**Neue Bände automatisch anfragen** (`follow`, der Haken ist gesetzt): Mit der Anfrage folgt die
Person der Serie ([portal.md](portal.md#merkliste-und-serie-folgen-ap-182)). Bände, die ab jetzt
erscheinen, kommen auf ihre Merkliste und werden am Erscheinungstag in ihrem Namen angefragt.
Wer der Serie schon folgt, sieht den Haken nicht, sondern „Du folgst“. Der Knopf „Serie folgen“
daneben folgt, ohne etwas anzufragen.

Auf dem **Hörbuch** steht bei Büchern einer Serie leise unter den Schritten „Ganze Serie
anfragen“, auch wenn das Buch selbst schon da oder angefragt ist
(`lib/discover/SeriesRequestDialog.svelte`). Der Dialog lädt die Serie und zeigt, wie viele
Bände sie hat, wie viele in der Bibliothek sind, wie viele schon angefragt sind und wie viele
fehlen. „Fehlende Bände anfragen“ wünscht alle fehlenden Bände in einem Schritt, mit dem Haken
„Neue Bände automatisch anfragen“; danach schließt der Dialog, und der Toast „Angefragt“ mit dem
Namen der Serie bietet 6 Sekunden lang „Rückgängig“. Gehört das Buch zu mehreren Serien, wählt
man im Dialog eine aus. Wer Grenzen hat, liest dort den Satz aus dem Profil, wie viele Hörbücher
noch gehen ([portal.md](portal.md#grenzen-pro-nutzer)); fehlen mehr Bände, als die Grenzen
zulassen, bleibt der Knopf aus, weil eine Serie nie teilweise gewünscht wird. Dann führt „Bände
einzeln auswählen“ zur Serienseite. Fehlt nichts oder ist die Serie schon als Ganzes angefragt,
bietet der Dialog nur das Folgen an. Wie die ganze Request-App ist der Dialog flach und kennt
kein Rot.

### Lieblingssprecher

Auf der Sprecherseite folgt man einem Sprecher. Die Namen liegen pro Nutzer in der Tabelle
`favorite_narrators` (Migration 0018), höchstens 100. Der API-Key hat kein Konto und kann
niemandem folgen (409). Die Liste, mit Knopf zum Entfolgen, steht in der Suche unter „Sprecher“, solange
nichts eingegeben ist.

## Kalender

Unter `/app/calendar` steht, was in den nächsten zwölf Monaten erscheint, in einer Sprache, nach
Monat und Tag, ab heute (`core/discover/calendar.py`). Jedes Buch steht einmal da, mit den
Gründen, aus denen es für die Person im Kalender ist:

| Grund        | Woher                                                                                                                                                   |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `requested`  | es gibt eine offene Anfrage dafür (die eigene, Admins sehen alle)                                                                                       |
| `watchlist`  | es steht auf der eigenen Merkliste                                                                                                                      |
| `series`     | nächster Band einer Serie, die in der Bibliothek steht, die überwacht wird oder aus der die Person schon etwas anderes angefragt hat; keine Sammelbände |
| `author`     | von einem überwachten Autor                                                                                                                             |
| `narrator`   | gelesen von einem Lieblingssprecher der Person (`narrator` nennt ihn)                                                                                   |
| `bestseller` | unter den angekündigten Bestsellern von Audible                                                                                                         |

- Die ersten vier Gründe kommen aus dem Katalog von AudioARR, Lieblingssprecher und Bestseller
  von Audible. Antwortet Audible nicht, zeigt der Kalender den Rest und sagt es
  (`incomplete: true`).
- Bücher, die schon in der Bibliothek liegen, und Bücher ohne ASIN fehlen.
- Der Tag ist der, nach dem AudioARR handelt: der Erscheinungstag des Buchs im Katalog, der
  Audible folgt ([wuensche.md](wuensche.md#angekündigte-bücher)). Heute ist der Tag in UTC.
- Unter jedem Buch steht, was am Erscheinungstag passiert: Eine Anfrage wird ab dann von selbst
  gesucht, der Band einer gefolgten Serie wird im Namen der Person angefragt, ein Band einer
  überwachten Serie oder das Buch eines überwachten Autors wird von AudioARR angefragt
  (`monitored`). Ein Buch, das nur gemerkt ist, „Steht auf deiner Merkliste.“: „Für später
  merken“ fragt am Erscheinungstag nichts an. Die Zeile hat keine Knöpfe; Cover und Titel öffnen
  das Hörbuch, angefragt und gemerkt wird dort.
- „Für mich“ blendet aus, was nur als Bestseller im Kalender steht.
- Höchstens 300 Einträge, die frühesten zuerst.
- Die Seite lädt neu, wenn sich eine Anfrage ändert oder ein Erscheinungstag verschiebt
  (Ereignisse `wish.*` und `book.*`).

Der Kalender des Admin-Bereichs (`/calendar`) zeigt dagegen nur Bücher im Katalog, auch die
kürzlich erschienenen ([oberflaeche.md](oberflaeche.md#kalender-calendar-nur-admins)).

## Als App installieren (AP-172)

AudioARR bringt ein Manifest mit (`frontend/static/manifest.webmanifest`, Icons unter
`static/icons/`). Chrome und Edge bieten „App installieren“ an, auf iPhone und iPad geht es über
Teilen → „Zum Home-Bildschirm“. Die App öffnet `/app` ohne Browserleiste; auf iPhone und iPad
bekommt nur sie Push-Nachrichten ([benachrichtigungen.md](benachrichtigungen.md)). Voraussetzung
ist HTTPS, wie für Push.

Der Service Worker (`frontend/src/service-worker/`, `cache.ts` neben `push.ts`):

| Was                                     | Wie                                                                                                                 |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| Dateien dieser Version (JS, CSS, Icons) | beim Installieren in den Cache `shell-<Version>`, von dort ausgeliefert; ältere Versionen löscht der nächste Worker |
| Seiten                                  | aus dem Netz; ohne Verbindung die App-Hülle (`index.html`), die dann „nicht erreichbar“ zeigt                       |
| Cover anderer Server (Audible)          | aus dem Cache `covers-1`, sonst aus dem Netz hinein; höchstens 300, die ältesten fliegen raus                       |
| `/api/…`, `/healthz`, alles außer GET   | nie, AudioARR antwortet immer frisch                                                                                |

Cover holt der Worker mit CORS und ohne Cookies. Ein Server, der kein CORS erlaubt, liefert das
Bild trotzdem, es landet dann nur nicht im Cache: Antworten ohne CORS rechnen Browser mit
mehreren MB pro Bild an.

## API

Alle Routen unter `/api/v1/discover` dürfen auch Nutzer der Request-App aufrufen.

| Route                                            | Antwort                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /rows`                                      | die Reihen, die der Aufrufer sieht, in der eingestellten Reihenfolge                                                                                                                                                                                                                                                                                                                                                                            |
| `GET /rows/{key}?language=&limit=`               | `{key, language, items, subject}`, die Einträge wie Suchtreffer (`CatalogHit`) plus `progress` wie bei den Wünschen; `subject` ist bei `more_by_author`, `more_with_narrator` und `because_requested` der Autor, der Sprecher oder der Titel, nach dem die Reihe heißt. Bei `ai_recommendations` hat jeder Eintrag `reason`, dazu `ai: {pending, made_at, error, runs_left, model}`. Bei `continue_listening` hat jeder Eintrag `listening: {progress, finished, seconds_left, at}` und `next_volume` (ein Eintrag wie die anderen oder `null`). Ausgeblendete Reihen: 404 für Nutzer. Audible gestört: 502 |
| `GET /books/{asin}?language=`                    | `{book, description, publisher, editions, samples, similar, fallback_language}`; `samples` nennt die ASINs unter `editions`, zu denen es eine Hörprobe gibt; `fallback_language`: wohin ein Wunsch der anfragenden Person für das Buch ausweicht (eigene Ausweichsprache, sonst die der Einstellungen)                                                                                                                                          |
| `GET /books/{asin}/sample`                       | die Hörprobe als `audio/mpeg`, von Audible durchgereicht; `Range` wird weitergegeben (206). 404 ohne Hörprobe, 502 wenn Audible sie nicht herausgibt                                                                                                                                                                                                                                                                                            |
| `GET /books/{asin}/other-language`               | `{language, book, editions, sure}`: dasselbe Werk in der anderen Sprache (für den früheren Anfrage-Dialog; die Request-App fragt es nicht mehr ab). `book: null`, wenn Audible keins hat; `sure: false`, wenn die KI den Titel genannt hat. Nur mit dem Recht `request` (403), 404 ohne bekannte Sprache. Speichert nichts, merkt sich das Ergebnis 24 Stunden (nichts gefunden: 1 Stunde)                                                                                                         |
| `GET /author?name=&language=`                    | `{name, language, series: [{asin, name, books}], standalone, complete}`; `complete: false`, wenn Audible mehr führt als gelesen wird                                                                                                                                                                                                                                                                                                            |
| `GET /narrator?name=&language=`                  | `{name, language, favorite, books}`                                                                                                                                                                                                                                                                                                                                                                                                             |
| `GET /people?q=&kind=author\|narrator&language=` | `[{name, books, cover_url, complete}]`, aus den Büchern, die Audible zum Namen findet; `complete`: `books` zählt alle Bücher, wie die Autorenseite sie zeigt                                                                                                                                                                                                                                                                                    |
| `GET /calendar?language=&days_ahead=`            | `{language, today, items, incomplete}`, siehe „Kalender“. `days_ahead` 1 bis 730, sonst 365                                                                                                                                                                                                                                                                                                                                                     |
| `GET /favorite-narrators`                        | Namen, zuletzt gefolgte zuerst                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `POST /favorite-narrators` `{name}`              | 201 mit der neuen Liste                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `DELETE /favorite-narrators?name=`               | 204                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `POST /ai-recommendations?language=`             | 202 mit dem Stand der Reihe: neue Vorschläge der KI im Hintergrund. 409 ohne KI-Anbieter, ohne Konto oder ohne Gehörtes und Angefragtes in der Sprache, 429 wenn die Läufe für heute verbraucht sind                                                                                                                                                                                                                                            |
| `POST /ai-recommendations/dismissed` `{asin}`    | 204: „Nicht interessiert“; 404, wenn das kein Vorschlag der KI für den Aufrufer ist                                                                                                                                                                                                                                                                                                                                                             |
| `DELETE /ai-recommendations/dismissed/{asin}`    | 204: wieder zeigen                                                                                                                                                                                                                                                                                                                                                                                                                              |

Die Reihenfolge der Reihen ändern Admins über `PATCH /api/v1/settings/discover` mit
`{"rows": ["new_releases", …]}`.
