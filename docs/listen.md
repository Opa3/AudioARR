# Listen aus Goodreads, Hardcover und Audible (UP-20)

Wie die Import-Listen von Readarr und Seerr: Eine Person verbindet ihre Leseliste oder ihren
Audible-Merkzettel, AudioARR gleicht sie regelmäßig ab und fragt neue Bücher darauf **in ihrem
Namen** an. Es gelten ihre Rechte, ihre Freigabe und ihre Grenzen, als hätte sie selbst auf
„Anfragen“ gedrückt.

Wer Listen verbinden darf: Admins und alle mit dem Recht `request_advanced` („Erweitert
anfragen“). Admins sehen unter **Listen** im Admin-Bereich alle Listen und können eine Liste für
eine andere Person anlegen. In der Request-App steht unter **Profil → Meine Listen** nur die
eigene. Pro Person höchstens 10 Listen.

## Quellen

| Quelle | Was AudioARR liest | Abgleich |
| --- | --- | --- |
| Goodreads-Regal | Den RSS-Feed eines Regals (`/review/list_rss/{id}?shelf=…`), 100 Einträge pro Seite, höchstens 20 Seiten (2000 Einträge) | regelmäßig |
| Goodreads-Export | Die CSV-Datei aus „My Books → Import and export“, Bücher eines Regals (Spalte „Exclusive Shelf“ oder „Bookshelves“), bis 10 MB | nur beim Hochladen |
| Hardcover | Bücher mit Status „Want to Read“ oder „Currently Reading“, oder eine eigene Liste, über die GraphQL-API | regelmäßig |
| Audible-Merkzettel | Den Merkzettel eines Audible-Shops (audible.de, .com, .co.uk) als angemeldetes Gerät, 50 Einträge pro Seite, höchstens 1000 | regelmäßig, sobald verbunden |

**Goodreads** hat keine API mehr. Als Link geht das Profil (`goodreads.com/user/show/123-name`),
die Regalseite (`goodreads.com/review/list/123-name?shelf=to-read`), der RSS-Link oder nur die
Nummer. Ohne Regal nimmt AudioARR `to-read` („Want to Read“). Ist das Profil privat, liefert nur
der RSS-Link unten auf der Regalseite etwas: er enthält einen Schlüssel (`key=…`), den AudioARR
verschlüsselt speichert und nie wieder ausgibt. Aus dem Feed kommen Titel, Autor, ISBN, das Datum
„hinzugefügt“, Cover und Link zum Buch.

Für Regale mit mehr als 2000 Büchern ist der **Export** da: einmal hochladen, AudioARR arbeitet
alle Einträge ab. Ein neuer Export ersetzt den alten; was darin fehlt, gilt als „nicht mehr auf
der Liste“.

**Hardcover** nimmt das Token aus den Einstellungen (Abschnitt `hardcover`), oder ein eigenes
Token der Liste, etwa für das Konto einer anderen Person. Das eigene Token wird verschlüsselt
gespeichert. „Listen laden“ holt die eigenen Listen des Kontos zur Auswahl. Kennt Hardcover zu
einem Buch Hörbuch-Ausgaben mit ASIN, nimmt AudioARR die in der passenden Sprache direkt.

**Audible** hat für den Merkzettel keine offene API. AudioARR liest ihn wie die Audible-App:
als Gerät des Amazon-Kontos (nach dem Vorbild der Python-Bibliothek `audible` von mkb79, ohne
sie einzubinden).

1. Liste mit Quelle „Audible-Merkzettel“ und dem Shop anlegen. Sie wartet dann auf die Anmeldung
   und wird nicht abgeglichen.
2. Auf der Seite der Liste „Bei Amazon anmelden“: AudioARR baut die Anmeldeseite der
   Audible-App (OAuth mit PKCE). Die Person öffnet sie in ihrem Browser und meldet sich bei
   Amazon an, mit Passwort und gegebenenfalls zweitem Faktor. AudioARR sieht das Passwort nie.
