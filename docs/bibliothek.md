# Bibliothek lesen: Ordnerscan und Audiobookshelf

AudioARR kennt den Bestand aus zwei Quellen, die sich gegenseitig prüfen:

| Quelle | Code | Liefert |
| --- | --- | --- |
| Ordner auf der Platte | `core/library/scanner.py` | Was wirklich da liegt: Ordner, Audiodateien, `metadata.json`, Cover |
| Audiobookshelf-API | `integrations/library/audiobookshelf.py` | Was Audiobookshelf daraus gemacht hat: Titel, Serie, Bandnummer |

## Gemeinsamer Schlüssel: der relative Pfad

Dieselbe Bibliothek liegt je nach System unter einem anderen Pfad (auf dem Host
`/srv/media/books`, in Audiobookshelf `/media/books`). Verglichen wird deshalb immer der Pfad
relativ zum Bibliotheksordner, zum Beispiel
`Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens`. Der Scanner liefert ihn als
`rel_path`, Audiobookshelf ebenfalls. Vor dem Vergleich läuft er durch `normalize_rel_path`
(`integrations/library/base.py`), damit Umlaute unabhängig von ihrer Speicherform
übereinstimmen.

## Ordnerscan

`scan_library(root)` geht den Bibliotheksordner durch und beschreibt jeden Buchordner.

**Der Scanner schreibt nie.** Er listet Ordner, liest Dateigrößen und liest `metadata.json`,
sonst nichts. Ein Test überwacht während des Scans jeden Dateizugriff und schlägt fehl, sobald
etwas zum Schreiben geöffnet, angelegt, umbenannt oder gelöscht wird. Alles, was die Bibliothek
verändert, gehört in den Import, nicht hierher.

Erkannt wird das Schema von Audiobookshelf:

```
Autor/Serie/NN - Titel/     Buch in einer Serie
Autor/Titel/                Einzelbuch
Titel/                      Buch ohne Autorenordner
```

- Der erste Ordner mit Audiodateien ist das Buch, alles darunter gehört dazu. Unterordner wie
  `CD1` oder `Disc 2` ergeben also ein Buch, nicht eines pro CD.
- Die Bandnummer steht vorn im Titelordner: `14 - Titel`, `01 - Titel`, `3. Titel`,
  `Band 4 - Titel`, `1.5 - Titel`. Höchstens drei Ziffern, damit eine Jahreszahl nicht als
  Bandnummer gilt. Ohne Serienordner wird keine Bandnummer gelesen.
- Der Sprachzusatz steht am Serienordner: `Percy Jackson (DE)` ergibt die Serie „Percy Jackson“
  auf Deutsch.
- `metadata.json` wird im Format von Audiobookshelf gelesen, einschließlich der Serie als
  `"Das Rad der Zeit #14"`. Steht dort etwas anderes als im Ordnernamen, gewinnt
  `metadata.json`, weil Audiobookshelf es genauso hält. Beide Angaben bleiben einzeln abrufbar
  (`book.folder`, `book.metadata`).
- Versteckte Ordner, Ordner mit einer Datei `.ignore` und verlinkte Ordner werden übersprungen.

Auffälligkeiten brechen den Scan nicht ab, sondern stehen in `result.issues`: Audiodatei direkt
im Bibliotheksordner, Buch tiefer als `Autor/Serie/Titel`, unlesbare `metadata.json`,
unlesbarer Ordner.

Der Scan blockiert, solange er auf die Platte wartet. Aus asynchronem Code wird er mit
`asyncio.to_thread(scan_library, root)` aufgerufen.

## Audiobookshelf

`AudiobookshelfTarget(base_url, token)` setzt die Schnittstelle `LibraryTarget` um:

| Methode | Aufruf in Audiobookshelf |
| --- | --- |
| `test()` | `POST /api/authorize` |
| `list_libraries()` | `GET /api/libraries` |
| `list_items(library_id)` | `GET /api/libraries/{id}/items`, danach `POST /api/items/batch/get` |
| `get_item(item_id)` | `POST /api/items/batch/get` |
| `find_item_by_rel_path(library_id, rel_path)` | wie oben |
| `scan(library_id, force=False)` | `POST /api/libraries/{id}/scan` |

