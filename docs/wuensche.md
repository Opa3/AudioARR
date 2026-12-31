# Katalog und Wünsche

Diese Seite beschreibt, wie ein Buch in den Katalog kommt (AP-034) und wie daraus ein Wunsch
wird (AP-140, AP-142, AP-143). Suche, Download und Import bauen darauf auf.

Code: `backend/src/audioarr/core/catalog.py`, `core/wishes.py`, API in `api/v1/catalog.py`,
`api/v1/wishes.py`, `api/v1/quality_profiles.py`.

## Katalog aus Audible

Gesucht wird bei Audible (DE und US). Erst wenn jemand etwas wünscht, wird es in den Katalog
übernommen. Dabei gilt:

- **Buch** ist ein Band in einer Sprache. **Ausgaben** sind seine Hörfassungen: ungekürzte oder
  gekürzte Lesung, Hörspiel. Die ASIN kennzeichnet eine Ausgabe.
- Eine neue Ausgabe gehört zu einem vorhandenen Buch, wenn es derselbe Band ist: gleiche Serie
  (über die Serien-ASIN) und gleiche Position, oder ohne Serie gleicher Titel und gleicher
  erster Autor. So landen ungekürzte Lesung, gekürzte Fassung und Hörspiel von „Die Jagd
  beginnt“ beim selben Buch.
- **Serien gibt es pro Sprache.** „Das Rad der Zeit“ und „The Wheel of Time“ sind getrennte
  Serien, weil die Bandaufteilung abweicht. Die Verknüpfung einer Übersetzung mit dem Original
  (`original_series_id`) liefert Audible nicht, sie wird von Hand gesetzt.
- Die erste Serie, die Audible nennt, ist die **Hauptserie**: Sie bestimmt Serienordner und
  Bandnummer. Ein späterer Abruf ändert die Hauptserie eines Buchs nicht mehr.
