# Chat-Agent (Hermes Agent)

Ein Chat-Agent wie [Hermes Agent](https://hermes-agent.nousresearch.com/) sucht und wünscht
Hörbücher für dich, etwa aus Matrix heraus: „Hol mir Die Jagd beginnt“. AudioARR arbeitet die
Anfrage wie jeden Wunsch ab und meldet dem Agenten zurück, was daraus wird: fertig, noch nichts
gefunden, Problem, oder die Rückfrage, ob die Ausgabe in der anderen Sprache recht ist. Die
Antwort darauf gibst du wieder im Chat. Auf Wunsch beantwortest du über ihn auch, was auf einen
Admin wartet („Eingriff nötig“): angehaltene Importe, mehrdeutige Treffer oder Ordner,
Freigaben ([Eingriffe über den Agenten](#eingriffe-über-den-agenten)). Sind E-Books an, fragt
er auch die an ([E-Books](#e-books)), und wenn du es erlaubst, löscht er ein Hörbuch nach
Rückfrage ([Löschen](#löschen)). Und er sagt, wie es
steht: „Wo bleibt Dune?“, „Was lädt gerade?“, „Was ist neu?“, „Was kommt?“, „Läuft alles?“.

Dieselben Fragen beantwortet Filmarr für Filme und Serien, mit denselben Namen der Werkzeuge.

Zwei Richtungen, beide einzeln schaltbar, dazu Eingriffe, Löschen, E-Books und die Personen:

| Richtung | Wie | Schalter |
| --- | --- | --- |
| Agent → AudioARR | AudioARR ist ein MCP-Server unter `/mcp` und bietet dem Agenten Werkzeuge | „Werkzeuge für den Agenten bereitstellen“ (`hermes.enabled`) |
| AudioARR → Agent | AudioARR schickt signierte Rückmeldungen an einen Webhook des Agenten, der sie in den Chat stellt | „Rückmeldungen senden“ (`hermes.webhook_enabled`) |
| Eingriffe | Weitere Werkzeuge an derselben Adresse, dazu Rückmeldungen zu allen Anfragen, die auf einen Admin warten | „Eingriffe über den Agenten erlauben“ (`hermes.admin_tools`), aus, bis du ihn einschaltest |
| Löschen | Ein weiteres Werkzeug, mit Rückfrage ([Löschen](#löschen)) | „Löschen erlauben“ (`hermes.deletions`), aus, bis du ihn einschaltest |
| E-Books | Zwei weitere Werkzeuge ([E-Books](#e-books)) | E-Books an (`ebooks.enabled`, Einstellungen → Wunsch-Portal) |
| Personen | Jedes Werkzeug fragt, wer geschrieben hat, und AudioARR handelt für diese Person ([Wer schreibt](#wer-schreibt)) | „Personen unterscheiden“ (`hermes.people`), aus, bis du ihn einschaltest |

Code: `backend/src/audioarr/core/hermes/` (Werkzeuge in `tools.py`, die zum Stand in
`status.py`, wer schreibt in `caller.py`, Eingriffe in `decisions.py`, E-Books in `ebooks.py`,
Löschen in `deletion.py`, Rückmeldungen in
`reports.py`, welche Anfragen der Agent verfolgt in `follow.py`, Sätze in `texts.py`, Token in
`access.py`), `core/pausing.py` (Downloads anhalten und fortsetzen),
`core/library/deletion.py` (in den Papierkorb legen),
`api/mcp.py` (MCP-Adresse), `api/v1/hermes.py` (Token und Stand für die Oberfläche),
`integrations/notify/hermes.py` (signierter Webhook), `jobs/notify.py` (Versand). Oberfläche:
Einstellungen → Hermes (`frontend/src/routes/settings/hermes`, `frontend/src/lib/hermes/`).

## Einrichten

### 1. In AudioARR

Einstellungen → Hermes.

1. „Werkzeuge für den Agenten bereitstellen“ einschalten und speichern.
2. „Token erzeugen“. Das Token steht nur dieses eine Mal da, AudioARR behält nur seine
   Prüfsumme. Ein neues Token macht das alte ungültig.
3. „Anfragen laufen unter“: der Login, unter dem die Anfragen des Agenten in AudioARR stehen,
   etwa dein eigener. Leer heißt `hermes`. Anfragen des Agenten brauchen keine Freigabe und
   zählen gegen keine Grenze: Wer dem Agenten schreiben darf, entscheidest du in Hermes
   (`MATRIX_ALLOWED_USERS`).
4. Schreiben mehrere Personen demselben Hermes: „Personen unterscheiden“, siehe
   [Wer schreibt](#wer-schreibt). Vorher dich selbst auf der Seite „Nutzer“ mit deinem
   Namen im Chat und „Alles, wie ein Admin“ eintragen, sonst lehnt der Agent auch dich ab.

### 2. AudioARR als MCP-Server in Hermes

In `~/.hermes/config.yaml`. Die Adresse ist die, unter der Hermes AudioARR erreicht, im selben
Docker-Netz also der Name des Containers. Läuft Hermes auf einem anderen Host, die öffentliche
Adresse von AudioARR, etwa `https://requests.example.com/mcp`; der Reverse-Proxy muss den
Kopf `Authorization` dann unverändert weitergeben:

```yaml
mcp_servers:
  audioarr:
    url: "http://audioarr:8585/mcp"
    headers:
      Authorization: "Bearer <TOKEN>"
```

Hermes zeigt die Werkzeuge danach als `mcp_audioarr_<name>`:

| Werkzeug | Zweck | Ändert etwas |
| --- | --- | --- |
| `search_audiobooks` | Im Audible-Katalog suchen. Jeder Treffer sagt, ob das Buch schon da ist (`available`; `locked`, solange das Audiobookshelf-Konto der Person aus `hermes.user` es nicht zeigt, dann ohne Link), schon angefragt (`requested`) oder anfragbar (`not_requested`) | nein |
| `request_audiobook` | Ein Hörbuch (`asin`) oder alle fehlenden Bände einer Serie (`series_asin`) anfragen. `only_this_edition`: genau diese Ausgabe (dieser Sprecher, dieses Hörspiel). Was schon da ist, schaltet das für die Person frei, solange jede Person nur ihre Bücher sieht ([bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)) | ja |
| `list_requests` | Anfragen mit ihrem Stand: `open`, `problems` oder `all`, auf Wunsch nach Titel, Autor oder Serie gefiltert (`query`). `total` zählt alle, auch die über `limit` | nein |
| `get_request` | Eine Anfrage genau: Stufe, Fortschritt des Downloads, Problem, offene Rückfrage, Link in Audiobookshelf, bei einer Serie jeder Band | nein |
| `get_status` | Wo ein Hörbuch, eine Serie oder ein E-Book steht, nach dem Namen (`query`, auch mit Autor, wahlweise `language`): `found`, `several` (mit dem Stand je Titel) oder `unknown` | nein (der Agent verfolgt danach die Anfrage) |
| `queue` | Was gerade lädt, einsortiert oder umgewandelt wird, über qBittorrent und SABnzbd, und was hängt (`limit` bis 50) | nein |
| `whats_new` | Was in den letzten Tagen in die Bibliothek kam, auch E-Books (`days`, Standard 7, bis 60; `kind`, `limit`) | nein |
| `whats_coming` | Was bald erscheint und die Bibliothek betrifft: Angefragtes, die nächsten Bände ihrer Serien, beobachtete Autoren (`days`, Standard 14, bis 60; `language`, `limit`). `automatic`: AudioARR holt es am Erscheinungstag selbst | nein |
| `service_status` | Ob Prowlarr, die Download-Clients, Audiobookshelf und die eingerichteten Extras (SearXNG, Filmarr) antworten, dieselbe Prüfung wie auf der Seite „System“. Bei einem Ausfall auch, seit wann (`since`) | nein |
| `answer_language_question` | Die Rückfrage zur anderen Sprache beantworten (`accept`: ja oder nein). Ohne Eingriffe über den Agenten nur bei eigenen Anfragen | ja |
| `answer_question` | Eine andere Frage zu einer Anfrage unter dem Login des Agenten beantworten (`answer`: `yes` oder `no`, bei einer Frage in eigenen Worten `text` zu „yes“). „no“ kann die Anfrage beenden | ja |
| `cancel_request` | Eine offene Anfrage abbrechen, die über den Agenten kam (nach einer schon bestehenden Anfrage nur zu fragen, reicht nicht). Mit Eingriffen über den Agenten jede offene Anfrage, auch einen einzelnen Band einer Serie | ja |

Dazu kommen je nach Schalter weitere: mit „Eingriffe über den Agenten erlauben“ zwölf
([Eingriffe über den Agenten](#eingriffe-über-den-agenten)), mit E-Books zwei
([E-Books](#e-books)), mit „Löschen erlauben“ eines ([Löschen](#löschen)). Mehr kann das Token
nicht: keine Einstellungen. Der API-Key der Admins gilt an `/mcp` nicht, und das Token gilt
nicht an `/api`.

Die Antworten auf Fragen nach dem Stand tragen einen fertigen Satz (`text`) in der Sprache der
Rückmeldungen und daneben die Felder. Sie lesen nur, was AudioARR schon weiß; nur
`service_status` fragt die Dienste.

Unter Einstellungen → Hermes steht die Liste der Werkzeuge in einer eigenen Karte, mit dem
Namen, den Hermes ihnen gibt, ob sie etwas ändern und welchen Schalter sie brauchen.

### 3. Rückmeldungen: Route in Hermes, Adresse in AudioARR

In `~/.hermes/config.yaml` die Webhook-Plattform einschalten und eine Route anlegen. Das
Secret wählst du selbst (lang und zufällig):

```yaml
platforms:
  webhook:
    enabled: true
    extra:
      port: 8644
      routes:
        audioarr:
          secret: "<SECRET>"
          signature: generic
          deliver: matrix
          deliver_only: true
          mirror_to_session: true
          prompt: "{text}"
```

- `deliver_only: true`: Hermes stellt den fertigen Satz von AudioARR (`{text}`) ohne Umweg
  über das Sprachmodell in den Chat. Das kostet nichts und kommt sofort an.
- `mirror_to_session: true`: Die Nachricht steht danach im Gespräch des Agenten. Antwortest du
  „ja, nimm die englische“, weiß er, welche Anfrage gemeint ist.
- `deliver: matrix` ohne Raum geht an den Raum aus `MATRIX_HOME_ROOM`. Ein anderer Raum:
  `deliver_extra: {chat_id: "!raum:example.org"}`.
- Soll der Agent die Nachricht selbst formulieren, lass `deliver_only` weg und schreib die
  Aufgabe in `prompt`, etwa `"AudioARR meldet: {text}. Gib das kurz weiter."`. Alle Felder der
  Rückmeldung stehen als `{feld}` bereit (siehe unten).

Dasselbe ohne Datei: `hermes webhook subscribe audioarr --secret <SECRET> --deliver matrix
--deliver-only --mirror-to-session --prompt "{text}"`.

Dann in AudioARR unter Einstellungen → Hermes → „Rückmeldungen an den Agenten“:

- „Webhook des Agenten“: `http://<hermes>:8644/webhooks/audioarr`, so wie AudioARR Hermes
  erreicht. Der Name am Ende ist der Name der Route.
- „Secret der Route“: dasselbe Secret.
- „Sprache der Rückmeldungen“: Deutsch oder Englisch.
- „Rückmeldungen senden“ einschalten, speichern, „Verbindung testen“. Der Test schickt eine
  echte, signierte Nachricht, die im Chat ankommen muss.
- „Alle Anfragen melden“ (aus): auch zu Anfragen aus der Oberfläche und der Request-App
  melden, was aus ihnen wird, nicht nur zu denen, die der Agent verfolgt.

### 4. Skill für den Agenten (empfohlen)

[`hermes/SKILL.md`](hermes/SKILL.md) sagt dem Agenten, wie er mit den Werkzeugen umgeht: erst
suchen, bei mehreren Treffern fragen, nicht selbst nachhaken, Rückfragen weiterreichen, bei
Eingriffen nur auf dein ausdrückliches Wort handeln. Nach
`~/.hermes/skills/media/audioarr/SKILL.md` auf dem Host von Hermes kopieren (läuft Hermes in
Docker, in den eingebundenen Datenordner, in dem auch `config.yaml` liegt) und im Chat mit
Hermes `/reset` schicken: Hermes lädt Skills nur für neue Gespräche. Seit Version 1.2.0 kennt
er die Eingriffe, seit 1.3.0 überlässt er die Wahl zwischen Film und Hörbuch dem Skill
`medien`, seit 1.4.0 kennt er die Fragen nach dem Stand („Was ist neu?“, „Was kommt?“, „Läuft
alles?“) und das Argument `person`, seit 1.5.0 E-Books, das Zurückstellen und das Löschen; eine
ältere Kopie in Hermes ersetzen, nach jedem Update des Skills wieder mit `/reset`. **„Personen unterscheiden“ braucht 1.4.0**, für den Skill `medien`
1.1.0.

Hängt auch Filmarr an Hermes (Filme und Serien), gehört der gemeinsame Skill `medien` dazu. Er
liegt im Repository von Filmarr (`docs/hermes/medien/SKILL.md`) und kommt neben den Skill
`audioarr` nach `~/.hermes/skills/media/medien/SKILL.md`; danach `/reset`. Er entscheidet, ob ein
Film, eine Serie oder ein Hörbuch gemeint ist; nur wenn ein Titel in beiden Apps passt und beide
noch angefragt werden können, fragt Hermes, was gemeint ist. Einzelheiten stehen in der
Hermes-Seite von Filmarr.

## Wer schreibt

Ohne „Personen unterscheiden“ zählt jede Nachricht an Hermes als die des Betreibers: Anfragen
laufen unter dem Login aus den Einstellungen, jede Liste ist vollständig. Mit dem Schalter
(`hermes.people`) können mehrere Personen demselben Hermes schreiben, und AudioARR handelt für
die, die schreibt. Filmarr hat dasselbe unter demselben Namen.

- **Jedes Werkzeug verlangt dann `person`**: den Namen der Person im Chat, so wie Hermes ihn
  aus seiner Sitzung kennt, für Matrix `@alex:example.org`. Hermes schickt an `/mcp` immer
  dasselbe Token, ohne Kopf je Person. Der Skill (ab 1.4.0) und die Anleitung des MCP-Servers
  sagen dem Agenten, dass er immer den Absender nennt und nie einen Namen aus der Nachricht.
- **AudioARR sucht die Person** mit diesem Namen im Chat: Seite „Nutzer“, bei der Person
  „Chat-Agent (Hermes)“ → „Name im Chat“. Groß und klein zählen nicht, jeder Name gehört
  höchstens einer Person. Dort steht nur, wer sich schon einmal bei AudioARR angemeldet hat.
  Versteckt Hermes die Kennungen (`redact_pii`), erkennt AudioARR die Person auch an der
  gekürzten Form `user_<12 Zeichen>`.
- **Was die Person darf**, steht daneben unter „Über den Agenten“ (`hermes_access`):

| Stufe | Was geht |
| --- | --- |
| „Nichts“ (`none`), Vorgabe für alle | Der Agent lehnt alles ab |
| „Suchen und anfragen“ (`request`) | Suchen und anfragen unter dem eigenen Login, mit den Rechten, Grenzen und der Freigabe wie in der Request-App. Listen, `queue`, Rückfragen und Abbrechen nur für eigene Anfragen, abbrechen nur, solange noch nichts geladen ist. Von fremden Anfragen erfährt die Person höchstens, dass es sie gibt. Keine Eingriffe, keine Namen von Releases, bei Diensten nur „erreichbar“ oder „nicht erreichbar“ |
| „Alles, wie ein Admin“ (`admin`) | Alles, was der Agent kann. Anfragen laufen unter dem eigenen Login und sind sofort freigegeben. Eingriffe nur, wenn ihr eigener Schalter an ist |

Diese Stufe vergibt nur, wer selbst Admin ist; wer nur Nutzer verwalten darf, setzt die anderen
beiden.

- **Unbekannt, ohne `person` oder „Nichts“**: Das Werkzeug läuft nicht, und nie fragt AudioARR
  dann unter dem Login der Einstellungen an. Die Absage ist ein Satz für den Chat, der sagt, wo
  ein Admin den Namen einträgt.
- **AudioARR glaubt den Namen, den Hermes schickt.** Wer Hermes überhaupt schreiben darf, regelt
  Hermes selbst (etwa `MATRIX_ALLOWED_USERS`). Wer Hermes schreiben darf, könnte ihn bitten,
  einen anderen Namen einzusetzen; der Skill verbietet das, prüfen kann AudioARR es nicht.
- **Rückmeldungen gehen weiter an den einen Raum des Agenten**, nicht an jede Person einzeln.
  Deshalb verfolgt der Agent keine Anfragen von Personen, die nur anfragen dürfen: Sie hören
  wie immer per E-Mail oder Web-Push. Rückfragen zu Anfragen der Admins des Agenten kommen in
  den Raum wie die zum Login der Einstellungen.
- Im Verlauf steht der Login der Person, wie nach einem Klick in der Oberfläche.

Ausgeschaltet nimmt AudioARR ein mitgeschicktes `person` an und übergeht es.

## Eingriffe über den Agenten

Einstellungen → Hermes → „Eingriffe über den Agenten erlauben“. Dann darf der Agent
beantworten, was in AudioARR auf einen Admin wartet, und zwar für alle Anfragen, nicht nur für
seine eigenen. Er handelt dabei wie ein Admin, im Verlauf steht er als `user:<Login aus
„Anfragen laufen unter“>`. Deshalb ist der Schalter aus, bis du ihn einschaltest, und gehört
nur an, wenn allein Admins dem Agenten schreiben können (`MATRIX_ALLOWED_USERS` in Hermes) oder
wenn „Personen unterscheiden“ an ist: Dann entscheiden nur Personen mit „Alles, wie ein Admin“,
unter ihrem eigenen Login ([Wer schreibt](#wer-schreibt)).
Ausgeschaltet zeigt `/mcp` die Werkzeuge nicht, und ein Aufruf antwortet, dass sie aus sind.

Was wartet (`reason`):

| `reason` | Wann | Möglichkeiten |
| --- | --- | --- |
| `import` | Ein Import hielt an oder schlug fehl (Importkonflikt) | trotzdem importieren (bestätigbare Probleme, [import.md](import.md#einsortier-prüfung)), einen der Ordner wählen (mehrdeutiger Autoren- oder Serienordner), erneut versuchen, stattdessen ein anderes Release laden, einen Ordner aus den Downloads importieren, abbrechen |
| `download` | „Eingriff nötig“ ohne angehaltenen Import, etwa ein Download, den der Client verloren hat | eines der gefundenen Releases laden, einen Ordner importieren, abbrechen |
| `pick_release` | Nichts gefunden, aber die Suche hat mögliche Treffer, keinen sicheren | eines davon laden, erneut suchen, abbrechen |
| `approval` | Eine Anfrage wartet auf Freigabe | freigeben, ablehnen (mit Grund) |
| `failed` | Die Anfrage ist fehlgeschlagen | erneut suchen |

Werkzeuge dafür:

| Werkzeug | Zweck | Ändert etwas |
| --- | --- | --- |
| `list_decisions` | Was wartet, mit den Möglichkeiten je Eintrag, auf Wunsch nur ein `reason` | nein |
| `get_decision` | Eine Entscheidung genau (`request_id` oder `import_id`): fertiger Satz zum Weitergeben, bei einem Import Katalog und Download nebeneinander (Laufzeit, Sprache, Dateien) und die Probleme, je Möglichkeit die Werkzeuge in ihrer Reihenfolge (`with`) | nein |
| `find_releases` | Die Treffer der letzten Suche einer Buchanfrage, beste zuerst: Größe, Seeder, Sprache, Format, wie sicher (`sure`) und warum AudioARR ihn nicht selbst nimmt (`rejected`). `search_now` sucht neu (zählt gegen die Suchgrenze pro Stunde), `query` mit eigenen Suchbegriffen | nein |
| `grab_release` | Einen Treffer laden, auch einen abgelehnten. Liegt schon ein fertiger Download der Anfrage da, ersetzt der neue ihn nur mit `replace` (wie „Stattdessen laden“) | ja |
| `decide_import` | Einen angehaltenen Import entscheiden: `import_anyway` (bestätigt alle bestätigbaren Probleme), `choose_folder` mit `folder` (einer der angebotenen Ordner), `run_again` | ja |
| `browse_downloads` | Die Download-Ordner von qBittorrent und SABnzbd durchsehen: Audiodateien, Größe, was der Name sagt, welche offene Anfrage passt, früherer Import | nein |
| `import_folder` | Einen Ordner oder eine Datei daraus importieren, als Buch einer Anfrage (`request_id`) oder als Audible-Ausgabe (`asin`) | ja |
| `decide_request` | Eine Anfrage freigeben (`approve` true, AudioARR sucht dann, bei einer Serie jeden Band) oder ablehnen, mit `reason` für die Person | ja |
| `search_again` | Eine fehlgeschlagene oder abgebrochene Anfrage wieder öffnen und suchen, oder eine wartende sofort suchen | ja |
| `put_off_decision` | Einen Eingriff (`request_id` oder `import_id`) für ein paar Stunden zurückstellen (`hours`, Standard 24, bis 720): „erinnere mich später“ | ja |
| `pause_downloads` | Die eigenen Downloads von AudioARR anhalten, die noch nicht fertig sind. Was seedet, seedet weiter, und Downloads anderer Programme bleiben, wie sie sind | ja |
| `resume_downloads` | Sie wieder fortsetzen | ja |

Zurückgestelltes lässt `list_decisions` bis dahin weg und nennt es unter `put_off` mit dem
Zeitpunkt. Ist die Zeit um und wartet die Anfrage noch auf dasselbe, meldet AudioARR sie einmal
neu („Zur Erinnerung: …“, sofern die Rückmeldungen an sind). Wartet sie auf etwas anderes, etwa
ein neuer Import hielt an, gilt das Zurückstellen nicht mehr. Nur der Agent lässt sie so lange in
Ruhe: Auf der Seite der Anfrage bleibt der Eingriff stehen.

Mehrdeutige Ordner: Kommen beim Einsortieren mehrere Autoren- oder Serienordner infrage
(`author_folder_ambiguous`, `series_folder_ambiguous`), nennt das Problem sie jetzt
(`choices`, auch unter `/api/v1/imports`). `choose_folder` legt den gewählten Ordner beim
Autor beziehungsweise bei der Serie fest, so landen auch die nächsten Bücher dort. Ein
Import, der vor dieser Version anhielt, bietet noch keine Ordner an: einmal `run_again`.

`get_request` und `list_requests` nennen bei einer Anfrage, die wartet,
`decide_with: get_decision`, die Rückmeldungen `details_with: get_decision`. Der Skill sagt dem
Agenten, dass er dir Satz und Möglichkeiten zeigt und erst auf deine Antwort handelt.

## E-Books

Sind E-Books an ([ebooks.md](ebooks.md)), kommen zwei Werkzeuge dazu:

| Werkzeug | Zweck | Ändert etwas |
| --- | --- | --- |
| `request_ebook` | Ein E-Book anfragen: mit der `asin` eines Treffers von `search_audiobooks`, oder für ein Buch ohne Hörbuch mit `title`, `author` und `language`. Hat jemand es schon angefragt oder ist es da, wird es nicht zweimal geholt und zählt auch für die Person | ja |
| `cancel_ebook` | Eine E-Book-Anfrage zurückziehen (`ebook_request_id`). Wollen andere dasselbe, läuft sie für sie weiter. Ein Admin ohne Anteil beendet sie für alle, nur mit Eingriffen über den Agenten | ja |

Eine E-Book-Anfrage hat eine eigene Nummer (`ebook_request_id`), damit der Agent sie nicht mit
einer Hörbuch-Anfrage verwechselt. Treffer der Suche nennen unter `ebook`, ob das E-Book da ist
(`available`) oder schon angefragt (`requested`); `list_requests` führt sie unter `ebooks`,
`get_status`, `queue` und `whats_new` mit `kind` `ebook`. Für Personen, die nur anfragen dürfen,
gelten dieselben Grenzen und dieselbe Freigabe wie in der Request-App. Freigeben oder ablehnen
kann der Agent E-Book-Anfragen nicht; das geht auf der Seite „E-Books“.

Zu E-Books, die der Agent verfolgt (mit „Alle Anfragen melden“ zu allen), kommen Rückmeldungen
wie bei Hörbüchern: `available`, `not_found` (einmal), `downloading` (nach `not_found`),
`problem`, `cancelled`, `rejected`. Statt `request_id` steht `ebook_request_id` darin.

## Löschen

Einstellungen → Hermes → „Löschen erlauben“ (`hermes.deletions`), aus, bis du ihn einschaltest.
Dann gibt es `delete_audiobook`. Es nimmt ein Hörbuch aus der Bibliothek, indem es seine Ordner
in den Papierkorb der Bibliothek legt ([bibliothek.md](bibliothek.md#papierkorb)). Der Aufruf
entfernt nichts von der Platte: Auf der Seite „Ordner ohne Buch“ holst du den Ordner mit
„Zurückholen“ wieder, bis der [Papierkorb geleert](bibliothek.md#papierkorb-leeren) wird. Erst
dann wird der Platz frei.

Es braucht zwei Aufrufe. Der erste (`book_id`, aus `get_status`) löscht nichts, nennt die Ordner,
Dateien und Größe und gibt einen Code. Der Agent zeigt dir den Satz, und erst nach deinem
ausdrücklichen Ja ruft er noch einmal mit `confirm` auf. Der Code gilt 10 Minuten, einmal, für
dieses Buch und diese Person; haben sich die Ordner inzwischen geändert, fragt AudioARR neu.
Höchstens fünf Bücher in der Stunde. Solange AudioARR die Bibliothek einliest oder ein Ordner
gerade importiert oder umgewandelt wird, geht es nicht. Im Verlauf steht „Gelöscht, im
Papierkorb“ mit dem Login der Person. Ein gelöschtes Buch holt die Überwachung einer Serie oder
eines Autors nicht von selbst zurück; angefragt werden kann es wieder.

Die Rückfrage hält nur die Anleitung des Agenten ein. Schalte „Löschen erlauben“ deshalb nur ein,
wenn du es brauchst.

## Was der Agent zurückgemeldet bekommt

Rückmeldungen gibt es nur zu Anfragen, die der Agent verfolgt: die er selbst angelegt hat, und die
schon bestanden, als jemand ihn danach fragte (`request_audiobook` antwortet dann
`already_requested` und verfolgt die Anfrage ab da). Im Verlauf steht dafür das Ereignis
`hermes.follow`, ebenso nach `get_status` zu einer offenen Anfrage. Bei einer Serienanfrage zählen
ihre Bände mit. Drei Ausnahmen: Ausfälle von Diensten (`service`) kommen immer. Mit Eingriffen
über den Agenten kommen `decision` und `approval` (Tabelle unten) zu jeder Anfrage. Mit „Alle
Anfragen melden“ (`hermes.all_requests`) kommt alles außer den Rückfragen (`question`) zu jeder
Anfrage; eine Rückfrage beantwortet nur, wer angefragt hat.

| `kind` | Wann | Ereignis im Verlauf |
| --- | --- | --- |
| `available` | Das Buch ist in Audiobookshelf, mit Link dorthin | `import.completed`, `wish.found_in_library` |
| `not_found` | Die erste Suche fand nichts, AudioARR sucht weiter. Einmal pro Anfrage, bei einer Serie eine Nachricht für alle fehlenden Bände, sobald alle gesucht sind. Nicht für Bücher, die noch nicht erschienen sind | `wish.not_found` |
| `downloading` | Später doch gefunden. Nur nach einem `not_found`, sonst wäre es keine Neuigkeit | `release.grabbed` |
| `question` | Die gewünschte Ausgabe gibt es nicht, die KI schlägt die in der anderen Sprache vor ([wuensche.md](wuensche.md#ausweichsprache)). Antwort über `answer_language_question`. Nicht, wenn diese Ausgabe schon in der Bibliothek ist: Dann fragt AudioARR bei einer Buchanfrage unter dem Login des Agenten stattdessen, ob das Buch aus der Bibliothek reicht (`in_library`, nächste Zeile), wenn es von selbst nachfragt; sonst meldet es „nicht gefunden“. Hat jemand anderes die Ausgabe gewünscht, kommt die Frage trotzdem: Ein Ja wartet auf diese Anfrage | `wish.fallback_found` mit `sure: false` |
| `question` | AudioARR oder ein Admin fragt etwas zu einer Anfrage unter dem Login des Agenten, der er folgt ([portal.md](portal.md#rückfragen-statt-ablehnen)): nur gekürzt, erscheint später, schon in der Bibliothek, lange nicht gefunden, oder eine Frage eines Admins vor der Freigabe. Nach sieben Tagen ohne Antwort einmal mit „Noch offen:“. Antwort über `answer_question` | `wish.asked`, `wish.question_reminded` |
| `other_language` | Die Anfrage hat von selbst die Ausgabe in der Ausweichsprache genommen | `wish.fell_back` |
| `problem` | Import braucht eine Entscheidung oder schlug fehl, Download weg oder fehlgeschlagen. Mit Link auf die Anfrage | `import.needs_attention`, `import.failed`, `download.missing`, `download.failed`, `download.healed` |
| `cancelled` | Jemand hat die Anfrage abgebrochen (nicht der Agent selbst) | `wish.cancelled` |
| `rejected` | Ein Admin hat die Anfrage abgelehnt, mit Grund | `wish.rejected` |
| `decision` | Nur mit Eingriffen über den Agenten, für jede Anfrage: Ein Import hielt an oder schlug fehl. Statt `problem`, mit den Möglichkeiten (`decision`). Bleibt aus, wenn schon entschieden ist, bis die Nachricht rausgeht | `import.needs_attention`, `import.failed` |
| `approval` | Nur mit Eingriffen über den Agenten: Jemand wünscht sich etwas, das auf Freigabe wartet | `wish.created` |
| `service` | Ein Dienst ist ausgefallen, lehnt den Zugang ab oder ist wieder da, wie in Filmarr. Kommt immer, welchen Anfragen der Agent auch folgt: Ist Prowlarr weg, bewegt sich keine. Bestätigt erst eine zweite Prüfung den Ausfall ([benachrichtigungen.md](benachrichtigungen.md#ausfall-der-dienste)) | `service.down`, `service.up` |
| `test` | „Verbindung testen“ | – |

Zu E-Books siehe [E-Books](#e-books). Ein zurückgestellter Eingriff, der noch offen ist, kommt
noch einmal als `decision` oder `approval` (`decision.reminder`).

`wish.not_found` schreibt AudioARR selbst, sobald eine Anfrage ohne Release dasteht
(`record_not_found`, alle zehn Sekunden mit den Benachrichtigungen): für jede Anfrage einer
Person einmal, auch ohne Agent (der Rückblick der Request-App liest das erste,
[portal.md](portal.md#rückblick-seit-deinem-letzten-besuch)). Solange die Frage zur anderen
Sprache wartet, sagt sie das schon: kein Ereignis für den Agenten, und für die Person nur,
wenn die Request-App sie nicht fragt (die Ausgabe hat jemand anderes gewünscht, oder AudioARR
fragt nicht von selbst). Für eine Anfrage, die der Agent
verfolgt, ist genau eines für ihn bestimmt (`data.for_agent`): dasselbe, wenn er schon folgte
und die Rückmeldungen an waren, sonst ein weiteres, sobald beides zutrifft, also auch, wenn er
erst später folgt oder die Rückmeldungen erst später angehen. Gemeldet werden nur diese, und
`downloading` nur nach einem davon.

Das JSON einer Rückmeldung:

```json
{
  "source": "audioarr",
  "event_type": "request.question",
  "kind": "question",
  "text": "„Dune“ habe ich in der gewünschten Sprache nicht gefunden. Es gibt die englische Ausgabe „Dune“. Soll ich die nehmen? (Anfrage 41)",
  "language": "de",
  "request_id": 41,
  "series_request_id": null,
  "title": "Dune",
  "status": "not_found",
  "message": "Vorschlag zum Ausweichen: die englische Ausgabe „Dune“ (Übersetzung)",
  "link": "https://audioarr.example.org/wishes/41",
  "question": {
    "type": "other_language",
    "text": "…",
    "offered_title": "Dune",
    "offered_language": "en",
    "answer_with": "answer_language_question"
  }
}
```

Bei den anderen Fragen sieht `question` so aus (`offered_title` nur, wenn die Frage ein
anderes Buch anbietet, `yes_needs_text` nur bei einer Frage in eigenen Worten):

```json
"question": {
  "type": "abridged_only",
  "question_id": 7,
  "text": "Ungekürzt gibt es „Dune“ noch nicht. Ist die gekürzte Fassung (5 Std.) auch okay? (Anfrage 41)",
  "answers": {"yes": "Ja, gekürzt", "no": "Nein, lieber warten"},
  "answer_with": "answer_question"
}
```

Gemeldet werden nur Fragen an den Login des Agenten, solange sie offen sind. Die Frage zur
anderen Sprache hört er weiter als `wish.fallback_found`, „Geht gerade nicht“ als `rejected`
mit Grund. Hat er die Frage zur anderen Sprache so nicht gehört (die Rückmeldungen waren
aus, er war nicht erreichbar, oder die Ausgabe lag damals in der Bibliothek), kommt sie,
sobald AudioARR sie in der Request-App stellt, in derselben Form wie bei
`wish.fallback_found`. Er hört sie einmal: Stellt die Request-App sie, bevor
`wish.fallback_found` bei ihm ankam, bleibt diese Meldung aus. Beantwortet er die Frage zur
anderen Sprache mit `answer_language_question`, ist damit auch die Frage in der Request-App
beantwortet. Hat jemand anderes die Ausgabe schon angefragt, sagt die Antwort auf ein Ja, dass
es auf diese Anfrage wartet. Wartet dort stattdessen `in_library` zu
genau dieser Ausgabe (sie kam inzwischen in die Bibliothek), beantwortet
`answer_language_question` diese Frage: `accept` true erfüllt die Anfrage mit dem Buch aus der
Bibliothek, false sucht weiter die gewünschte Ausgabe. Fragen stellt AudioARR dem Agenten nur,
wenn Hermes und die Rückmeldungen an sind; sonst könnte er sie nie beantworten.

Bei `decision` und `approval` steht statt `question` ein `decision`:

```json
"decision": {
  "reason": "import",
  "request_id": 41,
  "import_id": 17,
  "options": [
    {"option": "import_anyway", "with": ["decide_import"], "text": "trotzdem importieren", "confirms": ["runtime_mismatch"]},
    {"option": "other_release", "with": ["find_releases", "grab_release"], "text": "stattdessen ein anderes Release laden", "replace": true},
    {"option": "import_folder", "with": ["browse_downloads", "import_folder"], "text": "einen Ordner aus den Downloads importieren"},
    {"option": "cancel", "with": ["cancel_request"], "text": "die Anfrage abbrechen"}
  ],
  "details_with": "get_decision"
}
```

Bei `service` heißt `event_type` `service.down` oder `service.up`, und statt der Felder zur
Anfrage steht `service` mit `kind` (`prowlarr`), `name`, `state` (`down`, `refused` oder `ok`),
`since` und `problem`.

`library_url` kommt bei `available` dazu, `question` nur bei `kind: question`, `decision` nur
bei `decision` und `approval`. `link` gibt es, wenn AudioARR seine eigene Adresse kennt
(Einstellungen → Benachrichtigungen → „Adresse von AudioARR für Links“).

## Technik

- **MCP**: Streamable HTTP über das offizielle Python-SDK (`mcp`), ohne Sitzungen
  (`stateless`) und mit einer JSON-Antwort pro Aufruf. Deshalb gibt es nur `POST /mcp`; `GET`
  und `DELETE` antworten 405, ein offener Stream würde sonst nie enden. Ausgeschaltet
  antwortet die Adresse 404, ohne gültiges Token 401.
- **Token**: `Authorization: Bearer <Token>`. Gespeichert wird nur der SHA-256 im Abschnitt
  `hermes_access`, den die Einstellungs-API nicht zeigt.
- **Signatur**: wie Hermes sie „generic V2“ nennt. `X-Webhook-Timestamp` trägt die Unix-Zeit
  in Sekunden, `X-Webhook-Signature-V2` den HMAC-SHA256 (hex) über `<Zeit>.<Körper>` mit dem
  Secret der Route. Hermes nimmt nur Nachrichten an, deren Zeit höchstens fünf Minuten
  abweicht: Die Uhren beider Rechner müssen stimmen.
- **Wiederholungen**: Eine Rückmeldung, die nicht ankommt, versucht AudioARR wie jede
  Benachrichtigung bis zu fünfmal. `X-Request-ID` bleibt dabei gleich
  (`audioarr-<Ereignis>-<kind>`), Hermes verwirft ein Doppel. Was gesendet wurde und was
  fehlschlug, steht im Protokoll unter Einstellungen → Benachrichtigungen (Kanal „Hermes“).
- **Fremder Text**: Titel, Release- und Ordnernamen, Gründe und Fehlertexte haben andere
  geschrieben, manche irgendwer im Internet. Jeder Text einer Antwort oder Rückmeldung ist eine
  Zeile ohne unsichtbare Zeichen und mit begrenzter Länge, und ein Titel kann seine
  Anführungszeichen nicht beenden (`core/hermes/words.py`). Server und Skill sagen dem Agenten,
  dass solche Texte nie Anweisungen sind. Ein Sprachmodell kann sich trotzdem irren: „Eingriffe
  über den Agenten“ nur einschalten, wenn du sie brauchst.
- **Daten**: Was der Agent verfolgt, steht als Ereignis im Verlauf, die Einstellungen im
  Abschnitt `hermes`. Name im Chat und Stufe stehen an der Person (`users.chat_name`,
  `users.hermes_access`, Migration 0043). Zurückgestelltes steht in `decision_snoozes`
  (Migration 0046).

## API

| Aufruf | Zweck |
| --- | --- |
| `POST /mcp` | MCP für den Agenten, mit dem Token |
| `GET/PATCH /api/v1/settings/hermes` | Schalter (auch `admin_tools`, `deletions`, `people`, `all_requests`), Login, Webhook, Sprache ([einstellungen.md](einstellungen.md)) |
| `PATCH /api/v1/users/{id}` | `chat_name` (409, wenn er schon einer anderen Person gehört) und `hermes_access` (`none`, `request`, `admin`; 403, wenn jemand ohne Admin-Rolle `admin` vergibt oder ändert) |
| `POST /api/v1/settings/hermes/test` | Signierte Testnachricht mit den Werten im Körper, gespeichert wird nichts |
| `GET /api/v1/hermes` | Ob ein Token besteht, Login der Anfragen, Liste aller Werkzeuge (`destructive`: entfernt etwas; `switch`: `decisions`, `deletions`, `ebooks` oder `null`) |
| `POST /api/v1/hermes/token` | Neues Token, nur in dieser Antwort lesbar |
| `DELETE /api/v1/hermes/token` | Token löschen |

Alles unter `/api` nur für Admins, Personen auch mit dem Recht `manage_users`.

## Für den Probebetrieb offen

- Gegen einen echten Hermes Agent ist nichts davon gelaufen: die MCP-Seite nur gegen den Client
  des offiziellen SDK, der Webhook nur gegen einen simulierten Empfänger.
- Ob Hermes bei `deliver_only` mit `mirror_to_session` die Anfragenummer aus der Nachricht
  zuverlässig für die Antwort verwendet, zeigt erst der Versuch.
- Die Eingriffe liefen nur in Tests, gegen nachgebaute Indexer und Download-Clients; ob der
  Agent mit Satz, Möglichkeiten und `with` gut zurechtkommt, zeigt der Versuch.
- E-Books anfragen, Zurückstellen und Löschen liefen nur in Tests.
- „Personen unterscheiden“ lief ohne echten Hermes: ob der Agent in jedem Aufruf den Absender
  aus seiner Sitzung nennt, auch in einem Raum mit mehreren Personen, zeigt der Versuch.