- Das Auslösen eines Scans ist der einzige Aufruf von `LibraryTarget`, der in Audiobookshelf
  etwas anstößt. Alle anderen lesen nur. Was Einträge ändert, steht in eigenen Schnittstellen:
  `LibraryTools` für M4B ([m4b.md](m4b.md)) und `LibraryTags` für die Tags der Anfragenden
  ([unten](#wer-angefragt-hat-tags-in-audiobookshelf)).
- Die Liste einer Bibliothek enthält die Serie nur als Anzeigetext („Name #1, Andere #2“). Der
  lässt sich nicht sicher zerlegen, sobald ein Serienname ein Komma enthält. Deshalb holt der
  Adapter die Einträge immer vollständig, in Gruppen zu 50, und bekommt Serie und Bandnummer
  getrennt.
- Der Verbindungstest verlangt einen Admin-Token, weil nur Admins einen Scan starten dürfen.
  Ein gültiger Token ohne Adminrechte wird mit einer klaren Meldung abgelehnt.
- Der Token wird beim Anlegen des Adapters mit `register_secret` angemeldet und erscheint in
  keiner Logzeile und keiner Fehlermeldung.
- Zu Autoren und Serien liefert `POST /api/items/batch/get` auch deren Kennungen in
  Audiobookshelf. Der Adapter gibt sie mit (`LibraryItem.author_refs`,
  `LibrarySeriesRef.id`), das Einlesen merkt sie sich in `detected.server` (`author_ids`,
  `series[].id`). Daraus baut AudioARR die Links auf Serien- und Autorenseiten
  ([Links in Audiobookshelf](#links-in-audiobookshelf-ap-191)).
- Nach dem Import prüft `find_item_by_rel_path`, ob das Buch mit der richtigen Serie und
  Bandnummer angekommen ist. `scan()` kehrt zurück, sobald Audiobookshelf den Auftrag
  angenommen hat. Der Scan selbst läuft dort im Hintergrund, der Eintrag erscheint also mit
  Verzögerung.

## Wer angefragt hat: Tags in Audiobookshelf

Jedes Buch bekommt in Audiobookshelf einen Tag für jede Person, die es angefragt hat:
„Angefragt von anna“. So sieht man in Audiobookshelf, wer ein Buch wollte, und kann danach
filtern. Einstellungen → Audiobookshelf: „Anfragende als Tag eintragen“
(`audiobookshelf.tag_requesters`, an) und „Text des Tags“ (`audiobookshelf.requester_tag`,
`Angefragt von {name}`; `{name}` ist der Anmeldename, weil der sich nie ändert).

Wer als anfragend zählt (`core/library/request_tags.py`), sobald der Wunsch erfüllt ist:

- Die Person einer Buchanfrage, auch eines Bands einer Serienanfrage. Getaggt wird jeder
  vorhandene Eintrag des Buchs, den Audiobookshelf kennt, nach einem Upgrade also der neue.
- Wurde ein Import auf ein anderes Buch korrigiert, bekommt der Eintrag, den der Import
  gebracht hat, den Tag der Person, deren Wunsch er erfüllt hat, solange er dieses Buch bleibt.
- Alle, die der Anfrage eines einzelnen Buchs folgen („Benachrichtige mich“, auch über die
  Merkliste oder eine Liste), außer wer das wieder ausgeschaltet hat. Wer einer Serienanfrage
  folgt, zählt nicht: Ein Band auf der Merkliste lässt eine Person der ganzen Serie folgen, und
  nichts sagt, welchen Band sie meinte. Solange jede Person nur ihre Bücher sieht, zählt nur,
  wer anfragen darf (`request`): Folgen braucht dieses Recht nicht, und der Tag zeigte ihr das
  Buch.
- Nur Personen mit einer Zeile in `users`. Anfragen mit dem API-Schlüssel und Wünsche, die
  AudioARR selbst angelegt hat, tragen niemanden ein.
- Upgrade-Wünsche tragen niemanden ein, auch nicht, wer ein Problem gemeldet hat: Das Buch war
  schon da, und die Anfrage des Buchs trägt ein. AudioARR erkennt sie auch dann noch, wenn das
  bessere Release in einem anderen Ordner liegt und der Wunsch den alten Eintrag vergessen hat
  (`upgrade_of` im Verlauf).
- Ohne Wunsch, solange jede Person nur ihre Bücher sieht: Bücher, die eine Person
  freigeschaltet hat oder die AudioARR für sie freigeschaltet hat (Tabelle `book_unlocks`), etwa
  Bände, die ihre Serienanfrage übersprungen hat, weil sie schon da oder gewünscht waren
  ([Jede Person sieht nur ihre Bücher](#jede-person-sieht-nur-ihre-bücher)). Was dafür einen Tag
  bekommen hat, behält ihn auch, wenn die Einstellung wieder aus ist.

Der Job `library.tag_requesters` (`jobs/request_tags.py`) liest die Tags der Einträge
(`POST /api/items/batch/get`, in Gruppen zu 50) und hängt die fehlenden an
(`PATCH /api/items/{id}/media` mit `{"tags": [...]}`). Er läuft für alle Bücher beim Start,
alle 30 Minuten und nach jedem Einlesen der Bibliothek, für einzelne Bücher nach jedem Import,
nach dem Nachschlagen, wenn es Ordner mit Büchern verknüpft hat, und nach dem Verschieben,
wenn Audiobookshelf einen neuen Eintrag angelegt hat. Jeder Anlass stellt einen eigenen Lauf
ein, auch wenn gerade einer läuft: Der hat die Wünsche vielleicht schon vor der Änderung
gelesen. Ohne Audiobookshelf oder mit der Einstellung aus tut er nichts.

- **Nur hinzufügen.** Audiobookshelf ersetzt beim Speichern die ganze Liste, also behält
  AudioARR alle Tags, die ein Eintrag hat, genau so (Groß- und Kleinschreibung, Leerzeichen) und
  hängt die neuen hinten an. Direkt vor dem Schreiben liest AudioARR die Tags des Eintrags noch
  einmal, damit einer, der seit dem ersten Lesen dazukam, nicht verloren geht. AudioARR
  entfernt nie einen Tag, auch nicht, wenn eine Anfrage gelöscht wird.
- **Fehlt ein Tag, kommt er wieder.** Ein „Treffer“ in Audiobookshelf, der Angaben
  überschreibt, ersetzt die Tags durch die des Anbieters; ein Tag, der von Hand gelöscht wurde,
  ist ebenfalls weg. Der nächste Lauf setzt ihn wieder, solange die Anfrage besteht. Nach dem
  Import kommt der Lauf für das neue Buch erst nach dem Abgleich, damit der ihn nicht gleich
  überschreibt.
- **Ein falscher Tag bleibt.** War ein Ordner dem falschen Buch zugeordnet, trägt er den Tag
  der Anfrage dieses Buchs auch nach der Korrektur, bis ihn jemand in Audiobookshelf entfernt.
- **Anderer Text:** Neue Tags bekommen den neuen Text, die alten bleiben am Buch. In
  Audiobookshelf unter Einstellungen → Tags lassen sie sich umbenennen; dabei werden sie
  zusammengeführt. Ein eingeschränktes Konto bekommt den neuen Tag ins Recht, sobald die Bücher
  der Person ihn tragen; das Umbenennen in Audiobookshelf ändert die Rechte der Konten nicht.
- Gesehen werden die Tags von allen: Audiobookshelf zeigt allen Nutzern im Filtermenü jeden
  Tag der Bibliothek.
- Audiobookshelf schreibt bei jeder Änderung die `metadata.json` des Eintrags, mit der
  Einstellung „Metadaten beim Eintrag speichern“ in den Buchordner, sonst unter `/metadata`.
  AudioARR schreibt selbst nie Tags in die `metadata.json` (beim Import `"tags": []`, das
  Audiobookshelf übergeht).

Geprüft im Quelltext von Audiobookshelf 2.38.0 (`LibraryItemController.updateMedia`,
`Book.updateFromRequest`, `BookScanner`, `Scanner.quickMatchBookBuilder`), noch nicht gegen
ein echtes Audiobookshelf.

## Jede Person sieht nur ihre Bücher

Einstellungen → Audiobookshelf: „Jede Person sieht nur ihre Bücher“
(`audiobookshelf.only_own_books`, aus; braucht „Anfragende als Tag eintragen“). Dann sieht das
verknüpfte Audiobookshelf-Konto ([portal.md](portal.md#audiobookshelf-konten-ap-173)) jeder
Person, die in AudioARR kein Admin ist, nur noch die Bücher mit ihrem Tag „Angefragt von …“.
Es bleibt eine Bibliothek: In der Request-App sieht jede Person weiterhin alle Bücher, und was
schon da ist, schaltet sie für sich frei, ohne dass es jemand freigeben muss: mit
„Freischalten“ auf dem Hörbuch in der Request-App (`POST /api/v1/unlocks`,
[oberflaeche.md](oberflaeche.md#ein-hörbuch)).

Ihren Tag bekommt ein Buch, wenn die Person es angefragt hat oder der Anfrage folgt
([Tags](#wer-angefragt-hat-tags-in-audiobookshelf)), oder wenn es für sie freigeschaltet ist
(Tabelle `book_unlocks`, `core/library/unlocks.py`, Migration 0039):

| Grund | Wann |
| --- | --- |
| `button` | „Freischalten“ auf dem Hörbuch in der Request-App (`POST /api/v1/unlocks`, braucht `request`), nur für Bücher in der Bibliothek; ebenso, wenn der Chat-Agent ein Buch anfragt, das schon da ist |
| `series` | Bände, die eine Serienanfrage übersprungen hat, weil sie schon da waren oder jemand anderes sie gewünscht hatte, auch bei einer Serienanfrage über den Chat-Agenten für die Person, die schreibt, ohne „Personen unterscheiden“ für die aus `hermes.user` ([hermes.md](hermes.md#wer-schreibt)) |
| `watchlist` | ein gemerktes Buch, das an seinem Erscheinungstag schon da ist oder das jemand anderes gewünscht hat |
| `list` | Bücher einer Liste (Goodreads, Hardcover, Audible), die schon da sind, bei einer Liste zum Anfragen auch die, die jemand anderes gewünscht hat; nur wenn die Person anfragen darf |
| `listened` | was das Konto in Audiobookshelf angefangen oder gehört hat, vor der ersten Einschränkung und danach; ein gehörter Podcast bekommt den Tag ohne Zeile |

- Ein gewünschtes Buch bekommt den Tag, sobald es in der Bibliothek ist. „Ja, jetzt hören“ auf
  die Rückfrage „Ist schon in der Bibliothek“ erfüllt die eigene Anfrage, der Tag kommt sofort,
  auch mit der Antwort über den Chat-Agenten.
- Freischaltungen braucht niemand freizugeben, und AudioARR nimmt keine zurück, außer mit
  „Rückgängig“ direkt nach einer Serienanfrage: Dann sind auch die Bände wieder gesperrt, die
  sie freigeschaltet hat. Ihr Tag kommt deshalb erst, wenn „Rückgängig“ vorbei ist.
- Freischaltungen zählen nur, solange die Einstellung an ist; ausgeschaltet kommen für sie keine
  Tags mehr dazu. Die schon geschriebenen bleiben an den Büchern (AudioARR entfernt nie einen
  Tag), der Tag sagt dann also nicht mehr nur, wer angefragt hat.
- „Benachrichtige mich“ braucht kein Recht zum Anfragen und schaltet nichts frei: An einem Band
  der Serienanfrage einer anderen Person zählt es für den Tag gar nicht, an der Anfrage eines
  einzelnen Buchs nur für Personen, die anfragen dürfen. Ist das Buch da, schaltet die Person
  es selbst frei.
- Freischaltungen gibt es erst ab dieser Version: Was vorher auf der Merkliste, aus einer Liste
  oder in einer Serienanfrage als schon da übersprungen wurde, schaltet die Person selbst frei.

Der Job `users.limit_abs` (`jobs/abs_access.py`, Regeln in `core/library/abs_access.py`)
läuft beim Start, alle 10 Minuten und gleich nach dem Ändern der beiden Schalter oder des
Tag-Textes:

- Er liest die Konten (`GET /api/users`) und gleicht damit zuerst die Verknüpfungen ab wie
  `users.link_abs` ([portal.md](portal.md#audiobookshelf-konten-ap-173)), das nur stündlich
  läuft: Ein Konto, das wieder aktiv ist, bekommt seine Verknüpfung zurück, bevor er
  entscheidet, was es sieht.
- Dann stellt er bei jedem verknüpften Konto „Zugriff auf alle Schlagwörter“ aus und den Tag der
  Person als zugänglich ein (`PATCH /api/users/{id}` mit
  `{"permissions": {"accessAllTags": false, "selectedTagsNotAccessible": false},
  "itemTagsSelected": [...]}`). Audiobookshelf behält dabei alle anderen Rechte. Vor dem Taggen
  und direkt vor dem Schreiben liest er das Konto noch einmal (`GET /api/users/{id}`), damit
  eine Änderung, die ein Admin seitdem in Audiobookshelf gemacht hat, nicht verloren geht. Hat
  jemand das Konto während des Taggens wieder geöffnet, wartet die Einschränkung auf den
  nächsten Lauf, der vorher wieder alle Bücher der Person taggt.
- **Vorher** schaltet er frei, was das Konto angefangen oder gehört hat, und hängt den Tag an
  jedes Buch der Person und an jeden gehörten Eintrag, auch an einen, den AudioARR keinem Buch
  zuordnet. Erst wenn alle ihn tragen, schränkt er das Konto ein; geht ein Tag nicht, bleibt das
  Konto, wie es ist, und der nächste Lauf versucht es wieder. Auch danach bekommt bei jedem Lauf
  wieder den Tag, was das Konto gehört hat, falls er dort fehlt, auch ein gehörter Podcast.
- **Nur sichere Verknüpfungen:** AudioARR schränkt ein Konto nur ein, wenn ein Admin es von Hand
  verknüpft hat, wenn es den Anmeldenamen der Person trägt oder wenn AudioARR es schon für sie
  eingeschränkt hat (umbenannt seitdem). Ein Konto, das nur über die E-Mail-Adresse verknüpft
  ist, bleibt, wie es ist: In Keycloak kann jede Person ihre Adresse ändern, auch auf die eines
  anderen. Der Lauf nennt solche Personen in seinem Ergebnis (`unsure`); von Hand in der Liste
  der Nutzer gewählt, zählt das Konto.
- **Nie eingeschränkt** werden Konten von Admins in AudioARR (Rolle bei der letzten Anmeldung),
  Admin- und Root-Konten von Audiobookshelf, Konten, die niemandem gehören, und Konten, die ein
  Admin in Audiobookshelf auf „Umkehren“ gestellt hat (alle Bücher außer bestimmten Tags).
- **Deaktiviert:** Ein deaktiviertes Konto bleibt, wie es ist, eingeschränkt oder nicht, auch
  wenn seine automatische Verknüpfung mit der Deaktivierung wegfällt. Ist es wieder aktiv,
  verknüpft der nächste Lauf es wieder, und es gilt die Einstellung. Hat die Person inzwischen
  ein anderes Konto, gibt AudioARR das alte frei; ist es gelöscht, vergisst AudioARR es.
- **Von einem Admin gewählte Tags bleiben:** Sieht ein Konto schon nur Bücher mit „Kinder“,
  kommt der Tag der Person dazu.
- **Wieder geöffnet:** Stellt jemand in Audiobookshelf „Zugriff auf alle Schlagwörter“ wieder an,
  schränkt der nächste Lauf das Konto wieder ein, solange die Einstellung an ist.
- **Anderer Text des Tags:** Der neue Tag ersetzt den alten im Recht, sobald die Bücher der
  Person ihn tragen.
- **Zurück:** Ist die Einstellung aus, wird die Person Admin in AudioARR, wird ihr Konto Admin in
  Audiobookshelf, fällt die Verknüpfung weg („Kein Konto“ in der Liste der Nutzer, nicht durch
  eine Deaktivierung) oder geht sie auf ein anderes Konto über, nimmt AudioARR seinen Tag aus
  dem Recht des Kontos, das es eingeschränkt hat. Ein Konto ohne weitere Tags sieht wieder alle Bücher. AudioARR nimmt nur
  zurück, was es selbst gesetzt hat: Eine Einschränkung, die ein Admin in Audiobookshelf
  eingestellt hat, bleibt, auch wenn sie den Tag der Person enthält. Die Tags an den Büchern
  bleiben. Welches Konto AudioARR mit welchem Tag eingeschränkt hat, steht in
  `users.abs_limited_tag` und `users.abs_limited_account`.
- Jede Änderung steht in der Historie (`user.abs_limited`, `user.abs_freed`).

Ein Konto, das alles sehen soll: in AudioARR „Kein Konto“ wählen (dann fehlen dieser Person die
Empfehlungen aus dem Hörverlauf) oder es in Audiobookshelf zum Admin machen.

In der Request-App steht an Büchern der Bibliothek `locked` (`GET /catalog/search` und die
anderen Treffer, auch für eine andere Ausgabe desselben Buchs), wenn das Konto der Person sie
nicht zeigt. Solange ein Buch gesperrt ist, fehlt sein Link „In Audiobookshelf öffnen“
(`library_url` ist `null`), auch an den Anfragen anderer, die die Person sehen darf, und an
Meldungen; `POST /unlocks` antwortet mit dem Link. Auf dem Hörbuch steht dann für alle, die
anfragen dürfen, „Freischalten“ statt „Jetzt hören“, danach „Jetzt hören“ mit diesem Link; Cover
und „Weiterhören“ sagen „In der Bibliothek“ statt „Bereit zum Hören“
([oberflaeche.md](oberflaeche.md#ein-hörbuch)). Wer der Anfrage eines Buchs folgt, das die
Person nicht sieht, bekommt statt „ist jetzt in der Bibliothek“ mit Link die Nachricht, dass sie
es in Audiobookshelf sieht, sobald sie es in AudioARR freischaltet.

Grenzen:

- Das Recht gilt in Audiobookshelf für jede Bibliothek, auch für Podcasts: Ein eingeschränktes
  Konto sieht auch dort nur Einträge mit seinem Tag. Gehörte Podcasts bekommen ihn; einen
  anderen Podcast kann die Person in AudioARR nicht freischalten.
- Cover sind in Audiobookshelf ohne Anmeldung abrufbar, und das Filtermenü zeigt allen jeden Tag
  der Bibliothek, also auch, wer was angefragt hat.
- Benennt jemand einen Tag in Audiobookshelf um oder löscht ihn, bleibt er in den Rechten der
  Konten stehen. AudioARR setzt den Tag an den Büchern wieder, solange die Anfrage besteht.
- `locked` und die fehlenden Links kennen nur die Einschränkung, die AudioARR gesetzt hat. Hat
  ein Admin ein Konto in Audiobookshelf selbst auf bestimmte Tags beschränkt, ist in der
  Request-App nichts gesperrt, und ihre Links führen auch zu Büchern, die das Konto nicht
  öffnet. Umgekehrt gilt ein Buch, das ein Admin der Person über einen eigenen Tag zeigt, in der
  Request-App trotzdem als gesperrt.

Geprüft im Quelltext von Audiobookshelf 2.38.0 (`UserController.update`, `User.permissions`,
`User.checkCanAccessLibraryItemWithTags`, `User.toOldJSONForBrowser`, `AccountModal.vue`),
noch nicht gegen ein echtes Audiobookshelf.

## Links in Audiobookshelf (AP-191)

„In Audiobookshelf öffnen“ führt Nutzer direkt zum Buch, zur Serie oder zum Autor
(`core/library/links.py`).

| Ziel | Adresse | Woher die Kennung kommt |
| --- | --- | --- |
| Buch | `<Adresse>/item/<Kennung>` | `library_items.abs_item_id`, gesetzt beim Import und beim Einlesen. Bei mehreren Einträgen eines Buchs der neueste, der nicht fehlt: Nach einem Upgrade oder einer M4B-Umwandlung zeigt der Link auf den aktuellen |
| Serie | `<Adresse>/library/<Bibliothek>/series/<Kennung>` | `detected.server.series[].id` eines Buchs der Serie mit gleichem Namen, ab dem nächsten Einlesen |
| Autor | `<Adresse>/author/<Kennung>` | `detected.server.author_ids` eines Buchs des Autors mit gleichem Namen, ab dem nächsten Einlesen |

- **Adresse** ist Einstellungen → Audiobookshelf → „Öffentliche Adresse“
  (`audiobookshelf.public_url`), leer die „Interne Adresse“ (`audiobookshelf.url`), über die
  AudioARR mit Audiobookshelf spricht. Die ist oft eine interne, die
  Nutzer von außen nicht erreichen.
- Audiobookshelf liefert seine Seiten unter `/audiobookshelf` aus (`ROUTER_BASE_PATH`, der
  einzige unterstützte Unterordner). Hat die Adresse keinen Pfad, hängt AudioARR
  `/audiobookshelf` an; eine Adresse mit Pfad wird so genommen, wie sie ist.
- Ohne Adresse oder ohne Kennung gibt es keinen Link. Der Link eines Buchs erscheint erst, wenn
  der Wunsch erfüllt ist, also Audiobookshelf das Buch zeigt.
- Wo die Links stehen: Stand einer Anfrage (`progress.library_url`, bei Serienwünschen die
  Serie), Treffer der Suche und Serienvorschau (`library_url`), Serien- und Autorenseite der
  Bibliothek, jedes Buch der Bibliothek, das Audiobookshelf zeigt (Bücherliste, Bände einer
  Serie, Einzelbände eines Autors, Kalender: `library_url` an `/library/books`,
  `/library/authors/{id}` und `/library/calendar`), E-Mail „ist da“ an Wünschende.
- Ob die Apps von Audiobookshelf auf dem Handy solche Links selbst öffnen, ist offen. Bisher ist
  davon auszugehen, dass sie im Browser landen.

## Bestand einlesen (AP-060)

Der Job `library.sync` bringt die vorhandene Bibliothek in die Datenbank. Er läuft beim Start,
alle sechs Stunden und auf Knopfdruck (`POST /api/v1/inventory/scan`). Code:
`core/library/inventory.py` (Datenbankarbeit), `jobs/library.py` (Ablauf).

1. **Ordner lesen** mit dem Scanner, dazu die Einträge aus Audiobookshelf, falls eingerichtet.
   Für jeden Buchordner gibt es eine Zeile in `library_items`, Schlüssel ist der relative Pfad.
   Neue Ordner bekommen `managed = false`: AudioARR hat sie nicht angelegt und ändert sie nie.
   Was Ordnernamen, `metadata.json` und Audiobookshelf sagen, steht in `detected`.
2. **Verschwundene Ordner** werden als `is_missing` markiert und beim nächsten Fund wieder
   zurückgesetzt. Findet ein Lauf gar kein Buch, obwohl welche bekannt sind, markiert er nichts:
   Eine nicht eingehängte Freigabe sieht genau so aus.
3. **Unbekannte ASINs nachschlagen.** Hat ein Ordner eine ASIN (aus `metadata.json` oder
   Audiobookshelf), die der Katalog nicht kennt, holt der Job die Ausgabe bei Audible, 25 pro
   Lauf. Bleiben mehr übrig, stellt er gleich den Job `library.lookup` ein: Der schlägt Paket für
   Paket alle übrigen ASINs nach und ordnet nach jedem Paket zu, im Takt der Audible-Grenzen
   (3 Anfragen pro Sekunde). Antwortet Audible nicht, hört er auf und sagt warum; der nächste
   Lauf macht weiter. Kennt Audible eine ASIN nicht, merkt sich der Job das und fragt nicht
   wieder. „Alle mit ASIN zuordnen“ auf der Seite „Ordner ohne Buch“ startet denselben Job von
   Hand und versucht dabei auch die gescheiterten ASINs noch einmal.

   **Falsche ASIN** (`core/library/wrong_asin.py`): Kennt Audible die ASIN nicht, gehört sie zu
   einem Buch in einer Sprache, die AudioARR nicht verwaltet, oder in einer anderen Sprache als
   der Ordner („(DE)“, aber die englische Ausgabe), kann sie nicht stimmen. Dann sucht der Job
   bei Audible nach Titel und erstem Autor des Ordners in dessen Sprache und nimmt die Ausgabe
   mit gleichem Titel, gleichem Autor, gleicher Sprache und gleicher Bandnummer, ungekürzte
   Lesung zuerst. Beispiel: „Tobias Vandermeer/Die Leuchtfeuer Trilogie (DE)/01 - Leuchtfeuer“ mit
   der ASIN von „El segundo faro“. In `detected.asin_replaced` steht die falsche ASIN, die
   gefundene und was Audible zur falschen sagt; zugeordnet wird über die gefundene, aber nicht
   als sicher (die Prüfung schlägt keinen sicheren Umzug vor). Findet die Suche nichts, sagt
   `lookup_failed` warum, und die falsche ASIN wird nicht mehr zum Zuordnen angeboten. Kennt
   Audible das Buch nur in einer anderen Sprache und nennt der Ordner keine, steht
   `other_language` dabei. Wer das Nachschlagen scheitern lässt, stempelt die Meldung mit
   `detected.lookup_revision` (`LOOKUP_REVISION` in `core/library/inventory.py`). Eine Meldung
   ohne diesen Stempel stammt aus einer Version vor der Suche („ist weder Deutsch noch
   Englisch“, „Audible kennt die ASIN nicht“): Sie sagt nichts darüber, was die Suche fände,
   und der Ordner wird einmal neu nachgeschlagen. Neue Meldungen fragt der Job nicht wieder.
4. **Zuordnen** zum Katalog, in dieser Reihenfolge: über die ASIN, sonst über gleiche Serie und
   Bandnummer, sonst bei Büchern ohne Serie über gleichen ersten Autor und Titel. Passen zwei
   Bücher gleich gut, bleibt der Ordner unzugeordnet. Die Ordnernamen gehen in den Katalog
   zurück (nur leere Felder), damit neue Bände im vorhandenen Serienordner landen.
5. **Wünsche schließen.** Ist ein Buch mit offenem Wunsch (`pending` oder `not_found`) schon
   in der Bibliothek, wird der Wunsch erfüllt: „Schon in der Bibliothek: …“. Wünsche mit
   laufendem Download oder Import bleiben unberührt, Upgrade-Wünsche auch.
6. **Alle Bände der Serien holen**, von denen ein Band in der Bibliothek ist. Höchstens zehn
   Serien pro Lauf, jede Serie höchstens einmal pro Woche (`series.volumes_checked_at`). Danach
   wird noch einmal zugeordnet, weil Ordner ohne ASIN jetzt über Serie und Band passen können.
7. **Offene Ordner selbst zuordnen**, siehe [unten](#ordner-ohne-buch-automatisch-zuordnen).

Audiobookshelf darf fehlen oder nicht erreichbar sein: Die Ordner werden trotzdem gelesen, schon
bekannte Kennungen aus Audiobookshelf bleiben erhalten. Ist der Bibliotheksordner nicht lesbar,
bricht der Lauf ab, ohne etwas zu ändern.

### Ordner ohne Buch automatisch zuordnen

Einstellung `library.auto_match` („Ordner automatisch einem Buch zuordnen“, ab Werk an). Code:
`core/library/automatch.py` und `split_books.py`. Zugeordnet wird nur, was sicher ist.

- **Suche bei Audible.** Titel und erster Autor des Ordners, in seiner Sprache; passt nichts und
  hat der Ordner eine Serie, noch Serie und Titel. Ein Treffer zählt, wenn Titel,
  ein Autor, Sprache und Bandnummer passen und, wo beide bekannt sind, die Länge (Abstand
  höchstens 10 %, mindestens 10 Minuten). Wie die Serie bei Audible heißt, ist dafür egal. Passen
  Lesung und Hörspiel, gekürzt und ungekürzt oder zwei Sprachen gleich gut, bleibt der Ordner
  offen.
- **Folgen langer Serien.** Heißt die Serie bei Audible wie die des Ordners („???“ gilt als
  „Fragezeichen“), darf ihr Name vor dem Titel stehen: „<Serie> und der …“ passt zu „und der …“.
  Bei einem Hörspiel, das in Serie, Bandnummer und Titel übereinstimmt, darf außerdem der Autor
  abweichen, denn die Folgen schreiben verschiedene Leute. Nennt der Ordner keine Bandnummer,
  genügen Serie und Titel. Die Bandnummer allein genügt nie.
- **Andere Fassung, anderer Titel.** Heißt ein Buch bei Audible nur ähnlich („<Sprecher> liest
  <Titel>“, „Sommerkalender - <Titel>“) oder trägt der Ordner ein „Teil 01“, obwohl er alles
  enthält, zählt der Treffer, wenn er genau so lang ist wie der Ordner (Abstand höchstens 2 %,
  mindestens 2 Minuten) und Serie oder Autor passen. So findet ein Ordner auch die Lesung, wenn
  das Hörspiel mit demselben Titel zuerst kommt.
- **Bücher in Teilen.** Audible verkauft manches lange Buch als „<Serie> 1“ und „<Serie> 2“
  (Band 1.1 und 1.2), ohne den Titel des Buchs zu nennen. Hat der Ordner eine Serie mit
  Bandnummer, sucht AudioARR deshalb auch nach Serie und Autor und nimmt den Teil, zu dessen
  Länge der Ordner passt. Die Länge muss dafür bekannt sein: Sie kommt aus Audiobookshelf, sonst
  aus den Dateien des Ordners. Passen zwei Teile, entscheidet ein „Teil 2“ im Ordnernamen, sonst
  niemand. Ein einzelnes „1.5“ gilt nicht als Teil. Ist der Ordner so lang wie alle Teile
  zusammen, enthält er das ganze Buch: Dann wird es angelegt, siehe unten.
- **KI.** Was die Suche offen lässt, prüft Job `ai.library_match` mit der
  [KI-Prüfung](ki.md#bestand-prüfen-up-26), falls ein Anbieter eingerichtet ist, ein paar Ordner
  zur Zeit und im Rahmen der Grenzen der KI. Übernommen wird nur eine Antwort mit hoher
  Sicherheit, bei der außerdem Sprache, ein Autor, Länge, Bandnummer und Serie oder Titel
  passen. Ein anderes Buch desselben Autors wird so nie zugeordnet. Schlägt eine Prüfung fehl,
  wird sie nach sechs Stunden wiederholt; nach drei Fehlschlägen geht es ohne die KI weiter.
- **Bücher, die Audible nicht hat, legt AudioARR an** (`core/library/unsold.py`). Die Angaben
  kommen von der Deutschen Nationalbibliothek, sonst von Hardcover (falls eingeschaltet), wenn
  dort Titel und Autor des Ordners passen. Kennt keine der beiden das Buch, sieht es sich erst
  die KI an, falls eine eingerichtet ist, danach genügen die Angaben des Ordners. Serie und Band
  kommen immer aus dem Ordner. Gehört die Bandnummer bei Audible einem Buch mit anderem Titel und
  deutlich anderer Länge, wird das Buch ohne Nummer angelegt. Nennen die ISBN und die KI beide
  die andere Sprache als der Serienordner, gilt diese: In „<Serie> (DE)“ kann ein englischer Band
  liegen. Antwortet eine Quelle nicht, versucht es der nächste Lauf wieder.

„So lassen“ in der [Prüfung der Bibliothek](#bibliothek-prüfen-up-24) betrifft nur, wo ein Ordner
liegt. Ein Buch bekommt er trotzdem.

Offen bleibt ein Ordner nur, wenn etwas nicht zusammenpasst. Die Seite „Ordner ohne Buch“ nennt
dann den Grund (`open_reason`, in `detected.auto_match.why`):

| Grund | Beispiel |
| --- | --- |
| Die Länge passt weder zu einem Teil noch zum ganzen Buch, oder sie ist nicht lesbar | Teile von 10:24 und 14:34 Stunden, der Ordner ist 8 Stunden lang |
| Audible führt die Bandnummer unter einem anderen Titel, und die Länge passt oder ist nicht lesbar | Ordner „12 - Der Lotse“, Band 12 heißt dort „Die Hafenmeisterin“ |
| Audible führt ein ähnliches Buch desselben Autors | „Der alte Lotse“ statt „Der Lotse“ |
| Der Titel passt, die Länge nicht, oder es gibt mehrere passende Fassungen | Lesung und Hörspiel mit gleichem Titel |
| Die Sprache ist weder am Ordner noch über eine Quelle erkennbar | Ordner ohne „(DE)“, keine Quelle kennt das Buch |
| Die KI vermutet eine Ausgabe bei Audible, die die Prüfungen nicht besteht | |
| Im Katalog steht an dieser Stelle der Serie schon ein anderes Buch | |

Zugeordnete Ordner stehen im Verlauf („Automatisch zugeordnet: …“, „Automatisch angelegt: …“).
Die Prüfung der Bibliothek wertet eine solche Zuordnung nicht als sicher, es wird also nichts
deswegen verschoben; von Hand lässt sie sich jederzeit ändern. Ein Ordner wird einmal gesucht und
einmal geprüft. „Alle automatisch zuordnen“ auf der Seite „Ordner ohne Buch“ sucht die offenen
Ordner noch einmal.

## Bücher, die Audible nicht hat

AudioARR legt solche Bücher nach dem Einlesen selbst an, siehe
[oben](#ordner-ohne-buch-automatisch-zuordnen). Von Hand geht es auch, etwa für einen Ordner, der
offen geblieben ist.

Zeigt die Suche bei Audible auf „Ordner ohne Buch“ das Buch nicht (kein Treffer trägt den Titel
des Ordners oder gehört zur Suche, auch wenn andere Bücher des Autors erscheinen), fragt AudioARR
mit denselben Suchwörtern weitere Quellen: immer die Deutsche Nationalbibliothek
(`services.dnb.de`, ohne Anmeldung) und Hardcover, wenn es in den Einstellungen eingeschaltet ist
und ein Token hat. Sonst fragt ein Knopf sie auf Wunsch. Code:
`core/library/other_sources.py`, `integrations/metadata/dnb.py`.

„Ohne Audible anlegen“ erzeugt das Buch aus den Angaben des Ordners (Titel, Autor, Serie, Band,
Sprache aus Ordnernamen, `metadata.json` und Audiobookshelf), „Übernehmen“ an einem Treffer aus
dessen Angaben, Serie und Band des Ordners gehen dabei vor. Vor dem Anlegen lässt sich alles
ändern. Der Ordner ist danach zugeordnet und wird wie jeder andere geprüft und umsortiert. Gibt
es das Buch im Katalog schon (gleiche Serie und Bandnummer oder gleicher Titel und erster Autor),
bekommt der Ordner dieses Buch. Das neue Buch hat keine ASIN. Cover der Nationalbibliothek werden
nicht übernommen, weil sie nicht zu deren freien Daten gehören.

## Papierkorb

Ordner ohne Buch, etwa Bücher in einer anderen Sprache als Deutsch oder Englisch, lassen sich
auf „Ordner ohne Buch“ in den Papierkorb legen (Filter „Nur andere Sprachen“). Der Papierkorb ist
der Ordner `.audioarr-papierkorb` in der Bibliothek, darin eine `.ignore`-Datei: Audiobookshelf
und das Einlesen übergehen ihn. Der Buchordner wird nur umbenannt (`.audioarr-papierkorb/<alter
Pfad>`), wie beim Umsortieren: nichts wird kopiert oder gelöscht, Hardlinks zu seedenden
Downloads bleiben. Leer gewordene Autorordner verschwinden. „Zurückholen“ benennt ihn an den
alten Platz zurück, bis der Papierkorb [geleert](#papierkorb-leeren) wird. In Audiobookshelf
erscheint das Buch nach dem Verschieben als fehlend, bis es dort entfernt oder zurückgeholt
wird. Code: `core/library/trash.py`.

Auch ein zugeordneter Ordner kann in den Papierkorb kommen: als doppelter Ordner, siehe
[Doppelte Hörbücher](#doppelte-hörbücher). Nach dem Zurückholen wird die Bibliothek neu geprüft,
damit der Ordner wieder mit seinem Zustand auf „Bibliothek prüfen“ steht.

Und ein Ordner kann über den Chat-Agenten gelöscht werden, nach Rückfrage und nur mit „Löschen
erlauben“ ([hermes.md](hermes.md#löschen)): Dann kommen alle Ordner des Buches in den Papierkorb,
der Eintrag bekommt `is_missing` und `detected["trashed"]` mit `reason: "deleted"`, das Protokoll
das Ereignis `library.deleted`. Die Überwachung von Serien und Autoren fragt ein so gelöschtes
Buch nicht von selbst neu an. Code: `core/library/deletion.py`.

### Papierkorb leeren

Die Bibliothek hat zwei Papierkörbe: `.audioarr-papierkorb` für weggelegte Ordner und
`.audioarr-recycle` für [ersetzte Fassungen](import.md) und die Originale von
[M4B-Umwandlungen](m4b.md). Einmal am Tag (und beim Start) löscht AudioARR endgültig, was dort
länger als 30 Tage liegt. Die Zahl steht unter Einstellungen → Bibliothek
(`library.trash_days`); bei 0 löscht es nichts.

- Gezählt wird ab dem Tag, an dem etwas in den Papierkorb kam, nicht nach dem Alter der Dateien,
  denn beim Umbenennen behalten sie ihr altes Datum. Bei ersetzten Fassungen steht der Zeitpunkt
  im Ordnernamen, bei weggelegten Ordnern in der Datenbank, sonst zählt die letzte Änderung des
  Ordners oder eines Ordners darin.
- Danach verschwindet der Eintrag von der Seite, „Zurückholen“ gibt es dafür nicht mehr. Dasselbe
  gilt für Ordner, die jemand von Hand aus dem Papierkorb gelöscht hat. Ein über den
  Chat-Agenten gelöschtes Buch bleibt trotzdem gelöscht.
- Was schon länger als diese Zeit im Papierkorb liegt, wenn die Einstellung neu dazukommt, geht
  beim ersten Lauf.
- Ein Hardlink zu einem seedenden Download verliert dabei nur seinen Namen im Papierkorb, die
  Dateien des Downloads bleiben.

Code: `core/library/emptying.py`, `jobs/trash.py`. Das Protokoll bekommt
`library.trash_emptied` mit den gelöschten Ordnern.

## Doppelte Hörbücher

Die Seite „Doppelte Hörbücher“ (`/library/duplicates`) zeigt Bücher, die mehrfach in der
Bibliothek liegen. Gesucht wird nur in der Datenbank, also in dem, was das letzte Einlesen
gefunden hat. Zwei vorhandene Buchordner gelten als dasselbe Buch, wenn

| Grund | Wann | Sicher |
| --- | --- | --- |
| `same_book` „Dasselbe Buch“ | Beide Ordner sind demselben Buch im Katalog zugeordnet | ja |
| `other_edition` „Andere Ausgabe“ | Zwei Bücher des Katalogs in einer Sprache, die ein Werk sind: gleicher Haupttitel, ein gemeinsamer Autor, nicht zwei Bände einer Serie; oder dasselbe Werk bei Hardcover. Audible führt manche Ausgaben als eigenes Buch | vermutet |
| `other_language` „Andere Sprache“ | Ein Werk auf Deutsch und Englisch: dasselbe Werk bei Hardcover, derselbe Band einer Serie, die in beiden Sprachen gleich heißt oder als Übersetzung verknüpft ist (`series.original_series_id`), oder gleicher Titel und ein gemeinsamer Autor | vermutet |
| `same_names` „Gleicher Name“ | Mindestens ein Ordner ist keinem Buch zugeordnet, und Ordnernamen, `metadata.json` oder Audiobookshelf nennen für beide dasselbe: dieselbe ASIN, gleicher Titel und Autor, oder derselbe Band derselben Serie | vermutet |

Alles außer `same_book` ist eine Vermutung und so gekennzeichnet. Ein übersetzter Titel wird
ohne eine dieser Verbindungen nicht erkannt: „Der Name des Windes“ und „The Name of the Wind“
heißen verschieden, und Audible verknüpft sie nicht. Bei Serien, die über `original_series_id`
verknüpft sind, zählt derselbe Band nicht als doppelt, wenn die höchste bekannte Bandnummer der
beiden Serien verschieden ist, weil die Übersetzung dann anders geteilt ist.

Ordner, die zusammengehören, bilden eine Gruppe. Pro Ordner stehen Pfad, Sprache, Format,
Bitrate, Größe, Dauer, Zahl der Dateien, Sprecher, gekürzt oder Hörspiel, Serie und Band, seit
wann er in der Bibliothek liegt und wie viele Konten ihn in Audiobookshelf wie lange gehört
haben. Ist Audiobookshelf nicht eingerichtet oder antwortet nicht, steht das oben auf der Seite,
und die Zeile fehlt.

Eine Person entscheidet pro Gruppe:

- **Alle behalten**: kein Duplikat, oder beide sind gewollt (etwa beide Sprachen). Gemerkt wird
  das pro Paar in `detected["duplicates"]` der Ordner (`kept_with`, `kept_by`, `kept_at`). Die
  Gruppe steht dann unter „Behalten“ und kommt erst wieder unter „Offen“, wenn ein weiterer
  Ordner dazukommt oder jemand „Wieder als doppelt zeigen“ wählt.
- **Auswahl behalten, Rest in den Papierkorb**: Die angekreuzten Ordner bleiben, einer oder
  mehrere (etwa eine deutsche und eine englische Fassung), die anderen kommen nach einer
  Rückfrage in den [Papierkorb](#papierkorb). Bleiben mehrere, gelten sie untereinander als
  behalten, wie bei „Alle behalten“, und stehen nicht wieder unter „Offen“. Sind alle
  angekreuzt, gibt es keinen Rest, und die Seite bietet nur „Alle behalten“ an. Gelöscht wird nie. Der Ordner wird nur
  umbenannt, Hardlinks zu seedenden Downloads bleiben, und „Rückgängig“ direkt danach oder
  „Zurückholen“ im Papierkorb unten auf der Seite holt ihn an den alten Platz. Der Eintrag
  bekommt `is_missing` und `detected["trashed"]` mit `reason: "duplicate"` und `kept_item_id`
  (bleiben mehrere: der Ordner mit demselben Buch, sonst mit derselben Sprache), das Protokoll
  das Ereignis `library.duplicate_trashed`. Kommt ein Ordner aus dem Papierkorb zurück, steht er
  wieder als doppelt unter „Offen“.

Vorgeschlagen wird ein Ordner nur, wenn er für sich spricht: der einzige, den jemand gehört hat
(der Hörfortschritt hängt in Audiobookshelf am Eintrag und geht nicht auf einen anderen Ordner
über), sonst der, der nach dem Standard-Qualitätsprofil eindeutig besser ist. Bei zwei Sprachen
gibt es keinen Vorschlag. Die Rückfrage warnt, wenn ein Ordner in den Papierkorb soll, den
jemand gehört hat.

Ein Ordner kann gerade nicht in den Papierkorb, wenn ein Import, eine Umwandlung zu M4B oder ein
Umzug für ihn läuft oder ein Wunsch ein besseres Release für ihn sucht; die Seite nennt den
Grund. Der Aufruf prüft vor dem Verschieben noch einmal, ob die Ordner weiter als dasselbe Buch
gelten und ob jeder Ordner, der bleiben soll, wirklich auf der Platte liegt.

In Audiobookshelf erscheint ein Ordner im Papierkorb beim nächsten Scan als fehlend.
Audiobookshelf behält den Eintrag mit dem Hörfortschritt aller Konten, bis ihn dort jemand
entfernt; AudioARR entfernt in Audiobookshelf nichts. Ein zurückgeholter Ordner wird über seine
Inode wiedererkannt.

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/duplicates?kept=` | Gruppen mit ihren Ordnern, Gründen, Vorschlag und Hörzahlen, dazu wie viele offen und behalten sind. `kept=true` zeigt die behaltenen |
| `POST /api/v1/library/duplicates/keep` | `{"item_ids": [3, 9], "kept": true}` behält alle Ordner einer Gruppe, `kept: false` zeigt sie wieder (204; 409, wenn die Ordner nicht mehr als dasselbe Buch gelten) |
| `POST /api/v1/library/duplicates/resolve` | `{"keep_item_ids": [3, 5], "trash_item_ids": [9]}` behält einen oder mehrere Ordner und legt die anderen in den Papierkorb. Antwort mit `kept`, `trashed` und `failed` pro Ordner; 409, wenn die Ordner keine Gruppe sind, einer gerade beschäftigt ist oder ein Ordner, der bleibt, nicht mehr da ist |

Code: `core/library/duplicates.py`, `api/v1/library_duplicates.py`. Keine Migration.

## Lücken in Serien (AP-061)

Für jede Serie mit mindestens einem Band in der Bibliothek zeigt AudioARR alle Bände mit ihrem
Stand: vorhanden, gewünscht oder fehlend. Sammelbände wie „1-3“ werden angezeigt, zählen aber
nicht als Lücke. Fehlt eine ganze Zahl unterhalb des höchsten bekannten Bands (Audible führt
Band 2 nicht), steht sie unter `unknown_positions`.

Audible führt manche Bücher doppelt: eine ältere Ausgabe mit eigener ASIN und eigenem (oder
keinem) Serieneintrag. Liegt ein Ordner als diese Ausgabe vor, wäre der Band der Serie sonst ein
eigenes Buch ohne Ordner. Deshalb zählt ein Band als vorhanden (`other_edition`), wenn ein
anderes Buch in der Bibliothek dasselbe Werk ist: gleicher Haupttitel (ohne Teil nach dem
Doppelpunkt und ohne Klammern; haben beide einen Teil nach dem Doppelpunkt, muss er auch
gleich sein), gleiche Sprache, ein gemeinsamer Autor, und nicht zwei Bände derselben Serie mit
verschiedener Nummer. Das gilt für die Lücken, die Serien- und Autorenseiten, Serienwünsche
(der Band wird als vorhanden übersprungen) und die Überwachung.

Gewünscht wird mit den vorhandenen Aufrufen: `POST /api/v1/wishes` mit `series_id` wünscht
alle fehlenden Bände, mit `book_id` einen einzelnen.

### Die Seite „Lücken“

`GET /api/v1/gaps` (optional `?language=de|en`) liefert die Serien der Bibliothek, denen etwas
fehlt oder von denen etwas unterwegs ist, fertig zum Anzeigen. Jeder Angemeldete darf lesen:
die Seite gibt es in der Request-App (`/app/gaps`) und als Ansicht „Lücken“ der Bibliothek im
Admin-Bereich, beide zeigen dieselbe Karte je Serie (`lib/library/GapsBoard.svelte`,
`GapSeriesCard.svelte`). Code: `core/library/gaps.py` (Regeln), `api/v1/gaps.py`. Der ältere
Aufruf `GET /api/v1/inventory/gaps` (nur Admins, auch vollständige Serien) bleibt.

Was über die Liste oben hinaus gilt:

- **Lücke oder Fortsetzung:** Ein fehlender Band mit einer Nummer unter dem höchsten
  vorhandenen ist eine Lücke (`hole`), auch vor dem ersten vorhandenen Band. Was danach kommt,
  ist „die Serie geht weiter“. Die Karte nennt beides getrennt („Lücke bei Band 3, 6–8“,
  „Weiter mit Band 12–14“).
- **Sammelband in der Bibliothek:** Liegt „1-3“ vor, gelten die Einzelbände 1 bis 3 als
  vorhanden (`owned_as: omnibus`). Ihre ASINs stehen in `skip_asins` der Serie und gehen beim
  Wünschen der Serie mit, weil der Serienwunsch von Sammelbänden nichts weiß. Ein Sammelband,
  den es nicht einzeln gibt, zählt als ein Band; einer, der nicht vorliegt, ist keine Lücke.
- **Angekündigt:** Ein fehlender Band mit Erscheinungstag in der Zukunft (`announced`) zeigt
  das Datum. Wünschen geht trotzdem, der Wunsch wartet dann wie jeder andere auf den Tag.
- **Ohne Nummer:** Bände ohne Bandnummer stehen in der Liste und lassen sich einzeln wünschen,
  gehören aber nicht zu dem, was der Knopf für die ganze Serie wünscht (`requestable`).
- **Zahlen:** `total` zählt Einzelbände und allein stehende vorhandene Sammelbände, `missing`
  das, was der Knopf wünschen würde, `holes` davon die Lücken. `unchecked` zählt Serien der
  Bibliothek, deren Bände noch nie von Audible geholt wurden: ihre Lücken kennt AudioARR erst
  nach einem der nächsten Abgleiche (zehn Serien je Lauf).
- **Reihenfolge:** Was am wenigsten braucht, steht oben, bei gleich vielen fehlenden Bänden
  die Serie mit Lücken vor der, die nur weitergeht. Serien, von denen alles Fehlende schon
  gewünscht ist, stehen darunter in einem eigenen Abschnitt. Nach einem Klick bleibt eine Karte
  an ihrem Platz, bis die Seite neu geladen wird.

Knöpfe: „Fehlende anfragen“ (im Admin-Bereich „Fehlende wünschen“) legt einen Serienwunsch
mit `series_id` und `skip_asins` an, „Nur die Lücken“ denselben, ohne die Bände nach dem höchsten
vorhandenen. In der Request-App fragen beide `undoable` an, und der Toast „Angefragt“ bietet 6
Sekunden lang „Rückgängig“ ([portal.md](portal.md#in-der-request-app)); im Admin-Bereich gilt der
Wunsch sofort. Im Admin-Bereich lässt sich jeder Band auch einzeln wünschen (`book_id`); in der
Request-App öffnen sein Platz in der Leiste und sein Titel das Hörbuch, angefragt wird dort
([entdecken.md](entdecken.md#anfragen)). Rechte, Freigabe und Grenzen gelten wie überall
([portal.md](portal.md)): die Serienknöpfe brauchen `request_series`, der einzelne Band `request`.
Solange ein Serienwunsch offen ist, zeigt die Karte seinen Stand statt der Serienknöpfe. Bis 40
Bände hat jeder Band einen Platz in der Leiste (vorhanden, gewünscht, Lücke, weiterer Band), längere
Serien zeigen einen Balken.

## Bandnummern von Hardcover (AP-032)

Manche Bände führt Audible ohne Nummer. Ist Hardcover in den Einstellungen eingeschaltet,
fragt der Lauf nach dem Holen der Bände einer Serie Hardcover nach den fehlenden Nummern und
trägt sie ein. Vorhandene Nummern bleiben, wie sie sind. Auf der Serienseite vergleicht
„Mit Hardcover abgleichen“ jederzeit: ergänzte Nummern, abweichende Nummern (nur angezeigt) und
Bücher, die Hardcover in der Serie führt, für die es aber keinen Band im Katalog gibt. Die
Regeln stehen in [ADR 0002](adr/0002-metadatenquellen.md#umsetzung-hardcover-ap-032-18112026).

## Bibliothek prüfen (UP-24)

Nach jedem Einlesen (und auf Knopfdruck) prüft AudioARR jeden Buchordner gegen das Namensschema
aus den Einstellungen (`library.series_folder_template`, `library.standalone_folder_template`,
Standard `{author}/{series} ({language})/{position} - {title}` und `{author}/{title}`). Code:
`core/library/layout.py` (Regeln, ohne Datenbank und Platte), `core/library/review.py`
(Datenbank), `api/v1/library_review.py`. Die Prüfung selbst verschiebt nichts; das Ergebnis steht in
`library_checks` und auf der Seite „Bibliothek prüfen“ (`/library/review`). Verschoben wird
erst mit dem [Umsortieren](#umsortieren-up-25) (UP-25), nach Probelauf und Freigabe.

### Was ein Buch ist

In dieser Reihenfolge, die erste vorhandene Quelle baut den Sollpfad:

1. **Katalog**, wenn der Ordner einem Buch zugeordnet ist (über die ASIN, über Serie und Band
   oder von Hand). Sicher ist das nur über die ASIN oder von Hand.
2. **metadata.json** des Ordners.
3. **Audiobookshelf**, was es für den Ordner zeigt.

Nennt die erste Quelle keine Serie (Audible führt manche Bände ohne Serieneintrag), eine
spätere aber Serie und Band, gilt die Serie der späteren Quelle. Nennt eine spätere Quelle nur
die Serie ohne Bandnummer („Secret Projects“ in metadata.json), gilt auch sie, außer der Ordner
liegt schon nummeriert in einem Serienordner: Das Buch kommt in den Serienordner, der Buchordner
bleibt ohne Nummer, `position_missing` steht dabei und der Umzug ist nie sicher. Nennt keine
Quelle eine Serie, liegt der Ordner aber nummeriert in einem Serienordner (`Autor/Serie/02 - Titel`), behält das
Buch Serie und Band aus den Ordnernamen und `catalog_without_series` steht dabei. Fehlt nur der
Sprachzusatz, schlägt die Prüfung denselben Umzug vor wie für die anderen Bände, aber nie als
sicher. Band 0 und Zwischenbände wie 03.5 sind gültige Nummern. Liegt ein Buch ohne Serie und
ohne Bandnummer in einem Serienordner, meldet die Prüfung `not_in_series` und schlägt den Umzug
in den Autorordner vor, ebenfalls nie als sicher: Dass keine Quelle eine Serie nennt, beweist
nicht, dass das Buch keine hat. Unsichere Umzüge laufen nie von selbst.

Ohne diese Quellen kennt AudioARR nur die Ordnernamen. Die sind gerade das, was geprüft wird,
das Buch gilt dann als **nicht erkannt** und wird von Hand oder mit der KI-Prüfung (UP-26)
zugeordnet. Sagen die anderen Quellen etwas anderes über Serie, Band, ersten Autor oder Sprache
als die erste, steht `sources_disagree` dabei, mit allen Angaben. Audiobookshelf übernimmt die
Serie eines Buchs ohne metadata.json aus dem Ordnernamen samt „(DE)“; ein Sprachzusatz zählt
deshalb beim Vergleich nicht.

Der Katalog kann sich bei einem Ordner irren, metadata.json und Audiobookshelf zeigen dagegen,
was in der Bibliothek schon steht. Deshalb zwei Ausnahmen von der Reihenfolge:

- **Serie aus dem Regal:** Liegt das Buch im Serienordner, den metadata.json oder
  Audiobookshelf nennen, und nennt der Katalog eine andere Serie oder eine andere Bandnummer,
  bleiben Serie und Band aus metadata.json. „Der letzte Wunsch“ steht bei Audible in „The
  Witcher Prequel“, liegt aber in `The Witcher (DE)` und bleibt dort. Ein Umzug würde nur Ordner
  und Anzeige in Audiobookshelf trennen. Dabei steht der Hinweis `catalog_series_differs` mit der
  Angabe des Katalogs, das Buch gilt trotzdem als in Ordnung. Ist nur die Bandnummer anders
  (die deutsche Ausgabe von „Throne of Glass“ ist anders aufgeteilt), zählt die Zuordnung zum
  Katalogbuch für keine Dublette, sie kann zu einem anderen Band gehören.
  metadata.json und Audiobookshelf müssen sich dafür einig sein. Ausnahme: Kennt niemand, der
  etwas anderes sagt, eine Bandnummer, reicht es, wenn eine der beiden den Ordner nennt. Eine
  Serie ohne Bandnummer ist oft nur, wie Audible Sammlungen und Begleitbände einordnet, und
  Audiobookshelf übernimmt das nach einem Abgleich. „Arcanum Unbounded“ führt Audible ohne
  Nummer in „The Mistborn Saga“; liegt es in `Collections` und nennt metadata.json diese Serie,
  bleibt es dort (nur der Sprachzusatz wird angeglichen) und kommt nicht nach `Mistborn (EN)`.
  Unter `sources_disagree` steht dann, welche Quelle die Serie nennt.
- **Falsche Zuordnung:** Passt das Katalogbuch nicht zum Ordner, folgt die Prüfung ihm nicht.
  Das ist so, wenn kein Wort des Titels übereinstimmt, wenn Titel und Autor, Serie oder Sprache
  anders sind (außer Serie und Band stimmen), oder wenn Autor und Serie anders sind. Beispiele: „Harry Potter and the Sorcerer's Stone“ zugeordnet zu einem
  Schreibratgeber, den Audible als „Harry Potter“ Band 1 führt, oder „Die drei ??? 166 und die
  brennende Stadt“ zu „Enwor 2: Die brennende Stadt“. Dann gelten metadata.json und
  Audiobookshelf, `catalog_mismatch` steht dabei (Zustand `review`, nie ein Umzug von selbst),
  und auf der Seite lässt sich das Buch neu verknüpfen. Ohne metadata.json und Audiobookshelf
  ist das Buch nicht erkannt. Eine Zuordnung von Hand gilt immer.
- **Der Ordner nennt ein anderes Buch:** Hat ein falscher Treffer beim Abgleich in
  Audiobookshelf das falsche Buch in metadata.json geschrieben, sagen Katalog, metadata.json und
  Audiobookshelf dasselbe, und nur noch der Ordnername widerspricht („Mara Fielding/The Harbor of
  Glass“, zugeordnet zu „Keeper of Salt & Stone“ von Jon Miller). Teilt der Titel im
  Buchordner kein Wort mit dem Titel des Buchs, steht `folder_other_book` dabei und der Umzug ist
  nie sicher. Wörter wie „Band“, „Teil“ oder „Hörbuch“ zählen dabei nicht, ein Ordner, der im
  Serienordner denselben Band nennt, auch nicht, und eine Zuordnung von Hand gilt. Welches Buch
  es wirklich ist, wissen die Regeln nicht; das klärt die KI-Prüfung oder eine Person.

**Bücher ohne Bandnummer: die KI entscheidet über die Serie.** Kennt keine Quelle eine
Bandnummer (weder der Katalog für eine seiner Serien noch metadata.json oder Audiobookshelf),
sind die Quellen ein schwacher Beleg für die Serie: Audible ordnet Sammlungen und Begleitbände
einer Serie zu, die sie nur berühren, und eigene Sammelordner wie `Collections` oder
`Cosmere Standalones` landen als „Serie“ in metadata.json. Sobald die KI-Prüfung den Ordner
gesehen und die Zuordnung bestätigt hat ([ki.md](ki.md#bestand-prüfen-up-26)), gilt deshalb
ihre Entscheidung, und der Sollpfad entsteht daraus nach derselben Vorlage wie für jedes Buch:

- Die KI nennt eine Serie: `Autor/Serie (Sprache)/Titel`, mit der Bandnummer davor, wenn sie
  eine kennt. Der Name ist der, den Katalog oder metadata.json für diese Serie schon führen,
  und ein vorhandener Serienordner wird weiterverwendet.
- Die KI nennt keine Serie (Einzelband, Sammlung über mehrere Serien): `Autor/Titel`.
  Ausnahme: Liegt das Buch in einem Ordner, den metadata.json oder Audiobookshelf als seine
  Serie nennen (ein eigener Sammelordner wie `Collections`), bleibt es dort; angeglichen wird
  nur der Sprachzusatz (`Autor/Collections (EN)/Titel`). Der Ordner sagt dann dasselbe wie die
  Anzeige in Audiobookshelf. Aus einem solchen Ordner holt ein Buch nur eine Serie, die die KI
  nennt.

Dabei steht `ai_series` mit der Entscheidung. Ein Umzug, der darauf beruht, ist nie sicher und
läuft nie von selbst; ein Buch, das schon dort liegt, ist in Ordnung, und `sources_disagree`
nennt die Serie dann nicht mehr. Die Entscheidung steht am Ordner (`detected.ai_series`) und
bleibt, bis die KI denselben Ordner erneut prüft oder er einem anderen Buch zugeordnet wird;
gleiche Fälle gehen so immer gleich aus. Gefragt wird die KI für die Karten der Swipe-Seite und
danach für Bücher, die ohne Bandnummer in einem Serienordner liegen und nach den Regeln in
Ordnung wären ([ki.md](ki.md#prüfen-im-voraus-für-die-swipe-seite)); so wird ein Sammelordner
für alle seine Bücher gleich behandelt. Nicht gefragt wird die KI für Bücher, deren
Bandnummer eine Quelle kennt, und für einen nummerierten Bandordner im Ordner einer anderen
Serie: Dort gelten die Regeln oben, ebenso ohne eingerichtete KI.

Platzhalter wie „N.N.“ oder „Diverse“ zählen nicht als Autor, und „Die drei ???“ ist dieselbe
Serie wie „Die drei Fragezeichen“ (das Fragezeichen geht nicht in Ordnernamen).

### Sollpfad

Ebene für Ebene der Vorlage:

- **Autor:** Ein vorhandener Autorordner wird genommen, wenn er dieselbe Person nennt
  („Jordan, Robert“ ist Robert Jordan) oder mehrere Personen, darunter einen Autor des Buchs. Der
  eigene Ordner des Buchs zuerst. Gibt es zwei Ordner für dieselbe Person, der mit der Serie.
  Liegt der Serienordner schon in einem Autorordner, kommt jeder Band dorthin: zuerst der eigene
  Ordner, dann einer der Autoren des Buchs, sonst der einzige, der die Serie hat. So bleiben
  „Die drei ???“ bei „Robert Arthur“, auch wenn jede Folge einen anderen Autor nennt. Ein Umzug
  in den Ordner einer anderen Person ist nie sicher.
- **Serie:** Ein vorhandener Serienordner wird genommen, wenn er bis auf die Schreibweise so
  heißt wie die Vorlage, also mit Sprachzusatz. „Das Rad der Zeit“ ohne „(DE)“ passt nicht zur
  Standardvorlage (`language_suffix`). Der Import nimmt so einen Ordner weiter, wenn die Bücher
  darin deutsch sind; die Prüfung meldet ihn, damit ihn das Umsortieren (UP-25) angleichen kann.
  Zusätze wie „[German Edition]“ oder „(Reihe)“ zählen nicht zum Seriennamen. Passt kein Ordner
  und ist der eigene Serienordner dieselbe Serie in anderer Schreibweise („Discworld - Witches“
  statt „Discworld: Witches“), bleibt sein Name und nur der Sprachzusatz wird angeglichen.
- **Buch:** Name aus der Vorlage, die Bandnummer so viele Stellen wie bei den anderen Bänden
  im Serienordner (`1 - …` oder `01 - …`). Der eigene Ordnername bleibt, wenn er denselben Band
  nennt und der Titel passt, auch mit Serienname davor („Das Rad der Zeit 01 - Die Suche nach dem
  Auge der Welt“) oder ohne Untertitel. Angeglichen wird dann nur die Form der Nummer. Ein
  Sprecherzusatz wie `{Jim Dale}` bleibt immer, Audiobookshelf liest ihn als Sprecher. Eine ASIN
  im Namen (`Morning on the Harvest [B0EXAMPLE1]`) bleibt nicht, außer die Vorlage enthält
  `{asin}`; ein Ordner, der sich nur durch die ASIN unterscheidet, wird zum Umbenennen
  vorgeschlagen (`book_folder`). Ein Band ohne Nummer in einem passenden Serienordner bekommt
  kein `position_missing`.
- **Dateiname als Ordnername:** Ein Serienordner, dessen Name auf eine Dateiendung endet
  (`… A Harbor Cycle Novel.MP3`, auch zu `.MP` gekürzt), ist ein Rest eines Downloads und keine
  Serie. Weder die Prüfung noch Audiobookshelf oder metadata.json machen daraus eine Serie, der
  Buchordner darunter gilt nicht als Band, und die Serie kommt aus dem Katalog oder von der KI.

Schreibweise allein (Groß- und Kleinschreibung, Satzzeichen, „ü“/„ue“) macht nie ein Buch
falsch einsortiert. Eine Bibliothek, die AudioARR selbst angelegt hat, ist nach der Prüfung
in Ordnung, solange die Vorlagen nicht geändert wurden.

### Zustände und Gründe

| Zustand | Bedeutung |
| --- | --- |
| `ok` | Liegt am Sollpfad |
| `misplaced` | Gehört an den Sollpfad. `sure`, wenn die Zuordnung sicher ist und nichts dagegen spricht |
| `review` | Kein Sollpfad möglich oder Zweifel: Sprache unbekannt, Sollpfad belegt, doppelt, Quellen uneins |
| `unidentified` | Nur Ordnernamen bekannt |

| Grund | Bedeutung |
| --- | --- |
| `no_author_folder` | Buchordner direkt in der Bibliothek |
| `too_deep` | tiefer als die Vorlage |
| `missing_series_folder` | Band einer Serie ohne Serienordner |
| `not_in_series` | gehört zu keiner Serie (keine Quelle nennt eine, oder die KI hat so entschieden), liegt aber ohne Bandnummer in einem Serienordner (Umzug nie sicher) |
| `catalog_without_series` | keine Quelle nennt die Serie, Serie und Band kommen aus dem Ordnernamen (Umzug nie sicher) |
| `catalog_series_differs` | Hinweis: der Katalog nennt eine andere Serie oder Bandnummer als metadata.json und der Ordner, das Buch bleibt |
| `catalog_mismatch` | das zugeordnete Katalogbuch passt nicht zum Ordner (anderer Titel, Autor oder Serie), neu verknüpfen |
| `author_folder` | im Ordner eines anderen Autors |
| `series_folder` | Serienordner heißt anders |
| `language_suffix` | Serienordner ohne oder mit anderem Sprachzusatz |
| `book_folder` | Buchordner heißt anders (Titel, Stellen der Bandnummer) |
| `position_differs` | Bandnummer im Ordnernamen ist eine andere |
| `position_missing` | Serie bekannt, Bandnummer nicht: das Buch kommt ohne Nummer in den Serienordner (Umzug nie sicher) |
| `folder_other_book` | der Buchordner nennt ein anderes Buch als alle Quellen, die Zuordnung kann falsch sein (Umzug nie sicher) |
| `ai_series` | Hinweis: keine Quelle kennt eine Bandnummer, über die Serie hat die KI entschieden (Serie, mit Nummer falls genannt, „keine Serie“ oder „keine Serie, bleibt im Sammelordner“); ein Umzug daraus ist nie sicher |
| `language_unknown`, `author_unknown` | Angabe für die Vorlage fehlt, kein Sollpfad |
| `invalid_name` | Vorlage ergibt keinen gültigen Ordnernamen |
| `target_taken` | am Sollpfad liegt ein anderes Buch, das bleibt, oder zwei Bücher sollen dorthin |
| `duplicate` | dasselbe Buch liegt noch in einem anderen Ordner |
| `sources_disagree` | Katalog, metadata.json und Audiobookshelf sind sich uneins |
| `unidentified` | nur Ordnernamen bekannt |

**Neu** sind Ordner, die AudioARR nicht angelegt hat und die in den letzten sieben Tagen zum
ersten Mal gefunden wurden, also etwa von Hand eingefügte Bücher.

**So lassen:** Ein Buch, das eine Person so lassen will, erscheint nicht mehr in der Liste der
Probleme. Schlägt eine spätere Prüfung etwas anderes vor (anderer Sollpfad oder andere Gründe),
erscheint es wieder.

### API

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/review?status=&code=&new=&sure=&q=&limit=&offset=` | Ergebnis der letzten Prüfung mit Zahlen. `status`: `problems` (Standard: alles außer `ok`, ohne „so gelassen“), `misplaced`, `review`, `unidentified`, `ok`, `ignored`, `all` |
| `POST /api/v1/library/review/check` | Jetzt prüfen, mit dem, was das letzte Einlesen gefunden hat (nur Datenbank) |
| `POST /api/v1/library/review/{id}/ignore` | `{"ignored": true}` lässt ein Buch so, `false` zeigt es wieder |

Das Einlesen (`library.sync`) gibt die Zahlen der Prüfung unter `review` mit zurück. Eine
Zuordnung von Hand (`POST /api/v1/inventory/items/{id}/link`) prüft sofort neu.

## Umsortieren (UP-25)

Bücher, die nicht am Sollpfad liegen, verschiebt AudioARR dorthin: auf der Seite „Bibliothek
prüfen“ auswählen, **Probelauf**, dann **Jetzt verschieben**. Code: `core/library/moves.py`
(Platte), `core/library/sorting.py` (Datenbank), `jobs/library_moves.py` (Jobs),
`api/v1/library_moves.py`. Jeder Lauf steht in `library_moves` und auf der Seite „Umsortieren“
(`/library/moves`), mit Rückgängig.

### Nur umbenennen

Ein Buchordner wird ausschließlich mit `rename` innerhalb des Bibliotheksordners verschoben,
**nie kopiert und gelöscht**:

- Ein Umbenennen behält jede Inode. Dateien, die Hardlinks eines Downloads sind (Standard beim
  Import), bleiben Hardlinks; qBittorrent seedet seine Kopie in `/srv/media/downloads/torrents`
  weiter und merkt nichts.
- Audiobookshelf findet einen verschobenen Ordner beim nächsten Scan über die Inode des Ordners
  wieder und behält das Buch mit seiner ID und dem Hörfortschritt aller Konten (geprüft im
  Quelltext von Audiobookshelf 2.38, `LibraryScanner`).
- Liegt das Ziel auf einem anderen Dateisystem, geht kein Umbenennen. Das Buch wird dann
  abgelehnt (`other_filesystem`), es gibt keinen Rückfall aufs Kopieren.
- Ein vorhandenes Ziel wird nie ersetzt: `renameat2` mit `RENAME_NOREPLACE`, wo der Kernel es
  kann, sonst eine Prüfung direkt davor.
- Jeder Ordner unter dem Bibliotheksordner wird ohne Folgen von Verknüpfungen geöffnet. Eine
  Verknüpfung auf dem Weg wird abgelehnt (`unsafe_path`).

Fehlende Autor- und Serienordner werden mit `library.folder_mode` angelegt. Ordner, die nach dem
Verschieben leer sind, werden entfernt, bis hinauf zum Bibliotheksordner; ein übrig gebliebenes
Cover hält seinen Ordner.

### Probelauf und Lauf

Der **Probelauf** (`POST /api/v1/library/moves/plan`) ändert nichts und sagt pro Buch:

- ob es verschoben werden kann, und wenn nicht, warum: `source_missing`, `target_exists`,
  `unsafe_path` (auch: Ziel in einem anderen Buchordner, weitere Bücher im Buchordner),
  `other_filesystem`, `no_permission` (mit Besitzer und Rechten, z. B. ein Ordner von `root`),
  `busy` (Import oder M4B-Umwandlung läuft, wird schon verschoben), `duplicate_target`,
  `not_proposed`;
- welche Ordner angelegt werden;
- Warnungen: `linked_files` (so viele Dateien sind Hardlinks; sie bleiben es), `unsure` (die
  Zuordnung ist nicht sicher, bitte das Ziel ansehen), `ignored` (stand auf „so lassen“).

**Jetzt verschieben** (`POST /api/v1/library/moves`) plant auf dem Server neu und nimmt nur die
Bücher, die gehen, als einen Lauf auf. Der Job `library.move` arbeitet sie nacheinander ab:

1. Wartet, solange ein Import läuft (Imports schreiben in die Bibliothek).
2. Hält dieselbe Sperre wie das Einlesen (`library.sync`): kein Scan sieht eine halb
   umsortierte Bibliothek.
3. Prüft jedes Buch direkt vor dem Umbenennen noch einmal (liegt es noch da, ist es frei).
4. Benennt um, setzt den Pfad in `library_items`, übernimmt die neuen Ordnernamen in den
   Katalog (Autor nur bei Büchern mit einem Autor, Serie, Buch), damit der nächste Band daneben
   landet, und schreibt die Historie (`library.moved`).
5. Prüft die Bibliothek gegen das Namensschema neu.

Stirbt der Prozess mitten im Lauf, entscheidet beim nächsten Versuch die Platte: Ziel da und
Quelle weg heißt verschoben, sonst wird das Buch neu versucht oder als unklar gemeldet.

Danach fragt `library.verify_moves` Audiobookshelf: Scan anstoßen, dann bis zu zehn Minuten
alle 20 Sekunden nachsehen, ob jedes Buch am neuen Ort steht. `kept`: dasselbe Buch (gleiche
ID, Hörfortschritt bleibt), `found`: der Ordner hatte vorher kein Buch in Audiobookshelf,
`new_item`: Audiobookshelf führt es unter einer neuen ID (Hörfortschritt prüfen),
`not_found`, `not_checked` (Audiobookshelf nicht eingerichtet oder nicht erreichbar).

**Rückgängig** (`POST /api/v1/library/moves/runs/{run_id}/undo`) verschiebt die Bücher eines
Laufs als neuen Lauf zurück, mit denselben Prüfungen. Ein Buch, das seitdem woanders liegt,
bleibt, wo es ist.

### Automatisch für neue Ordner (AP-254)

Mit der Einstellung `library.auto_sort_new` (Standard aus, unter Einstellungen → Bibliothek)
stellt jedes Einlesen einen Lauf für neue Ordner auf: von AudioARR nicht angelegt, höchstens
sieben Tage alt, `misplaced` und `sure`, nicht „so gelassen“. Alle anderen warten auf der Seite.
Im Lauf steht `automatisch` statt eines Namens.

### API des Umsortierens

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/library/moves/plan` | Probelauf für `{"item_ids": [...]}`, ändert nichts |
| `POST /api/v1/library/moves` | Lauf starten (202), plant neu; abgelehnte Bücher unter `refused`. 409, wenn keins geht |
| `GET /api/v1/library/moves/runs?limit=&offset=` | Läufe, neueste zuerst, mit Zahlen pro Zustand |
| `GET /api/v1/library/moves/runs/{run_id}` | Ein Lauf mit allen Verschiebungen |
| `POST /api/v1/library/moves/runs/{run_id}/undo` | Lauf zurück, `{"move_ids": [...]}` für einzelne. 409, wenn keins geht |

## Swipen: Karte für Karte entscheiden

Die Seite „Swipen“ (`/library/swipe`, Kasten oben auf „Bibliothek prüfen“) zeigt dieselben
Vorschläge einzeln als Karte: jedes vorhandene Buch mit Sollpfad (`misplaced` oder `review`),
das weder „so gelassen“ noch genehmigt ist und in keinem offenen Lauf steckt, nach Pfad sortiert.
Code: `core/library/swipe.py`, API `api/v1/library_swipe.py`.

Auf der Karte stehen Cover, Titel, Autor, Serie und Band, der Link zu Audible (mit ASIN die
Produktseite, sonst eine Suche; deutsche Bücher bei audible.de, alle anderen bei audible.com),
Ist- und Sollpfad, die Gründe der Prüfung, der Probelauf nur für dieses Buch und das Urteil
der KI.

| Geste | Taste | Wirkung |
| --- | --- | --- |
| nach rechts | `→` | **Genehmigen**: Der Umzug ist vorgemerkt, verschoben wird noch nichts |
| nach links | `←` | **So lassen**, wie auf der Prüfseite |
| „Später“ | `S` | Karte bis zum Verlassen der Seite zurückstellen |
| „Zurück“ | `⌫` oder `Z` | Letzte Entscheidung zurücknehmen |

Genehmigt wird nur, was der Probelauf erlaubt: Vor dem Speichern plant der Server das Buch auf
der Platte und prüft, ob ein schon genehmigtes Buch dasselbe Ziel hat. Geht es nicht (Ziel
belegt, kein Schreibrecht, Import läuft), bleibt die Karte liegen und nennt den Grund.

**Wenn die KI ein anderes Buch sieht:** Welches Buch im Ordner liegt, nimmt der Sollpfad einer
Karte immer aus den Quellen der Prüfung, nie aus der Antwort der KI (von ihr kommt nur die
Serie eines Buchs ohne Bandnummer, siehe oben). Widerspricht die KI, ist er also der Pfad des
falschen Buchs. Das gilt, wenn sie die Zuordnung für falsch hält (`wrong`), und wenn sie für einen Ordner
ohne Zuordnung ein anderes Buch erkennt (`identified`), als metadata.json nennt: eine andere
ASIN, oder ohne ASIN bei `folder_other_book`. Die Karte heißt dann nie „sicher“, zeigt das Buch,
das die KI meint, in einem eigenen Kasten und bietet **Neu verknüpfen** an
(`POST /api/v1/inventory/items/{id}/link`). Danach prüft der Server die Bibliothek neu, die KI
sieht sich die neue Zuordnung an, und die Karte kommt mit dem Sollpfad des richtigen Buchs
wieder. Wer trotzdem genehmigen will, muss den Wisch nach rechts wiederholen.

Eine Genehmigung steht in `library_checks` (`approved`, `approved_key`, `approved_by`,
`approved_at`, Migration 0029) und gilt für genau diesen Vorschlag: Schlägt eine spätere Prüfung
etwas anderes vor, fragt die Karte neu. **Jetzt verschieben** plant alle genehmigten Bücher
noch einmal und startet einen einzigen Lauf über denselben Weg wie die Prüfseite (nur
Umbenennen, nie über einen vorhandenen Ordner, mit Rückgängig unter „Umsortieren“). Was der
Lauf ablehnt, liegt danach wieder als Karte im Stapel; nur ein Buch, das gerade beschäftigt ist
(Import, Umwandlung, anderer Lauf), bleibt für den nächsten Lauf genehmigt.

Mit eingerichteter KI erscheint eine Karte erst, wenn das Sprachmodell den Ordner geprüft hat.
Das Öffnen der Seite stößt die Prüfungen im Hintergrund an
([ki.md](ki.md#prüfen-im-voraus-für-die-swipe-seite)); „Ungeprüfte trotzdem zeigen“ teilt auch
die übrigen aus. Ohne Anbieter gibt es die Karten sofort und ohne KI-Teil.

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/swipe?limit=&exclude=&unchecked=` | Die nächsten Karten (höchstens 20) mit Probelauf, Audible-Link und KI-Prüfung, dazu die Zahlen. `exclude`: zurückgestellte IDs, `unchecked=true`: auch von der KI ungeprüfte |
| `GET /api/v1/library/swipe/status` | Nur die Zahlen: offen, von der KI geprüft, in Prüfung, genehmigt, und warum die KI gerade nicht weiterprüft |
| `POST /api/v1/library/swipe/prepare` | KI-Prüfungen im Hintergrund anstoßen; ohne Anbieter oder an einer Grenze passiert nichts |
| `POST /api/v1/library/swipe/{id}` | `{"decision": "approve" \| "keep" \| "reset"}`. `accepted: false` mit `step`, wenn das Buch gerade nicht verschoben werden kann. 404 für unbekannte Ordner, 409 ohne Vorschlag |
| `GET /api/v1/library/swipe/approved` | Die genehmigten Umzüge, die auf den Lauf warten |
| `POST /api/v1/library/swipe/move` | Alle genehmigten Bücher als einen Lauf verschieben (202); abgelehnte unter `refused`. 409, wenn nichts genehmigt ist |

## KI-Prüfung (UP-26)

Wo feste Regeln nicht reichen, hilft das Sprachmodell aus [ki.md](ki.md#bestand-prüfen-up-26):
Es erkennt Ordner ohne ASIN (etwa „Neu/Jordan - Die Jagd beginnt (Rad der Zeit 2)“), prüft
bestehende Zuordnungen gegen Laufzeit, Sprache, Sprecher, gekürzt und Hörspiel und klärt
widersprüchliche Bandnummern. Auf der Seite „Bibliothek prüfen“ steht das Ergebnis unter dem
Ordner, mit Treffern von Audible und „So zuordnen“. Erst nach der Bestätigung ändert sich
etwas; danach kann der Ordner wie jeder andere umsortiert werden.

## Gesamtprüfung

„Alles prüfen“ auf der Seite „Gesamtprüfung“ (`/library/full-check`, Link oben in der
Bibliothek) lässt das Sprachmodell jeden vorhandenen Buchordner noch einmal ansehen, auch die
schon geprüften und die, an denen nie etwas auffiel. Von selbst läuft sie nie. Name, Serie und
Ordner, Kapitelmarken und doppelte Bücher prüft AudioARR auch ohne sie. Länge, Sprache und
Sprecher eines zugeordneten Ordners vergleicht aber nur die KI-Prüfung mit dem Katalog, und die
läuft sonst nur für auffällige, angeklickte und noch nicht zugeordnete Ordner.

Ablauf (`jobs/full_check.py`, Job `library.full_check`):

1. Die Bibliothek wird neu eingelesen (`library.sync`), die Kapitel werden neu geprüft
   (`chapters.check`).
2. Jeder Ordner bekommt eine KI-Prüfung (`ai.library_check`,
   [ki.md](ki.md#bestand-prüfen-up-26)), bis zu drei gleichzeitig. Höchstens sechs stehen an,
   damit eine einzelne Prüfung nicht hinter Hunderten wartet.
3. Zum Schluss prüft AudioARR die Bibliothek neu und speichert, was das Modell je Ordner gesagt
   hat.

Die Übersicht (`core/library/full_check.py`) sagt „Alles passt“ oder bei wie vielen Büchern
etwas aufgefallen ist, mit diesen Gründen: falsches Buch verknüpft, Verknüpfung unsicher, kein
Buch zugeordnet, Länge, Sprache, Sprecher, gekürzt, Hörspiel, Bandnummer, Name/Serie/Ordner
(aus der Bibliotheksprüfung, „so gelassene“ zählen nicht), Kapitel (ignorierte zählen nicht) und
doppelt vorhanden. Die Befunde werden beim Anzeigen neu gebildet, Erledigtes fällt also heraus.
Die Antwort des Modells zählt nur, solange der Ordner am selben Pfad liegt und demselben Buch
zugeordnet ist.

Die Gesamtprüfung verschiebt und ändert keine Dateien. Wie jede KI-Prüfung ordnet sie einen
Ordner ohne Buch selbst zu, wenn die Antwort sicher ist und `library.auto_match` an ist, und
merkt sich die Serie eines Buchs ohne Bandnummer.

- An den Grenzen für Tokens und Kosten ([ki.md](ki.md#grenzen)) wartet der Lauf und macht von
  selbst weiter, sobald wieder Platz ist. Die Seite schätzt den Verbrauch vor dem Start.
- Scheitern fünf Prüfungen hintereinander innerhalb von 15 Minuten (Anbieter nicht erreichbar,
  kein Guthaben), wartet er ebenfalls und versucht es wieder. Ein Ordner wird bis zu dreimal
  versucht und steht danach mit dem Fehler in der Übersicht.
- Der Lauf geht nach einem Neustart weiter. „Abbrechen“ beendet ihn.

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/library/full-check` | Stand, Fortschritt, Schätzung und Übersicht des letzten Laufs |
| `POST /api/v1/library/full-check` | Lauf starten (202); läuft schon einer, kommt dieser zurück. 409 ohne Anbieter |
| `POST /api/v1/library/full-check/cancel` | Laufenden Lauf abbrechen |

Alles nur für Admins.

## API

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/inventory` | Zahlen (vorhanden, davon von AudioARR angelegt, zugeordnet, verschwunden), ob ein Lauf ansteht, Ergebnis des letzten Laufs mit Auffälligkeiten |
| `POST /api/v1/inventory/scan` | Bestand jetzt einlesen (202). Steht schon ein Lauf an, kommt dieser zurück |
| `GET /api/v1/inventory/gaps?language=&complete=` | Serien mit fehlenden Bänden, nach Autor und Name. `complete=true` zeigt auch vollständige |
| `GET /api/v1/inventory/unmatched` | Ordner, die keinem Buch zugeordnet sind, mit dem, was erkannt wurde, und warum das Nachschlagen scheiterte |
| `GET /api/v1/inventory/unmatched/lookup` | Wie viele ASINs noch nicht nachgeschlagen sind (`pending`), wie viele scheiterten (`failed`), ob ein Lauf ansteht (`running`) und was der letzte tat (`last`: nachgeschlagen, zugeordnet, übrig, Abbruchgrund); dazu `auto_match`, die Zahl der offenen Ordner (`open`) und ob die KI sie gerade prüft (`ai_running`) |
| `GET /api/v1/inventory/unmatched?other_language=true` | Nur Ordner, deren Buch Audible nur in einer anderen Sprache kennt |
| `GET /api/v1/inventory/other-sources?query=&language=` | Treffer der Deutschen Nationalbibliothek und, falls eingeschaltet, von Hardcover (`hits`); warum eine Quelle nicht antwortete (`problems`) |
| `POST /api/v1/inventory/items/{id}/own-book` | Buch eines Ordners ohne Audible anlegen und zuordnen: `title`, `authors`, `language`, wahlweise `series`, `position`, `isbn`, `publisher`, `cover_url`, `source` (409, wenn der Ordner schon ein Buch hat) |
| `POST /api/v1/inventory/items/{id}/trash` | Ordner ohne Buch in den Papierkorb legen (409, wenn er ein Buch hat oder nicht verschoben werden kann) |
| `GET /api/v1/inventory/trash` | Ordner im Papierkorb, neueste zuerst, mit altem Pfad, wann und von wem; bei doppelten Ordnern `reason: "duplicate"` und der Ordner, der blieb (`kept_path`), bei einem über den Chat-Agenten gelöschten `reason: "deleted"` |
| `POST /api/v1/inventory/trash/{id}/restore` | Ordner an den alten Platz zurück (409, wenn dort schon etwas liegt); danach wird die Bibliothek neu geprüft |
| `POST /api/v1/inventory/unmatched/lookup` | Alle ASINs jetzt nachschlagen, offene Ordner noch einmal suchen und zuordnen (202). `{"retry_failed": false}` lässt gescheiterte ASINs aus (Standard: noch einmal versuchen). Steht schon ein Lauf an, kommt dieser zurück |
| `POST /api/v1/series/{id}/hardcover` | Serie mit Hardcover vergleichen: fehlende Nummern ergänzen, Abweichungen und fehlende Werke zeigen. 409, wenn Hardcover aus ist oder das Token fehlt; 502, wenn Hardcover nicht antwortet oder das Token ablehnt |
| `POST /api/v1/inventory/items/{id}/link` | Ordner von Hand zuordnen: `{"edition_asin": "B0..."}` (wird bei Audible nachgeschlagen) oder `{"book_id": 5, "edition_id": 7}`. Korrigiert auch eine falsche Zuordnung und schließt offene Wünsche für das Buch |

Die Listen der Bücher pro Autor (vorhanden, gewünscht, fehlt) liefert `/api/v1/library`.

## Noch offen

Die Testdaten folgen der dokumentierten API und einem üblichen Ordneraufbau, stammen aber
nicht aus einem laufenden Audiobookshelf. Der erste Lauf gegen die echte Instanz steht
noch aus (Probebetrieb, AP-132).

Ordner ohne ASIN, deren Buch der Katalog noch nicht kennt, bleiben unzugeordnet. Sie
automatisch bei Audible zu suchen wäre unsicher, deshalb werden sie von Hand zugeordnet
(`POST /api/v1/inventory/items/{id}/link`, Seite „Nicht zugeordnet“) oder mit dem Vorschlag
der KI-Prüfung (UP-26), den jemand bestätigt.
