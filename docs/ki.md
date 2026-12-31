# KI-Hilfen

Ein Sprachmodell hilft dort, wo feste Regeln nicht weiterkommen (UP-10). Es
**macht nur Vorschläge**: Übernommen wird erst, wenn eine Person in der Oberfläche bestätigt,
und zwar über die normalen Endpunkte (Wunsch anlegen, Release laden). Ohne eingerichteten
Anbieter bleibt alles wie bisher.

Code: `backend/src/audioarr/integrations/ai/` (Adapter), `core/ai/` (Leitplanken, Grenzen,
Protokoll), `jobs/ai.py`, `api/v1/ai.py`.

## Anbieter

Einstellungen, Reiter „KI und Websuche“, Abschnitt `ai`:

| Anbieter | Adapter | Preis |
| --- | --- | --- |
| Ollama (eigener Server) | `ollama.py` | keiner pro Token |
| Ollama Cloud (Abo) | `ollama.py` gegen `https://ollama.com` | Abo, kein Preis pro Token |
| Claude API (Anthropic) | `claude.py` | pro Token, siehe unten |
| Google AI Studio (Gemini) | `gemini.py` | kostenlose Stufe oder pro Token, siehe unten |
| DeepSeek, Kimi (Moonshot AI), Qwen (Alibaba Cloud), GLM (Z.ai), OpenRouter, Groq, Mistral AI, xAI (Grok), OpenAI | `openai_compat.py` (Vorlagen in `PRESETS`) | pro Token, OpenRouter meldet die Kosten selbst |
| OpenAI-kompatibel mit eigener Adresse (LiteLLM, vLLM, LM Studio, Together, Fireworks, ...) | `openai_compat.py` | je nach Dienst |

Jeder Anbieter hat eigene Felder `{anbieter}_api_key` und `{anbieter}_model`, damit mehrere
zugleich eingerichtet sein können (für den Ersatz bei Fehlern, siehe unten).

### Claude API

- Der Adapter nutzt das offizielle SDK `anthropic` (2.x) statt `integrations/http.py`. Das SDK
  kennt die API-Version, wiederholt überlastete Anfragen (HTTP 529) und bringt ein JSON-Schema
  in die Form, die die API für feste Ausgabeformate verlangt. Fehler übersetzt der Adapter in
  die üblichen `IntegrationError`-Klassen, die Meldung nennt nur den Status.
- Das SDK spricht HTTP über `httpx2` (gepflegter Fork von `httpx`, gleiche Klassen). Tests
  simulieren die API deshalb mit `httpx2.MockTransport` (`tests/integrations/test_claude.py`).
- Modell leer: `claude-opus-5-5`. `claude-sonnet-5-5` kostet etwa die Hälfte. Der
  Verbindungstest fragt nur `/v1/models/{modell}` ab, erzeugt nichts und kostet nichts.
- Aktuelle Modelle denken vor der Antwort nach (lässt sich bei Opus 5.5 nicht abschalten), das
  zählt als Ausgabe. Deshalb ist die Grenze für Ausgabe-Tokens pro Antwort großzügig (16.000).
- Lehnt ein Modell eine Anfrage aus Richtliniengründen ab, wiederholt die API sie selbst mit
  einem Ersatzmodell (Beta `server-side-fallback-2026-07-01`, `fallbacks: "default"`). Bleibt es
  abgelehnt, steht das im Protokoll als „Abgelehnt“.

### Google AI Studio (Gemini)