- Sammelausgaben („1-3“) sind eigene Bücher und werden bei Serienwünschen übersprungen.
- Nur Deutsch und Englisch werden verwaltet. Andere Sprachen werden mit einer Meldung abgelehnt.
- Ausgaben werden bei jedem Abruf aus Audible aufgefrischt. Am Buch werden nur leere Felder
  gefüllt, damit Korrekturen von Hand erhalten bleiben. Die Ausnahme ist der Erscheinungstag
  eines angekündigten Buchs, siehe [Angekündigte Bücher](#angekündigte-bücher).
- Reihenfolge der Ausgaben eines Buchs (`rank_editions`): bevorzugte Art des Profils (Lesung
  oder Hörspiel), ungekürzt vor gekürzt, dann die längere Laufzeit.

## Wünsche

| Wunsch | Was passiert |
| --- | --- |
| Buch | Ein Wunsch für genau dieses Buch in seiner Sprache. Abgelehnt, wenn das Buch in der Bibliothek ist oder schon offen gewünscht ist (409 mit `wish_id` bzw. `library_item_id`) |
| Ausgabe festlegen | Mit `pin_edition` erfüllt nur diese Ausgabe den Wunsch, zum Beispiel das Hörspiel |
| Serie | Ein Wunsch für die Serie mit einem Unterwunsch pro fehlendem Band. Übersprungen werden vorhandene, schon gewünschte Bände, Sammelausgaben und Bände ohne Position |

- Ohne Profil gilt beim Suchen das Standardprofil. Ein Wunsch mit gelöschtem Profil fällt
  ebenfalls darauf zurück.
- Der Status eines Serienwunschs ergibt sich aus seinen Bänden: Probleme zuerst (Eingriff
  nötig, fehlgeschlagen), dann laufende Arbeit, dann das Ergebnis.
- Jeder Wunsch nennt die nächsten möglichen Aktionen (`actions`): `search`, `pick_release`,
  `decide`, `retry`, `cancel`, `approve`, `reject`, dazu `accept_fallback` und
  `decline_fallback`, solange ein Vorschlag zum [Ausweichen](#ausweichsprache) wartet. Die
  Oberfläche zeigt nur diese Knöpfe an.
- Abbrechen eines Serienwunschs bricht alle offenen Bände ab, fertige bleiben unberührt.
- Jede Änderung steht im Verlauf (`history`), mit `user:<login>` oder `system` als Urheber.
- Wünsche von Nutzern ohne Admin-Rechte warten auf eine Freigabe (`awaiting_approval`), ein
  Admin gibt sie frei oder lehnt sie ab (`rejected`). Details in [portal.md](portal.md).

## Vorgaben zur Anfrage

Wer ein Buch anfragt, kann mehr sagen als den Titel. Die API nimmt vier Felder bei
`POST /api/v1/wishes` entgegen. Die Request-App bietet drei davon auf dem Hörbuch an, unter „Sprache
und Fassung wählen“ zum Aufklappen: Sprache, Fassung und die Nachricht an den Admin, die hier
Hinweis heißt ([entdecken.md](entdecken.md#anfragen)). Den Sprecher legt ein Admin vor der Freigabe
fest (siehe unten). Code: `core/wishes.py` (`WishOptions`), Bewertung in `core/releases/scoring.py`.

| Feld | Bedeutung |
| --- | --- |
| Sprache (`fallback_language`) | Nur die Sprache des Buchs oder „Deutsch, sonst Englisch“ (bei einem englischen Buch „Englisch, sonst Deutsch“). „Sonst“ setzt `fallback_language` am Wunsch: `de` oder `en` weicht dorthin aus, `none` nie. Ohne Angabe gilt die eigene [Ausweichsprache](#ausweichsprache) der Person, sonst die der Einstellungen. Dasselbe Werk in der anderen Sprache ist ein Wunsch für das andere Buch: In der Request-App öffnet man dessen Ausgabe und fragt dort an |
| Fassung (`wanted_version`) | `unabridged`: gekürzte Releases werden abgelehnt. `abridged`: nur Releases, die sich selbst gekürzt nennen; ungekürzte und solche ohne Angabe werden abgelehnt. `any` (nur nach „Ja, gekürzt“ auf eine [Rückfrage](portal.md#rückfragen-statt-ablehnen)): beide Fassungen gehen, ungekürzt gewinnt, ein gekürztes Release wird an der Laufzeit einer gekürzten Ausgabe gemessen. Die Vorgabe geht vor das Qualitätsprofil (`allow_abridged` zählt dann nicht) |
| Sprecher (`wanted_narrator`) | Ein Release, das andere Sprecher nennt, wird abgelehnt. Nennt es den gewünschten, gibt das 30 Punkte. Prowlarr reicht den Sprecher selten weiter ([suche.md](suche.md)); steht er nur im Namen des Release, zählt das auch, und ein Release ohne Sprecher bleibt zulässig |
| Hinweis (`note`) | Bis zu 500 Zeichen für den Menschen, der freigibt oder einen Treffer von Hand wählt. AudioARR liest ihn nicht aus; er steht am Wunsch, in der Liste der Wünsche, in der Benachrichtigung über den neuen Wunsch und im Material für „KI fragen“ |

- Mit `pin_edition` gibt die Ausgabe Fassung und Sprecher vor. Im Admin-Bereich heißt das beim
  Wünschen „Nur diese Fassung“; die Request-App bietet es nicht mehr an.
- Bei einem Serienwunsch gelten Fassung, Sprecher und Sprache für jeden Band, auch für später
  hinzukommende. Der Hinweis bleibt am Serienwunsch.
- Vor der Freigabe ändert ein Admin Fassung und Sprecher unter „Vor der Freigabe ändern“
  (`PATCH /api/v1/wishes/{id}` mit `wanted_version`, `wanted_narrator`; `null` hebt die Vorgabe
  auf). Wird dabei ein anderes Buch gewählt, entfällt der gewünschte Sprecher.
- Ein Upgrade-Wunsch nimmt keine Vorgaben (422).
- Was gewählt wurde, steht im Verlauf: „Gewünscht: Elantris, nur ungekürzt, Sprecher Oliver
  Siebeck, sonst Englisch“.

## Angekündigte Bücher

Ein Buch mit Erscheinungstag in der Zukunft lässt sich schon wünschen (`core/release_days.py`).

- **Gesucht wird ab dem Erscheinungstag.** Vorher kann kein Tracker das Buch haben, und jede
  Suche zählt gegen dessen Grenzen. `search.wish` sucht einen solchen Wunsch nicht, er steht auf
  „Wartet“ mit der Meldung „Noch nicht erschienen. Die Suche startet am Erscheinungstag.“ Das
  gilt auch für die Bände eines Serienwunschs und für die Suche vor einer Freigabe. Am
  Erscheinungstag nimmt ihn `search.missing` auf, das alle 30 Minuten läuft
  ([downloads.md](downloads.md#ablauf)). Der Tag wechselt um Mitternacht UTC.
- Von Hand geht es weiter jederzeit: „Suchen“ im Wunsch fragt die Tracker sofort
  (`POST /wishes/{id}/search`).
- **Der Erscheinungstag folgt Audible.** Verlage verschieben Termine. Nennt Audible für die
  Ausgabe, von der das Buch seinen Tag hat, einen anderen, übernimmt ihn das Buch. Im Verlauf
  steht dann `book.release_moved` („Erscheinungstag von … verschoben: alt → neu“). Das gilt,
  solange der Tag in der Zukunft liegt oder höchstens 14 Tage her ist. Ein Tag, der von Hand
  korrigiert wurde (er weicht von dem der Ausgabe ab), bleibt, und der Tag einer anderen Ausgabe
  (etwa des Hörspiels) verschiebt das Buch nicht.
- **Wer nachfragt:** `monitor.check` (alle 6 Stunden) fragt Audible nach den Ausgaben
  angekündigter Bücher, auf die jemand wartet: mit offenem Wunsch oder auf einer Merkliste, die
  nächsten zuerst, höchstens 50 pro Lauf. Audibles Antworten gelten 24 Stunden, ein Termin wird
  also etwa einmal am Tag geprüft. Bände überwachter und gefolgter Serien und Bücher
  überwachter Autoren kommen über deren eigene Prüfung, Serien in der Bibliothek über den
  wöchentlichen Abgleich der Bibliothek.
- **Noch ohne Termin.** Geplante Bände führt Audible als Platzhalter („ZZZ - Series Advisor
  Placeholder“, ohne Cover, Sprecher und Laufzeit) mit dem Tag 01.01.2200. Jeder Tag ab 2100
  heißt „angekündigt, noch ohne Termin“ (`UNKNOWN_DAY_FROM`, `core/types.py`): Er wird nie
  angezeigt, und gesucht wird nicht. Die Ausgabe, die dann erscheint, hat eine eigene ASIN und
  dieselbe Bandnummer; sie gehört zum selben Buch, und das Buch übernimmt ihren Tag und ihren
  Titel (ein von Hand korrigierter Titel bleibt). Damit `monitor.check` sie findet, fragt es
  Serien mit so einem Band, auf den jemand wartet, einmal am Tag ab.
- Was wann erscheint, zeigen der Kalender der Request-App
  ([entdecken.md](entdecken.md#kalender)) und der des Admin-Bereichs
  ([oberflaeche.md](oberflaeche.md#kalender-calendar-nur-admins)).

## Ausweichsprache

Unter **Einstellungen → Bibliothek → Wünsche** stehen die **Bevorzugte Sprache**
(`general.default_language`) und die **Ausweichsprache** (`general.fallback_language`: `none`,
`de`, `en`; Vorgabe `none`). Mit Deutsch bevorzugt und Englisch zum Ausweichen gilt: Findet die
Suche für ein gewünschtes deutsches Buch kein sicheres Release, sucht AudioARR dasselbe Werk auf
Englisch und lädt das. Code: `core/language_fallback.py`, Suche in `core/search.py`
(`search_fallback`) und `jobs/pipeline.py`.

**Eigene Sprachen.** Das sind die Vorgaben für alle. Jede Person kann für sich eine eigene
bevorzugte Sprache (`users.default_language`) und eine eigene Ausweichsprache
(`users.fallback_language`: `none`, `de`, `en`) wählen, in der
[Einführung](einfuehrung.md#einrichten) oder im Profil der Request-App; Admins ändern beides
auch in der Nutzerliste. Für einen Wunsch gelten die Sprachen dessen, der ihn angefragt hat
(`wishes.requested_by`, `languages_for`):

- Jede der beiden Angaben für sich: die eigene, wenn es eine gibt, sonst die allgemeine. Leer
  heißt Vorgabe, `none` heißt „nie ausweichen“, auch wenn sonst alle ausweichen.
- Zweimal dieselbe Sprache zählt als keine Ausweichsprache. Wer nur „Englisch bevorzugt“ wählt,
  während allgemein „Deutsch, sonst Englisch“ gilt, weicht also nicht aus: Die allgemeine
  Einstellung wird für ihn nicht umgedreht, Deutsch muss er selbst wählen.
- Macht jemand seine eigene Ausweichsprache zur bevorzugten Sprache, tauscht `PATCH /users/me`
  die beiden (`set_own_languages`), außer die Ausweichsprache wird mitgeschickt.
- Wünsche ohne Person (ältere Wünsche, Listen ohne Besitzer) folgen der allgemeinen Einstellung.

Ein Buch ist ein Band in einer Sprache, und Audible verknüpft Übersetzung und Original nicht.
Welches englische Buch dasselbe Werk ist, findet AudioARR so (`find_counterpart`):

1. **Gleicher Titel.** Audible wird in der Ausweichsprache nach Titel und Autor des gewünschten
   Buchs durchsucht. Ein Treffer mit fast gleichem Titel vom selben Autor ist dasselbe Werk
   (dieselbe Regel wie bei [Listen](listen.md)). Diese Ausgabe wird ohne Rückfrage gesucht.
2. **Anderer Titel.** Sonst nennt das Sprachmodell den Titel in der anderen Sprache
   ([ki.md](ki.md#titel-in-der-anderen-sprache)), und AudioARR sucht diesen Titel selbst bei
   Audible. Der Treffer muss vom Autor des gewünschten Buchs sein. Weil die KI nur vorschlägt,
   wartet diese Ausgabe am Wunsch: „Vorschlag: auf die englische Ausgabe „…“ ausweichen.“ mit
   den Knöpfen **Ausweichen** und **Nicht ausweichen** (nur Admins). Ohne eingerichtete KI
   entfällt dieser Weg.

In beiden Fällen muss ein Band einer Serie auf beiden Seiten dieselbe Bandnummer tragen: Deutsche
Ausgaben sind oft in mehr Bände geteilt als das Original.

| Feld am Wunsch | Bedeutung |
| --- | --- |
| `fallback.state` | `suggested`: von der KI genannt, wartet auf eine Entscheidung. `ready`: wird mitgesucht, sobald das gewünschte Buch nichts findet |
| `fallback.book` | Das Buch in der Ausweichsprache (`id`, `title`, `language`) |
| `preferred_book` | Der Wunsch ist ausgewichen: das zuerst gewünschte Buch. `book` und `language` zeigen dann die andere Ausgabe |

Ablauf einer Suche:

- Zuerst das gewünschte Buch. Hat es ein sicheres Release, bleibt alles wie ohne
  Ausweichsprache, und bei Audible wird gar nicht erst nachgesehen.
- Sonst die Ausgabe in der Ausweichsprache, mit ihren eigenen Suchbegriffen. Teilen sich beide
  Bücher einen Suchtext, wird Prowlarr nur einmal gefragt. Ihre Treffer stehen beim selben
  Wunsch und tragen `fallback_language` (in der Trefferliste das Etikett „Ausweichsprache“).
- Automatisch geladen wird ein Treffer der anderen Ausgabe nur, wenn das gewünschte Buch gar
  keinen zulässigen Treffer hat. Gibt es mögliche, aber unsichere Treffer, entscheidet zuerst
  ein Mensch.
- Erst mit dem Download wechselt der Wunsch auf die andere Ausgabe (Verlauf:
  `wish.fell_back`). Schlägt dieser Download fehl, sucht die nächste Suche wieder zuerst das
  zuerst gewünschte Buch (`wish.fallback_undone`).
- Wird keine andere Ausgabe gefunden, sieht AudioARR nach 30 Tagen noch einmal bei Audible
  nach. Ein abgelehnter Vorschlag wird nicht wiederholt.

Kein Ausweichen gibt es für Upgrade-Wünsche, Wünsche mit festgelegter Ausgabe, Bücher, die vor
weniger als 14 Tagen erschienen sind (die bevorzugte Ausgabe ist auf dem Tracker vielleicht
noch nicht angekommen), die Vorabsuche für die Freigabe ohne Admin
([portal.md](portal.md#sichere-treffer-ohne-freigabe)) und Sammel-Releases. Ist die andere
Ausgabe schon in der Bibliothek oder selbst gewünscht, steht das am Wunsch, und geladen wird
nichts. Ein Wunsch für ein Buch, das nicht in der bevorzugten Sprache dessen ist, der es
angefragt hat, weicht nicht aus.

Hat die Person bei der Anfrage selbst gewählt ([Vorgaben](#vorgaben-zur-anfrage),
`fallback_language` am Wunsch), gilt für diesen Wunsch ihre Wahl statt ihrer eigenen oder der allgemeinen Ausweichsprache: `none`
weicht nie aus, `de` oder `en` weicht dorthin aus, auch wenn in den Einstellungen keine
Ausweichsprache steht. Die übrigen Ausnahmen oben gelten weiter. Der gewünschte Sprecher gilt
nur für das zuerst gewünschte Buch, die Fassung für beide.

Gesucht wird ein offener Wunsch weiterhin alle `search.interval_hours` Stunden
([downloads.md](downloads.md)), jedes Mal zuerst in der bevorzugten Sprache.

## Überwachung von Serien und Autoren

Eine überwachte Serie oder ein überwachter Autor bekommt neue Bücher von selbst gewünscht
(`core/monitoring.py`, Job `monitor.check` in `jobs/monitoring.py`).

- **Neu** ist ein Buch, das am Tag des Einschaltens oder später erscheint (Erscheinungsdatum bei
  Audible). Ältere Lücken füllt weiterhin der Serienwunsch („Fehlende Bände wünschen“).
  Ausschalten und wieder Einschalten beginnt neu.
- **Angekündigte** Bücher (Erscheinungsdatum in der Zukunft) stehen schon im Katalog und werden
  am Erscheinungstag gewünscht.
- Übersprungen werden Bücher in der Bibliothek, Bücher, die schon einmal einen Wunsch hatten
  (auch abgebrochen oder abgelehnt: da hat jemand entschieden), Sammelausgaben, Bände ohne
  Position, andere Sprachen und Bücher ohne Erscheinungsdatum.
- Ein neuer Band kommt in den offenen Serienwunsch seiner Serie, wenn es einen gibt. Sonst
  bekommt er einen eigenen Wunsch mit dem Profil der Überwachung (leer: Standardprofil). Urheber
  im Verlauf ist `system`, die Meldung nennt den Grund („neuer Band von …“).
- **Autoren** werden in einer Sprache überwacht. Gefragt wird Audible nach den neuesten 50
  Büchern unter dem Namen (`author=`, neueste zuerst); übernommen werden nur Ausgaben, die den
  Autor genau so nennen und seit dem Einschalten erscheinen. Die ältere Werkliste bleibt
  draußen, damit sie die Bibliothek nicht mit „fehlt“ füllt.
- `monitor.check` läuft beim Start, alle 6 Stunden und nach dem Einschalten. Jede Serie und
  jeder Autor wird höchstens einmal am Tag bei Audible nachgeschlagen (20 Serien und 10 Autoren
  pro Lauf, der Rest folgt im nächsten Lauf). Ist Audible nicht erreichbar, bleibt der Rest für
  den nächsten Lauf.
- Nur Admins schalten die Überwachung (Serienseite, Autorenseite, `monitor` beim Serienwunsch).

## Duplikate und Upgrades

**Duplikate** (`core/wishes.py`, `core/upgrades.py`): Ein Buch in der Bibliothek bekommt keinen
gewöhnlichen Wunsch (409). Kommt ein gewünschtes Buch auf anderem Weg in die Bibliothek (beim
Einlesen gefunden, von Hand zugeordnet), wird der Wunsch erfüllt („Schon in der Bibliothek:
…“), spätestens vor der nächsten Suche. Der Import meldet ein Buch, das schon an anderer Stelle
liegt, als Rückfrage (`already_in_library`, [import.md](import.md#einsortier-prüfung)).

**Upgrades:** Ein *Upgrade-Wunsch* ist ein Wunsch für ein Buch in der Bibliothek
(`wishes.replaces_item_id`). Er sucht ein Release, das nach dem Qualitätsprofil **besser** ist
als der Bibliothekseintrag, und der Import legt es an dessen Stelle.

- Besser heißt, in dieser Reihenfolge: ungekürzt vor gekürzt (wenn das Profil ungekürzt
  bevorzugt), dann das Format nach seinem Platz in der Liste des Profils (nicht aufgeführte
  Formate zählen als schlechtestes), dann nicht unter der Bitraten-Grenze. Ein Release muss
  echt besser sein, sonst wird es mit „Nicht besser als das Vorhandene (MP3, 64 kbit/s)“
  abgelehnt. Ein Release ohne erkennbares Format ist nie besser. Ein Release unter der
  Bitraten-Grenze ersetzt nie ein Buch, das darüber liegt, auch nicht für ein besseres Format.
  Nennt ein Release keine Bitrate, wird sie aus seiner Größe und der Laufzeit der Ausgabe
  geschätzt; bei gleichem Format gewinnt nur ein Release, dessen Bitrate bekannt ist und die
  Grenze erreicht.
- **Nachrüsten bis** (Grenze im Qualitätsprofil, wie der Cutoff in Radarr):
  `upgrade_until_format` nennt das Format, ab dem ein Buch gut genug ist; dieses Format und
  alle, die in der Liste darüber stehen, zählen dann gleich. Leer: nur das erste Format.
  `upgrade_until_bitrate_kbps` ist die Bitrate, ab der ein Buch gut genug ist. Leer: die
  Mindest-Bitrate des Profils.
- Ein Eintrag **erfüllt das Profil**, wenn er die Grenze erreicht: nicht gekürzt, das Format
  der Grenze oder ein besseres, nicht unter der Bitraten-Grenze. Dafür gibt es keinen
  Upgrade-Wunsch (409), und ein offener wird vor der nächsten Suche erfüllt.
- Bitrate des Eintrags: Größe der Audiodateien geteilt durch die Laufzeit. Gekürzt: aus der
  Ausgabe, der der Eintrag zugeordnet ist.
- Ist der Eintrag gekürzt, sucht der Upgrade-Wunsch die beste **ungekürzte Ausgabe** derselben
  Art (Lesung oder Hörspiel) aus dem Katalog und ist auf sie festgelegt. Sonst fände die Suche
  dasselbe gekürzte Buch wieder.
- Ein Release, das für das Buch **schon einmal geladen** wurde, wird abgelehnt („Für dieses
  Buch schon einmal geladen“), damit ein Upgrade nicht dasselbe Release im Kreis lädt. Ersatz
  nach einer Problem-Meldung ist davon ausgenommen.
- **Von Hand** („Besser suchen“ in den Buchlisten und auf der Seite „Qualität nachrüsten“,
  `POST /wishes` mit `upgrade`) für jedes Buch in der Bibliothek, das sein Profil nicht
  erfüllt, nur Admins. Profil: das, mit dem das Buch importiert wurde, sonst das
  Standardprofil, außer es wird eins gewählt.
- **Von selbst** nach einem Import, der sein Profil nicht erfüllt, wenn das Profil Upgrades
  erlaubt (`allow_upgrades`). Nur für Bücher, die AudioARR selbst importiert hat. Urheber im
  Verlauf ist `system`.
- **Von selbst für die ganze Bibliothek** (`upgrades.automatic`, aus): siehe
  [Qualität nachrüsten](#qualität-nachrüsten).
- Upgrade-Wünsche sucht die regelmäßige Suche höchstens **einmal pro Woche**, damit Bücher, die
  es nur als MP3 gibt, nicht das Suchkontingent bei MyAnonamouse aufbrauchen.
- Das Einlesen der Bibliothek erfüllt Upgrade-Wünsche nicht: Das Buch ist ja da.
- Beim Import zieht der alte Ordner nach `<Bibliothek>/.audioarr-recycle/<Zeit>-<Kennung>/`
  ([import.md](import.md#3-ausführen-execute_import)) und bleibt dort, bis der
  [Papierkorb geleert](bibliothek.md#papierkorb-leeren) wird. Das neue Buch
  kommt **in denselben Ordner**: Audiobookshelf erkennt einen Eintrag zuerst am Pfad, also
  bleibt es derselbe Eintrag mit Hörfortschritt, Lesezeichen und Sammlungen. Nur wenn das
  Vorhandene eine einzelne Datei ohne eigenen Ordner ist, legt das Namensschema den Platz
  fest; dann verschwindet der alte Eintrag aus AudioARR, und Audiobookshelf zeigt ihn als
  fehlend, bis jemand fehlende Einträge entfernt.

### Qualität nachrüsten

Die Automatik (`jobs/upgrades.py`, Job `upgrades.scan`, stündlich) sieht die ganze Bibliothek
durch, auch Bücher, die AudioARR nicht selbst importiert hat, und ersetzt, was unter der Grenze
seines Profils liegt. Sie ist aus, bis `upgrades.automatic` eingeschaltet wird
([einstellungen.md](einstellungen.md)).

- **Erst nachschlagen, dann wünschen:** Pro Buch fragt sie die Indexer einmal, ohne etwas zu
  speichern (`probe_upgrade`). Nur wenn es ein Release gibt, das sicher dieses Buch ist und
  besser als das Vorhandene, legt sie einen Upgrade-Wunsch an („Qualität nachrüsten“, Urheber
  `system`) und reiht dessen Suche ein. So füllt sich die Wunschliste nicht mit Büchern, für
  die es nichts Besseres gibt.
- **Wenig auf einmal:** höchstens `upgrades.books_per_day` Bücher in 24 Stunden (5), über den
  Tag verteilt (pro Lauf ein Vierundzwanzigstel, aufgerundet). Jedes Nachschlagen zählt zu
  `search.max_searches_per_hour`; die Automatik hört auf, sobald nur noch die Hälfte der
  Stunde frei ist, damit Wünsche von Menschen nicht warten. Sie läuft nicht, solange
  `search.automatic` aus ist oder Prowlarr ablehnt (429).
- **Reihenfolge:** zuerst Bücher, die noch nie nachgeschlagen wurden, dann die, deren letzter
  Blick am längsten her ist. Gab es nichts Besseres, kommt das Buch nach
  `upgrades.recheck_days` Tagen (30) wieder dran. Tabelle `upgrade_checks`.
- **Kein Ratio für Vorhandenes** (`upgrades.only_free`, an): Upgrades, die AudioARR von selbst
  anstößt (nach einem Import oder aus der Automatik), laden nur Freeleech-Torrents und
  Usenet. Upgrades, die eine Person anstößt, sind nicht eingeschränkt. Der Schutz von
  MyAnonamouse ([mam.md](mam.md)) gilt wie bei jedem automatischen Download.
- **Was die Automatik in Ruhe lässt** (`obstacle`, von Hand geht es trotzdem): Ordner, deren
  Format unbekannt ist oder nicht in der Liste des Profils steht (`format_unknown`, etwa
  FLAC), und gekürzte Bücher, für die der Katalog keine ungekürzte Ausgabe derselben Art
  kennt (`no_unabridged`). Dazu alles, was eine Person ausgenommen hat (`skip`), und Bücher
  mit offenem Wunsch.
- Liegt ein Buch zweimal in der Bibliothek, reicht ein Ordner, der die Grenze erreicht.
- Die Seite **Qualität nachrüsten** (`/library/quality`) zeigt alle Bücher unter der Grenze
  mit Stand, Grund und letztem Blick ([oberflaeche.md](oberflaeche.md)).

## API

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/catalog/search?q=&language=` | Audible durchsuchen, mit `book_id`, offenem `wish` (`id`, `status`, `mine`: selbst angefragt, auch über die Serie) und `owned` pro Treffer. `source` ist `audiobookshelf`, wenn Audible nicht antwortete und die Suche von Audiobookshelf einsprang ([ADR 0002](adr/0002-metadatenquellen.md#umsetzung-ausweichquelle-audiobookshelf-ap-033-18112026)) |
| `GET /api/v1/catalog/series-search?q=&language=&limit=` | Serien zu einem Suchbegriff, aus den Serien der gefundenen Bücher (bis zu 50). Pro Serie `asin`, `name`, `language`, `authors`, `cover_url`, `matches` (Treffer in der Suche), `volumes` (Bände bei Audible), `series_id` und offener Serienwunsch `wish` |
| `GET /api/v1/catalog/series/{asin}` | Alle Bände einer Audible-Serie vor dem Wünschen, mit Zahl der fehlenden Bände. Speichert nichts |
| `GET /api/v1/books/{id}`, `GET /api/v1/series/{id}` | Buch mit Ausgaben, Wünschen und Bibliothekseinträgen; Serie mit Bänden in Lesereihenfolge und `monitoring` |
| `PATCH /api/v1/books/{id}` | Angaben von Hand korrigieren: `title`, `subtitle`, `description`, `release_date`. Nur gesendete Felder ändern sich, `null` leert ein Feld (nicht den Titel). Sprache, Ordnername und Hardcover-ID lassen sich hier nicht ändern |
| `PATCH /api/v1/series/{id}/books/{book_id}` | Bandnummer setzen (`position`: „3“, „2.5“, „1-3“, `null` = keine) und gegen Audible sperren; `locked: false` gibt die Nummer wieder an Audible ab. Antwort: die Serie |
| `POST /api/v1/wishes` | Genau eins von `edition_asin`, `series_asin`, `book_id`, `series_id`; dazu `pin_edition`, `quality_profile_id`, bei Serien `monitor` (neue Bände später auch wünschen), bei `book_id` `upgrade` (besseres Release für ein Buch in der Bibliothek, 409 wenn es das Profil schon erfüllt). Ein Upgrade-Wunsch zeigt in `replaces` Pfad und Qualität des Eintrags. [Vorgaben](#vorgaben-zur-anfrage): `note`, `wanted_version` (`unabridged`, `abridged`), `wanted_narrator`, `fallback_language` (`none`, `de`, `en`); der Wunsch gibt sie in denselben Feldern zurück. `undoable`: die erste Suche und die Nachrichten zur eigenen Anfrage warten 40 Sekunden, damit „Rückgängig“ vorher kommt ([portal.md](portal.md#rückgängig-zurückziehen-wiederherstellen)). `book.asin` nennt die Ausgabe für die Buchseite der Request-App: die festgelegte, sonst die beste |
| `GET /api/v1/upgrades?state=&reason=&q=&limit=&offset=` | Bücher der Bibliothek unter der Grenze ihres Profils, nach Titel: was da ist (`audio_format`, `bitrate_kbps`, `abridged`), warum es nicht reicht (`reasons`: `abridged`, `format`, `bitrate`), die Grenze (`target_format`, `target_bitrate_kbps`, `target_unabridged`), Stand (`state`: `waiting`, `running`, `checked`, `blocked`, `skipped`), `obstacle`, letzter Blick (`checked_at`, `outcome`, `hits`), offener `wish`. Dazu `counts` pro Stand und die Einstellungen der Automatik mit `checked_today`. Nur Admins |
| `PUT /api/v1/upgrades/{library_item_id}/skip` | `skip`: einen Ordner aus der Automatik nehmen oder wieder aufnehmen (204) |
| `POST /api/v1/upgrades/scan` | Jetzt nachschlagen, so weit das Tageslimit reicht, auch bei ausgeschalteter Automatik (202, höchstens einmal eingereiht) |
| `PUT /api/v1/series/{id}/monitoring` | Serie überwachen: `monitored`, `quality_profile_id`. Antwort mit `since` und `checked_at` |
| `PUT /api/v1/authors/{id}/monitoring` | Autor überwachen: `monitored`, `language` (Pflicht beim Einschalten), `quality_profile_id` |
| `POST /api/v1/monitoring/check` | Überwachung jetzt prüfen (202, höchstens einmal eingereiht) |
| `GET /api/v1/wishes?status=` | Wünsche, neueste zuerst, Bände eines Serienwunschs eingebettet. `q` sucht in Titel, Autor, Serie und Person (auch über die Bände eines Serienwunschs), `sort=urgency` stellt voran, was auf Freigabe wartet, dann was einen Eingriff braucht oder fehlschlug, dann was läuft |
| `GET /api/v1/wishes/counts` | Wünsche je Stand, eingegrenzt mit `requested_by` und `q` wie die Liste ([portal.md](portal.md)) |
| `GET /api/v1/wishes/{id}`, `DELETE /api/v1/wishes/{id}` | Anzeigen, abbrechen (ohne `manage_requests`: die eigene Anfrage zurückziehen, solange nichts geladen wird) |
| `POST /api/v1/wishes/{id}/undo`, `POST /api/v1/wishes/{id}/restore` | Die eigene Anfrage gleich nach dem Anfragen zurücknehmen (204) oder das eigene Zurückziehen zurücknehmen (Antwort: der Wunsch), jeweils 30 Sekunden lang ([portal.md](portal.md#rückgängig-zurückziehen-wiederherstellen)) |
| `GET /api/v1/wishes/mine`, `POST /api/v1/wishes/mine/seen` | Zahlen der eigenen Anfragen (`open`, `fresh`, `questions`) und „angesehen“ für `fresh` ([portal.md](portal.md#zahlen-für-die-request-app)) |
| `POST /api/v1/wishes/{id}/approve`, `POST /api/v1/wishes/{id}/reject` | Wunsch eines Nutzers freigeben oder ablehnen ([portal.md](portal.md)) |
| `POST /api/v1/wishes/{id}/fallback` | `{"accept": true}` nimmt die vorgeschlagene Ausgabe in der [Ausweichsprache](#ausweichsprache) an und stellt die Suche ein, `false` lehnt sie ab. 409, wenn kein Vorschlag wartet. Nur Admins |
| `GET/POST/PATCH/DELETE /api/v1/quality-profiles` | Qualitätsprofile. Genau ein Standardprofil; es lässt sich nicht löschen und nicht abwählen, nur ein anderes Profil zum Standard machen |

Die vollständige Beschreibung steht unter `/api/docs`.