3. Amazon landet danach auf einer leeren Seite (`/ap/maplanding`). Deren Adresse enthält einen
   Code, der nur wenige Minuten gilt. Die Person fügt sie ein, AudioARR meldet sich damit als
   Gerät „Audible for iPhone“ an (`/auth/register`) und speichert das Gerätezertifikat
   (`adp_token`, privater Schlüssel) und den Refresh-Token verschlüsselt mit der Liste. Der erste
   Abgleich startet sofort.
4. Jede Anfrage an den Merkzettel wird mit dem Geräteschlüssel signiert. Die Einträge tragen die
   ASIN, eine Suche ist nicht nötig.
5. „Neu verbinden“ ersetzt das Gerät, „Liste trennen“ meldet es bei Amazon wieder ab. Klappt das
   nicht (Amazon nicht erreichbar), steht das Gerät weiter in der Geräteliste des Amazon-Kontos
   und lässt sich dort entfernen. Wird es dort entfernt, meldet der nächste Abgleich „neu mit
   Audible verbinden“.

Mit **Prüfen** liest AudioARR die Liste einmal, ohne etwas zu speichern, und zeigt die Zahl der
Einträge und die ersten Titel.

## Abgleich

- Der Job `lists.check` schaut beim Start und alle 15 Minuten, welche Listen fällig sind
  (Abstand pro Liste 1 bis 168 Stunden, Voreinstellung 6), und stellt für jede einen Job
  `lists.sync` ein (einer pro Liste, nie zwei gleichzeitig). „Jetzt abgleichen“ tut dasselbe
  sofort.
- Neue Einträge kommen dazu, Einträge, die nicht mehr auf der Liste stehen, bekommen „nicht mehr
  auf der Liste“. AudioARR zieht deshalb **nie** eine Anfrage zurück. Kommt ein Eintrag wieder,
  ist er wieder normal da.
- **Nur neue Einträge anfragen**: Was beim ersten Abgleich schon auf der Liste steht, wird nur
  vermerkt („Übersprungen“). „Erneut suchen“ holt einzelne davon trotzdem.
- Pro Abgleich höchstens 50 Abfragen bei Audible. Bleibt etwas liegen, geht es drei Minuten später
  weiter, bis alles abgearbeitet ist.
- Schlägt das Lesen fehl (privates Profil, falsches Token, Quelle nicht erreichbar), steht der
  Grund an der Liste und einmal im Verlauf (`list.failed`). Der nächste Versuch kommt beim
  nächsten fälligen Abgleich.

## Welche Ausgabe gemeint ist

Die Sprache der Hörbücher ist die der Liste, sonst die Suchsprache der Person, sonst die
allgemeine. Dann der Reihe nach:

1. Die ASIN aus der Liste (Hardcover), oder eine Hörbuch-Ausgabe in der Sprache.
2. Die Suche bei Audible nach Titel und erstem Autor. Die Serie in Klammern, die Goodreads an
   Titel hängt („(The Stormlight Archive, #1)“), fällt dabei weg. Ein sicherer Treffer braucht
   einen fast gleichen Titel (Untertitel zählen nicht) und einen passenden Nachnamen beim Autor;
   ohne Autor muss der Titel praktisch gleich sein. Ungekürzte Ausgaben gewinnen.
3. Sonst wird der Eintrag **unklar**, mit bis zu fünf Vorschlägen von Audible, auch aus anderen
   Sprachen. Auf der Seite der Liste wählt man „Das ist es“, trägt eine andere ASIN ein oder
   ignoriert den Eintrag. Die Entscheidung bleibt bei jedem weiteren Abgleich.

## Was mit einem Buch passiert

| Zustand | Bedeutung |
| --- | --- |
| Angefragt | Wunsch der Person angelegt (Grund „aus der Liste „Name““), mit Qualitätsprofil der Liste. Ohne Recht `auto_approve` wartet er auf Freigabe |
| War schon gewünscht | Jemand anderes hat es schon angefragt: die Person bekommt „Benachrichtige mich“ dazu. In der Request-App heißt der Zustand „War schon angefragt“ |
| Auf der Merkliste | Erscheint später (oder die Liste ist auf „Nur auf die Merkliste“ gestellt): steht auf der Merkliste der Person und wird am Erscheinungstag angefragt ([portal.md](portal.md#merkliste-und-serie-folgen-ap-182)) |
| Schon da | Liegt schon in der Bibliothek, auch als andere Ausgabe des Buchs: Audible führt manche Bücher unter zwei ASINs, und die Liste einer Audible-Bibliothek nennt die gekaufte. Es wird nichts angefragt |
| Unklar | Keine sichere Ausgabe gefunden, siehe oben |
| Grenze erreicht | Grenze der Person (offene Anfragen, pro Woche, Merkliste). Neuer Versuch bei jedem Abgleich |
| Darf nicht anfragen | Der Person fehlt das Recht `request`. Neuer Versuch bei jedem Abgleich |
| Fehler | Audible war nicht erreichbar. Neuer Versuch bei jedem Abgleich |
| Übersprungen, Ignoriert | Bekommt nichts, bis jemand „Erneut suchen“ drückt |

Der Admin-Bereich zeigt den Zustand als Abzeichen in seinen Farben. Die Request-App sagt ihn als
Wort mit Punkt in ihren ([oberflaeche.md](oberflaeche.md#stand-in-worten)): blau für Wartet,
Angefragt, War schon angefragt und Auf der Merkliste, grün nur für Schon da, gelb für Unklar
(hier muss die Person wählen), grau für den Rest, nie rot.

Eine Liste zu trennen löscht nur die Liste und ihre Einträge. Anfragen und Merkliste bleiben.

## API

Alle unter `/api/v1/lists`, mit Recht `request_advanced`. Fremde Listen gibt es für Nicht-Admins
nicht (404). Mit dem API-Schlüssel muss `owner` angegeben werden.

| Aufruf | Zweck |
| --- | --- |
| `GET /lists` (`?mine=true`) | Listen mit Zählern pro Zustand, letztem und nächstem Abgleich |
| `POST /lists`, `POST /lists/test` | Anlegen (der erste Abgleich startet sofort), Prüfen ohne Speichern |
| `GET`, `PATCH`, `DELETE /lists/{id}` | Ansehen, ändern (Quelle, Person und „nur neue“ bleiben), trennen |
| `POST /lists/{id}/sync` | Jetzt abgleichen (202) |
| `GET /lists/{id}/items` | Einträge, Filter `state` (mehrfach), `removed=true`, `offset`, `limit` |
| `POST /lists/{id}/items/{item}/match`, `/ignore`, `/retry` | Ausgabe festlegen (`{"asin": …}`), ignorieren, erneut suchen |
| `POST /lists/{id}/import?file_name=…` | Goodreads-Export hochladen (CSV als Body) |
| `POST /lists/hardcover/lists` | Eigene Listen eines Hardcover-Tokens |
| `POST /lists/{id}/audible/login` | Anmeldung bei Amazon starten, gibt die Adresse zum Öffnen |
| `POST /lists/{id}/audible/connect` | Mit der Adresse nach der Anmeldung (`{"url": …}`) das Gerät anmelden |

Schlüssel, Tokens und das Audible-Gerät kommen nie zurück, nur `has_key`, `has_token` und
`audible.connected` mit dem Namen des Kontos.

## Noch offen

- Der echte Abgleich mit Goodreads, Hardcover und Audible ist ungetestet: Die
  Entwicklungsumgebung erreicht keinen der drei. Das gehört in den Probebetrieb
  ([abnahme.md](abnahme.md)). Bei Audible besonders: ob Amazon die Anmeldung so annimmt, und ob
  der Merkzettel das Datum „hinzugefügt“ liefert (sonst fehlt es an den Einträgen).