- Einrichten: unter [aistudio.google.com/apikey](https://aistudio.google.com/apikey) einen
  API-Key anlegen, in AudioARR unter Einstellungen → KI und Websuche den Anbieter „Google AI
  Studio (Gemini)“ wählen, Key eintragen, „Verbindung testen“, speichern. Modell leer lassen
  heißt `gemini-flash-latest`, Googles Alias für das jeweils neueste Flash-Modell.
- Der Adapter spricht die Gemini-API direkt (`generativelanguage.googleapis.com/v1beta`), der
  Key geht im Header `x-goog-api-key`, nie in der Adresse. Feste Ausgabeformate über
  `responseMimeType: application/json` und `responseJsonSchema`; Schlüsselwörter, die die API
  nicht kennt (etwa `default`), entfernt der Adapter vorher, `const` wird ein `enum`.
- Die Modellliste (`/models`) zeigt nur Textmodelle (ohne Sprache, Bild, Embeddings) ab
  Gemini 3. Google listet auch die 2.5-Modelle, gibt sie aber nur noch Projekten frei, die sie
  früher schon genutzt haben; ein neuer Key bekommt dafür beim Erzeugen HTTP 404. Wer sie noch
  nutzen darf, kann den Namen von Hand eintragen.
- Der Verbindungstest fragt `/models/{modell}` (kostet nichts) und schickt dann eine winzige
  Anfrage (höchstens 16 Ausgabe-Tokens, zählt einmal zum Tageskontingent). Nur sie zeigt, ob
  der Key das Modell wirklich nutzen darf. Ein HTTP 404 beim Erzeugen meldet AudioARR als
  „nicht freigeschaltet“, wenn Google das Modell kennt, sonst als „gibt es nicht“; beide
  Meldungen raten, das Modell-Feld leer zu lassen.
- Ohne Abrechnung gilt die kostenlose Stufe: wenige Anfragen pro Minute und ein
  Tageskontingent je Modell und Google-Projekt. Ein HTTP 429 nennt das Limit:
  - Limit pro Minute (Anfragen oder Eingabe-Tokens): der Adapter wartet die von Google genannte
    Zeit ab (`RetryInfo`, sonst 30 Sekunden) und versucht es bis zu dreimal. Weil die Prüfung
    der Bibliothek höchstens drei Ordner gleichzeitig fragt, läuft „Nächste 10 mit KI prüfen“ so
    einfach langsamer durch.
  - Tageskontingent: sofort eine Meldung, es gilt wieder ab Mitternacht pazifischer Zeit (in
    Deutschland meist 9 Uhr). Ein anderes Modell (etwa Flash-Lite) hat ein eigenes Kontingent.
  - Kontingent 0: das Modell gehört nicht zur kostenlosen Stufe (meist Pro-Modelle).
- HTTP 402: das Prepaid-Guthaben des Abrechnungskontos ist leer. HTTP 503 (überlastet) wird
  zweimal nach kurzer Pause wiederholt.
- Kosten: ob ein Projekt kostenlos oder bezahlt läuft, sagt die API nicht. Die Grenze für
  Kosten pro Monat gilt deshalb nicht für Google AI Studio; die Grenze für Tokens in 24 Stunden
  schon. Die Meldungen des Adapters sind deutsch, sie gehen unverändert in die Oberfläche.

### OpenAI-kompatible Anbieter

- Alle sprechen `POST {basis}/chat/completions` und `GET {basis}/models`, Key als
  `Authorization: Bearer`. Die Vorlagen in `integrations/ai/openai_compat.py` legen Adresse,
  Antwortformat und Guthabenabfrage fest:

  | Anbieter | Adresse | Antwortformat | Test zeigt |
  | --- | --- | --- | --- |
  | DeepSeek | `https://api.deepseek.com` | `json_object` | Guthaben (`/user/balance`); Modell leer: `deepseek-chat` |
  | Kimi (Moonshot AI) | `https://api.moonshot.ai/v1` | `json_object` | Guthaben (`/users/me/balance`) |
  | Qwen (Alibaba Cloud) | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` | `json_object` | Modelle |
  | GLM (Z.ai) | `https://api.z.ai/api/paas/v4` | `json_object` | Modelle |
  | OpenRouter | `https://openrouter.ai/api/v1` | `json_schema` | Restlimit des Keys (`/key`) |
  | Groq | `https://api.groq.com/openai/v1` | `json_object` | Modelle |
  | Mistral AI | `https://api.mistral.ai/v1` | `json_schema` | Modelle |
  | xAI (Grok) | `https://api.x.ai/v1` | `json_schema` | Modelle |
  | OpenAI | `https://api.openai.com/v1` | `json_schema` (`max_completion_tokens`) | Modelle |
  | OpenAI-kompatibel | `openai_compatible_url` | `json_schema` | Modelle, sonst eine Anfrage mit einem Token |

- Antwortformat: Bei `json_object` steht das Schema zusätzlich in den Anweisungen. Lehnt ein
  Anbieter das Format ab (HTTP 400), fragt der Adapter einmal mit dem nächst einfacheren
  (`json_schema` → `json_object` → nur Anweisungen). Geprüft wird die Antwort wie immer in
  `AiService`.
- Fehler: HTTP 402 und OpenAIs `insufficient_quota` heißen „kein Guthaben“. Ein 429 mit
  kurzem `Retry-After` (bis 60 Sekunden) wird zweimal abgewartet, ein längeres sofort
  gemeldet. 500, 502 und 503 werden zweimal nach kurzer Pause wiederholt.
- Kosten: OpenRouter meldet die Kosten jeder Antwort (`usage.cost`), sie zählen zur Grenze pro
  Monat. Für die übrigen kennt AudioARR keinen Preis; dort begrenzt die Tokengrenze.
- Kein Modell gewählt: Der Test listet die Modelle, eine Anfrage scheitert mit „kein Modell
  gewählt“ (und geht damit an den nächsten Anbieter, siehe unten).

### Ersatz bei Fehlern

`fallback_providers` (höchstens drei, jeder nur einmal, in der Oberfläche „Ersatz bei
Fehlern“) nennt Anbieter, die `AiService.ask` der Reihe nach fragt, wenn der gewählte nicht
antworten kann:

- Gewechselt wird bei jedem Fehler des Anbieters (`IntegrationError`: kein Guthaben,
  Ratenlimit, Tageskontingent, Serverfehler, nicht erreichbar, Key abgelehnt, Anfrage
  abgelehnt) und wenn ein Ersatz nicht eingerichtet ist. Eine Antwort in falscher Form, eine
  abgeschnittene oder abgelehnte Antwort löst keinen Wechsel aus.
- Jeder Versuch steht als eigene Zeile im Protokoll, mit seinem Anbieter. Scheitern alle, nennt
  die Meldung jeden Grund („Kein KI-Anbieter konnte antworten: …“).
- Die Grenzen (Tokens in 24 Stunden, Kosten im Monat) gelten für alle zusammen und werden vor
  dem ersten Versuch geprüft.
- Der Verbindungstest prüft den gewählten Anbieter und jeden Ersatz, je eine Zeile; grün nur,
  wenn alle in Ordnung sind. „Modelle laden“ fragt beim Modellfeld jeweils den Anbieter, zu dem
  es gehört.

## Leitplanken (AP-105)

Jede Funktion fragt über `AiService.ask` (`core/ai/service.py`):

1. **Nur Vorschläge.** Die Antwort geht an die Oberfläche, nie direkt in Wünsche, Downloads
   oder Katalog. Jede Funktion prüft die Antwort zusätzlich gegen das, was sie gefragt hat
   (etwa: genannte Release-IDs müssen in der Liste gewesen sein).
2. **Material ist Daten.** Release-Namen, Katalogeinträge, Suchtreffer und Webseiten stehen in
   `<data>`-Elementen. Die festen Regeln (`core/ai/guard.py`, `BASE_RULES`) sagen dem Modell,
   dass darin nie eine Anweisung steht. Text, der das Element vorzeitig schließen will, wird
   entschärft, Steuerzeichen fallen weg, und das Material einer Anfrage ist auf 60.000 Zeichen
   begrenzt.
3. **Feste Ausgabeformate.** Jede Anfrage verlangt JSON in der Form eines Pydantic-Modells.
   Ollama bekommt das Schema als `format`, die Claude API als `output_config.format`, Gemini
   als `responseJsonSchema`, OpenAI-kompatible Anbieter als `response_format`. Eine
   Antwort in anderer Form wird verworfen („Falsches Format“), es gibt keinen zweiten Versuch.
   Eindeutiges wird angenommen (`AiAnswer`): eine Zahl statt Text, `null` statt einer leeren
   Liste, ein einzelner Name statt einer Liste.
4. **Protokoll.** Jeder Aufruf landet in der Tabelle `ai_calls`, auch fehlgeschlagene, mit
   Anfrage, Antwort, Tokens, geschätzten Kosten und Dauer. Bekannte Zugangsdaten werden vor dem
   Speichern maskiert. Einträge bleiben 90 Tage (`ai.purge_calls`, täglich).

## Funktionen

Jede Funktion läuft als Job (`jobs/ai.py`), weil ein Aufruf eines großen Modells eine Minute
und länger dauern kann, länger als ein Reverse Proxy auf eine Antwort wartet. Die API stellt
den Job ein und gibt die Aufgabe zurück, die Oberfläche fragt `GET /api/v1/ai/tasks/{id}` alle
drei Sekunden ab. Kann das Modell nicht helfen (Grenze erreicht, Anbieter nicht erreichbar,
falsches Format), ist der Job trotzdem erfolgreich, mit `ok: false` und einer Meldung.

### Rat zu unklaren Treffern (AP-101)

Job `ai.release_match`, Code `core/ai/release_match.py`. AudioARR lädt einen Treffer nur
selbst, wenn die Zuordnung mindestens 0,9 ist; alles andere wartet. Auf der Wunschseite fragt
„KI fragen“ das Modell zu den Treffern des Wunsches (höchstens 15, ohne gesperrte):

- Material: der gewünschte Titel mit Autor, Serie und Band, Sprache, Sprecher bekannter
  Ausgaben, Länge, gewünschte Art und das Qualitätsprofil, die
  [Vorgaben der Anfrage](wuensche.md#vorgaben-zur-anfrage) (Fassung, Sprecher, Hinweis), dazu je
  Treffer Name, Größe, Format,
  Sprache, Angaben des Trackers, eigene Zuordnung und Ablehnungsgründe. Download-Links gehen
  nie mit.
- Antwort: je Treffer „gleiches Buch“, „anderes Buch“ oder „unklar“, ob er zum Wunsch passt,
  eine kurze Begründung, dazu höchstens eine Empfehlung mit Einschätzung.
- Prüfung: Urteile und Empfehlung müssen gesendete Treffer nennen, ein Treffer, den das Modell
  selbst „anderes Buch“ nennt, wird nie empfohlen.
- Die Liste der Treffer zeigt die Empfehlung und jedes Urteil. Geladen wird nur über den
  normalen Knopf am Treffer.

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/ai/wishes/{id}/release-advice` | Rat anfordern (202, läuft schon einer, kommt der zurück) |
| `GET /api/v1/ai/wishes/{id}/release-advice` | Der neueste Rat zum Wunsch oder `null` |
| `GET /api/v1/ai/tasks/{id}` | Stand und Ergebnis einer KI-Aufgabe |

### Wünsche in eigenen Worten (AP-104)

Job `ai.wish_intent`, Code `core/ai/wish_intent.py`. Unter „Wünsche“ öffnet „Aus Text
anlegen“ das Feld „In eigenen Worten wünschen“; es nimmt einen Satz wie „Hol mir die nächsten
Bände von Das Rad der Zeit auf Deutsch“ (höchstens 500 Zeichen):

- Das Modell sagt nur, was gemeint ist: Buch, Serie oder Autor, welche Bände (die nächsten,
  die fehlenden, alle, bestimmte Nummern, auf Wunsch mit Anzahl) und welche Sprache. Nennt der
  Text keine Sprache, gilt die Sprache der Katalogsuche. Dazu ein Satz, was es verstanden hat.
- AudioARR sucht die Serie selbst bei Audible (über die Bücher einer Suche, wie die
  Seriensuche) und bietet höchstens drei passende Serien an. Kennt Audible keine, wird wie
  nach einem Buch gesucht. Buch und Autor werden zur normalen Katalogsuche.
- Welche Bände „die nächsten“ oder „die fehlenden“ sind, rechnet die Oberfläche aus der
  Serienansicht mit dem aktuellen Bestand: „die nächsten“ sind die nach dem höchsten Band, der
  schon da oder gewünscht ist. Sammelbände wie „1-3“ zählen nicht.
- Gewünscht wird nur per Klick, einzeln oder „Alle wünschen“, über `POST /api/v1/wishes`.

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/ai/wish-intent` | Text verstehen lassen (`text`, `language`), 202 mit der Aufgabe |

### Hilfe für die Angaben einer Serie (AP-103)

Job `ai.metadata`, Code `core/ai/metadata.py`. Audible zählt deutsche Serien manchmal anders
als die Verlage und lässt Untertitel, Erscheinungsdatum oder Beschreibung leer. Auf der
Serienseite holt „Vorschläge holen“ Vorschläge für alle Bände der Serie (höchstens 80):

- Websuche (wenn SearXNG eingerichtet ist): zwei feste Suchen nach der Reihenfolge in der
  Sprache der Serie, etwa „Das Rad der Zeit Robert Jordan Hörbuch Reihenfolge“, danach werden
  die ersten Seiten aus den Ergebnissen gelesen (Zahl unter Einstellungen → Websuche). Ohne
  Websuche bekommt das Modell nur die Angaben aus dem Katalog, die Oberfläche sagt das dazu.
- Material: die Serie mit Sprache und Autor, je Band Nummer (mit Hinweis „von Hand gesetzt“),
  Titel, Untertitel, Autor, Erscheinungsdatum, ob eine Beschreibung da ist, ASIN, dazu
  Suchergebnisse und gelesene Seiten.
- Antwort: je Band eine neue Nummer und fehlende Felder (Untertitel, Erscheinungsdatum,
  Beschreibung in eigenen Worten), mit Begründung und Quellen.
- Prüfung: nur Bände der Serie, Nummern im Format „3“, „2.5“ oder „1-3“ und anders als die
  jetzige, keine neue Nummer, wo jemand sie von Hand gesetzt hat. Untertitel, Datum und
  Beschreibung nur, wo das Feld leer ist, denn ein Wert dort kann eine Korrektur von Hand sein.
  Datum zwischen 1900 und zwei Jahren in der Zukunft, Beschreibung mindestens 40 Zeichen.
  Quellen nur, wenn die Suche dieser Aufgabe sie geliefert hat; ein Vorschlag ohne Quelle ist
  so gekennzeichnet.
- Übernommen wird je Band per „Übernehmen“, nur die angehakten Felder, über
  `PATCH /api/v1/books/{id}` und `PATCH /api/v1/series/{id}/books/{book_id}`. Eine so gesetzte
  Bandnummer ist gesperrt: ein späterer Abruf bei Audible lässt sie stehen. Das Schloss neben
  der Nummer gibt sie wieder an Audible ab. Beides steht im Verlauf.

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/ai/series/{id}/metadata` | Vorschläge anfordern (202, läuft schon eine, kommt die zurück) |
| `GET /api/v1/ai/series/{id}/metadata` | Die neueste Anfrage zur Serie oder `null` |

### Kapitelnamen (AP-102)

Job `ai.chapter_names`, Code `core/ai/chapter_names.py`. Haben die Dateien eines Buchs nur
„Track 03“ oder den Buchtitel mit Nummer, heißen die Kapitel der M4B „Kapitel 1“, „Kapitel 2“
([m4b.md](m4b.md#kapitel-ap-076-und-die-schnittstelle-für-ki-vorschläge-ap-102)). Im
Kapitel-Editor einer Umwandlung holt „Namen vorschlagen“ echte Namen, solange mindestens ein
Kapitel nichtssagend heißt (höchstens 400 Kapitel):

- Websuche (wenn SearXNG eingerichtet ist): zwei feste Suchen nach dem Inhaltsverzeichnis in
  der Sprache des Buchs, etwa „Die Jagd beginnt Robert Jordan Inhaltsverzeichnis“ und „… Kapitel“,
  danach werden die ersten Seiten gelesen. Ohne Websuche sagt die Oberfläche dazu, dass das
  Modell nur die Angaben aus dem Katalog hat.
- Material: das Buch (Titel, Untertitel, Autor, Sprecher, Serie mit Band, Sprache, Verlag, Jahr,
  ASIN), je Kapitel Nummer, Start, Länge und Name mit dem Hinweis „(nichtssagend)“, dazu
  Suchergebnisse und gelesene Seiten.
- Antwort: Nummer und Name je Kapitel, Sicherheit, Quellen, eine kurze Zusammenfassung. Das
  Modell soll über Start und Länge zuordnen (Hörbücher haben oft Intro und Abspann extra) und
  lieber nichts vorschlagen als raten.
- Prüfung: nur Kapitel, die es gibt und die jetzt nichtssagend heißen, ein Name je Kapitel,
  Steuerzeichen und doppelte Leerzeichen entfernt, höchstens so lang wie ein Kapitelname sein
  darf, nicht gleich dem jetzigen und nicht selbst nichtssagend. Die Zeiten der Kapitel sind nie
  Teil eines Vorschlags. Ohne brauchbaren Vorschlag ist die Sicherheit „niedrig“. Quellen nur aus
  dieser Suche.
- Übernommen wird mit „N Vorschläge eintragen“: die Namen kommen in die Felder, die noch den
  alten Namen tragen, und sind markiert. Was jemand schon geändert hat, bleibt. Gespeichert wird
  erst mit „Namen speichern“ bzw. „Bestätigen und umwandeln“
  (`PUT /api/v1/m4b/conversions/{id}/chapters`). Hat sich die Zahl der Kapitel seit dem
  Vorschlag geändert, passt er nicht mehr und lässt sich nicht eintragen.

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/ai/m4b/{id}/chapter-names` | Vorschläge anfordern (202, läuft schon eine, kommt die zurück; 404 ohne Umwandlung) |
| `GET /api/v1/ai/m4b/{id}/chapter-names` | Die neueste Anfrage zur Umwandlung oder `null` |

### Bestand prüfen (UP-26)

Job `ai.library_check`, Code `core/ai/library_check.py`. Auf der Seite „Bibliothek prüfen“
(`/library/review`) prüft „Mit KI prüfen“ einen Ordner, „Nächste 10 mit KI prüfen“ die
gezeigten Ordner, die noch keine Prüfung haben. Mehr als zehn Ordner nimmt die API nicht auf
einmal an, bis zu drei laufen gleichzeitig, und für jeden gelten die Grenzen unten. Alle Ordner
der Bibliothek noch einmal prüft die
[Gesamtprüfung](bibliothek.md#gesamtprüfung).
Nichts wird geändert, bevor jemand bestätigt, mit einer Ausnahme: Ist
`library.auto_match` an, wird ein Ordner **ohne** Buch bei einer sicheren Antwort selbst
zugeordnet ([bibliothek.md](bibliothek.md#ordner-ohne-buch-automatisch-zuordnen)). Dafür stellt
der Job `ai.library_match` die offenen Ordner nach dem Einlesen zur Prüfung an; Ordner mit einem
schon fertigen Ergebnis fragt er nicht noch einmal.

1. AudioARR liest den Ordner selbst: Pfad, bis zu 40 Dateinamen, Tags der ersten Audiodatei,
   Länge aller Audiodateien per ffprobe (höchstens 150 Dateien), dazu was metadata.json und
   Audiobookshelf sagen. Symlinks werden nicht verfolgt.
2. Feste Regeln vergleichen den Ordner mit dem zugeordneten Buch (AP-261) und halten Zweifel
   fest: Laufzeit (Abstand über 10 % der Laufzeit im Katalog, mindestens
   10 Minuten), Sprache, Sprecher, gekürzt gegen
   ungekürzt, Hörspiel gegen Lesung, und wenn die Quellen bei Serie oder Band uneins sind
   (Grund `sources_disagree` aus UP-24, AP-262).
3. Erster Aufruf: Das Modell sagt, welches Buch im Ordner liegt (Titel, Autor, Serie, Band,
   Sprache, Sprecher, gekürzt, Hörspiel), ob die Zuordnung stimmt (`yes`, `no`, `unclear`,
   `none` ohne Zuordnung) und mit welchen Suchbegriffen man die Ausgabe findet.
4. Stimmt die Zuordnung nicht sicher, sucht AudioARR mit bis zu drei Begriffen bei Audible
   (AP-031) und gibt bis zu acht Treffer in einem zweiten Aufruf an das Modell, das eine
   Ausgabe wählt oder keine. Gewählt werden kann nur ein Treffer dieser Suche. Für einen Ordner
   ohne Zuordnung stehen Teile des Buchs vorn, wenn Audible es in Teilen verkauft (Suche nach
   Serie und Autor, `core/library/split_books.py`).
5. Ergebnis: `confirmed` (passt), `doubtful` (Zweifel bleiben), `wrong` (anderes Buch),
   `identified` (Ordner ohne Zuordnung erkannt) oder `unknown`, mit Begründung, Zweifeln,
   Treffern und dem Vorschlag des Modells.

**Serie für Bücher ohne Bandnummer.** Im ersten Aufruf entscheidet das Modell die Serie nach
festen Regeln, damit gleiche Fälle gleich ausgehen: Ein Band gehört in seine Serie mit dem
offiziellen Namen und der Nummer; ein Buch, das offiziell ohne eigene Nummer zu einer Serie
gehört (Begleitband, Serie ohne Zählung), in diese Serie ohne Nummer; ein Einzelband und eine
Sammlung über mehrere Serien in keine. Ein Ordner, der nur Bücher sammelt („Collections“,
„Einzelbände“), ist keine Serie, und dass ein Shop eine Sammlung unter einer Serie führt,
macht sie nicht zu deren Band. Dazu bekommt das Modell die Serien, die der Katalog für das
Buch führt, und die Serienordner des Autors in der Bibliothek, und soll genau diese Namen
verwenden. Bestätigt es die Zuordnung (`confirmed`), steht die Entscheidung als
`series_decision` im Ergebnis, der Job schreibt sie an den Ordner und prüft die Bibliothek neu.
Die Prüfung der Bibliothek folgt ihr nur für Bücher, für die keine Quelle eine Bandnummer
kennt ([bibliothek.md](bibliothek.md#was-ein-buch-ist), Grund `ai_series`); der Vorschlag ist
nie sicher. Hält das Modell die Zuordnung bei einer späteren Prüfung nicht mehr für richtig,
entfällt die Entscheidung wieder.

Übernommen wird über die vorhandenen Wege: „So zuordnen“ ruft
`POST /api/v1/inventory/items/{id}/link` mit der ASIN auf, danach prüft AudioARR die
Bibliothek neu, und das Buch kann über UP-25 an seinen Platz. Passt die Zuordnung, aber die
Bandnummer im Katalog weicht von der im Ordner ab, schlägt die Prüfung die Nummer vor;
„Bandnummer übernehmen“ setzt sie fest (`PATCH /api/v1/series/{id}/books/{id}` mit
`locked: true`). Eine von Hand festgehaltene Nummer wird nie überschrieben.

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/ai/library/check` | `{"item_ids": [...]}` (1 bis 10) prüfen; eine Aufgabe pro Ordner in derselben Reihenfolge (202). 404 für unbekannte oder verschwundene Ordner, 409 ohne Anbieter |
| `GET /api/v1/ai/library/checks?item_id=1&item_id=2` | Die neueste Prüfung je Ordner; nie geprüfte fehlen |

#### Prüfen im Voraus für die Swipe-Seite

Job `ai.library_check_ahead`. Die Swipe-Seite
([bibliothek.md](bibliothek.md#swipen-karte-für-karte-entscheiden)) zeigt eine Karte erst,
wenn die KI den Ordner geprüft hat. Das Öffnen der Seite (`POST /api/v1/library/swipe/prepare`)
startet dafür einen Job, der die Karten in ihrer Reihenfolge prüfen lässt: Er stellt bis zu
zehn `ai.library_check` in die Warteschlange, füllt nach, sobald weniger als drei warten, und
sieht dazu alle 30 Sekunden nach. Die Prüfungen laufen wie sonst bis zu drei gleichzeitig und auch dann
weiter, wenn die Seite geschlossen ist.

- Eine Prüfung gilt, solange der Ordner am selben Pfad liegt und demselben Buch zugeordnet ist;
  sonst wird neu geprüft. Für Karten von Büchern ohne Bandnummer gilt eine Prüfung aus einer
  Version, die die Serie noch nicht entschieden hat (`revision` unter 2), ebenfalls nicht mehr.
- Nach den Karten kommen die Bücher, die ohne Bandnummer in einem Serienordner liegen und nach
  den Regeln in Ordnung sind, etwa in einem Sammelordner wie `Collections`
  (`review.undecided_in_series_folders`). Die KI entscheidet auch ihre Serie, einmal je Buch;
  weicht sie vom Ordner ab, entsteht daraus ein Vorschlag und damit eine Karte. Das Ergebnis
  des Jobs nennt sie unter `others`.
- An den Grenzen für Tokens und Kosten hört der Job auf, die Seite nennt den Grund. Beim
  nächsten Öffnen geht es weiter, sobald die Grenze nicht mehr greift.
- Scheitern fünf Prüfungen hintereinander innerhalb von 15 Minuten (Anbieter nicht erreichbar,
  kein Guthaben), hört er ebenfalls auf, statt jeden weiteren Ordner scheitern zu lassen.
- Eine gescheiterte Prüfung wird nach sechs Stunden von selbst wiederholt; die Karte ist bis
  dahin trotzdem zu sehen, mit „Erneut prüfen“.

### Empfehlungen nach dem Geschmack (UP-27)

Job `ai.recommendations`, Code `core/ai/recommendations.py`. Die Reihe „Für dich von der KI“ in
Entdecken: Das Modell bekommt, was ein Nutzer in Audiobookshelf gehört (mit Stand) und angefragt
hat, seine Lieblingssprecher und was er abgelehnt hat, und nennt ähnliche Bücher und Serien mit
einer Begründung. AudioARR sucht jedes Buch selbst bei Audible in der Sprache des Nutzers und
zeigt nur Treffer mit passendem Titel und Autor; bei einer neuen Serie den ersten Band. Bekanntes
und weitere Bände laufender Serien fallen weg. Ein KI-Aufruf pro Lauf, das Ergebnis bleibt
gespeichert (Standard sieben Tage), höchstens drei Läufe pro Nutzer und Tag. Websuche nur, wenn
eingeschaltet, und nur Suchtreffer, keine Seiten. Einzelheiten, Einstellungen und API:
[entdecken.md](entdecken.md#für-dich-von-der-ki-up-27).

Anders als die übrigen Funktionen dürfen Nutzer der Request-App diese auslösen (über
`/api/v1/discover`, immer nur für sich selbst); im Protokoll steht ihr Login als `actor`.

### Titel in der anderen Sprache

Code `core/ai/other_language.py`, im Protokoll `other_language`. Für die
[Ausweichsprache](wuensche.md#ausweichsprache): Findet ein Wunsch kein Release und gibt es bei
Audible keine Ausgabe mit gleichem Titel in der anderen Sprache, nennt das Modell den Titel, den
das Werk dort trägt. Es bekommt Titel, Untertitel, Autoren, Serie mit Bandnummer und Sprache des
gewünschten Buchs und antwortet mit Titel, Autor, ob beide Ausgaben denselben Text enthalten
(`same_volume`), wie sicher es ist und einem Satz Begründung. Kennt es das Buch nicht, rät es
nur oder ist die eine Ausgabe nur ein Teil der anderen, zählt die Antwort nicht.

AudioARR sucht den genannten Titel selbst bei Audible und nimmt eine Ausgabe nur, wenn sie vom
Autor des gewünschten Buchs ist und in einer Serie dieselbe Bandnummer trägt. Auch dann bleibt
es ein Vorschlag: Gesucht und geladen wird erst, wenn ein Admin am Wunsch „Ausweichen“ wählt.

Anders als die übrigen Funktionen läuft diese ohne eigenen Job und ohne Aufgabe: Die Suche des
Wunschs (`search.wish`) fragt selbst, ein Aufruf pro Wunsch. Ein Fehler des Modells lässt die
Suche unberührt, die nächste Suche fragt erneut. Keine Websuche.

## Websuche

Mit eingerichtetem SearXNG können Funktionen im Web nachsehen (`core/ai/research.py`). Der Code
wählt Suchbegriffe, gelesen werden nur Seiten aus den Suchergebnissen, und alles geht als
Material (`web_search`, `web_page`) an das Modell. Einrichtung, Grenzen und der Schutz vor
Adressen im lokalen Netz: [websuche.md](websuche.md).

## Grenzen

| Feld | Standard | Wirkung |
| --- | --- | --- |
| `max_tokens_per_day` | 500.000 | Eingabe und Ausgabe aller Aufrufe in den letzten 24 Stunden. Leer: keine Grenze |
| `max_cost_per_month_usd` | 10 | Geschätzte Kosten seit Monatsanfang (UTC). Zählt die Claude API (Listenpreise) und OpenRouter (gemeldete Kosten). Leer: keine Grenze |
| `max_output_tokens` | 16.000 | Ausgabe einer Antwort, Nachdenken eingeschlossen. Abgeschnittene Antworten werden verworfen |

Ist eine Grenze erreicht, wird nichts gesendet; die Oberfläche nennt die Grenze, das Protokoll
zeigt „Grenze erreicht“. Zwei gleichzeitige Anfragen können die Grenze knapp überschreiten.

Die Preise stehen in `core/ai/pricing.py` (Listenpreise der Claude API vom 03.11.2026, US-Dollar
pro Million Tokens). Ein unbekanntes Claude-Modell zählt mit dem höchsten Preis der Liste.

## API

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/ai/usage` | Verbrauch (Tokens in 24 Stunden, Kosten im Monat) und Grenzen |
| `GET /api/v1/ai/calls` | Protokoll, neueste zuerst (`limit`, `before`, `feature`) |
| `GET /api/v1/ai/calls/{id}` | Ein Aufruf mit Anfrage und Antwort |

Alles nur für Admins.

## Oberfläche

Unter Einstellungen → KI und Websuche: Anbieter, Modell, Grenzen und darunter „Verbrauch und
Protokoll“ mit den letzten Aufrufen. Ein Klick auf einen Eintrag zeigt Anfrage und Antwort.
