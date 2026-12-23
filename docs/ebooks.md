# E-Books

Wer Hörbücher anfragen darf, kann auch E-Books anfragen. E-Books sind ein eigener, schlanker Weg
neben den Hörbüchern: eigene Anfragen, eigener Ordner, keine Qualitätsprofile, keine Umwandlung.
Ab Werk ist das aus.

## Einschalten

Einstellungen → Wunsch-Portal → Karte **E-Books**:

- **E-Books anfragen erlauben**
- **E-Book-Ordner:** ein vorhandener, beschreibbarer Ordner, zum Beispiel der Ordner einer
  E-Book-Bibliothek in Audiobookshelf. Er muss getrennt von der Hörbuch-Bibliothek und den
  Download-Ordnern liegen. Im Container muss er eingebunden sein.

Außerdem braucht Prowlarr mindestens einen Indexer, der die Kategorie Bücher (7000) führt. Gesucht
wird über dieselben Indexer-Einstellungen wie bei Hörbüchern, heruntergeladen über qBittorrent oder
SABnzbd in derselben Kategorie.

Audiobookshelf zeigt die Dateien, sobald der Ordner dort eine Bibliothek vom Typ **Bücher** ist.
AudioARR stößt für E-Books keinen Scan an.

## Anfragen

In der Request-App in der Ansicht [Bücherregal](portal.md#bücherregal): oben **E-Books** wählen,
suchen, Buch antippen, **E-Book anfragen** oder **In den Korb**.

Die Suche fragt denselben Katalog wie bei Hörbüchern (Audible). Ein Buch, das es dort nicht gibt,
lässt sich mit Titel, Autor und Sprache selbst eintragen.

Freigabe und Grenzen gelten wie bei Hörbüchern: Braucht ein Wunsch eine Freigabe, braucht sie auch
das E-Book, und offene sowie in sieben Tagen angefragte E-Books zählen zur selben Grenze.

## Ablauf

| Zustand | Bedeutung |
| --- | --- |
| Wartet auf Freigabe | Ein Admin gibt frei oder lehnt ab |
| Wird gesucht | Die Suche läuft |
| Nicht gefunden | Kein Treffer ist sicher das Buch. AudioARR sucht alle 6 Stunden wieder |
| Wird geladen | Liegt im Download-Programm |
| Fertig | Die Datei liegt im E-Book-Ordner |
| Fehlgeschlagen | Ablegen ging nicht, der Grund steht dabei. Nach dem Beheben **Neu suchen** |

- Automatisch geladen wird nur ein Treffer, der sicher das Buch ist. Bevorzugt werden EPUB, dann
  AZW3, MOBI und PDF.
- Die Ablage nutzt die Ordnervorlagen und die Übertragungsart der Hörbuch-Bibliothek. Die Datei im
  Download bleibt liegen, damit ein Torrent weiter seedet.
- Der [MyAnonamouse-Schutz](mam.md) gilt auch für E-Books.
- Wird eine Anfrage zurückgezogen, entfernt AudioARR einen noch unvollständigen Download. Ein
  fertiger Download seedet weiter.

## Admin-Seite

Ist das eingeschaltet, hat der Admin-Bereich die Seite **E-Books**: alle Anfragen, freigeben,
ablehnen (mit Grund), neu suchen, abbrechen. Admins sehen dort außerdem die Treffer der letzten
Suche und können einen von Hand laden, auch einen abgelehnten.

Wer die Rechte für Wünsche hat (ansehen oder verwalten), sieht die Seite ebenfalls.

## Benachrichtigungen

Admins bekommen Meldungen zu neuen, geladenen, fertigen und gescheiterten E-Books über die
eingerichteten [Kanäle](benachrichtigungen.md#was-wohin-geht), in denselben Gruppen wie bei
Hörbüchern. Wer angefragt hat, bekommt für E-Books noch keine
Nachricht. Der Stand steht in der Request-App unter **Unterwegs**.

## API

| Aufruf | Wer | Zweck |
| --- | --- | --- |
| `GET /api/v1/ebooks/config` | alle | ob E-Books an sind |
| `GET /api/v1/ebooks/mine` | alle | eigene Anfragen |
| `POST /api/v1/ebooks` | alle mit Recht zu wünschen | `{asin}` oder `{title, author, language}` |
| `DELETE /api/v1/ebooks/{id}` | eigene oder Verwalter | zurückziehen oder abbrechen |
| `GET /api/v1/ebooks` | Wünsche ansehen oder verwalten | alle Anfragen |
| `POST /api/v1/ebooks/{id}/approve`, `/reject`, `/retry` | Wünsche verwalten | entscheiden, neu suchen |
| `GET /api/v1/ebooks/{id}/releases` | Admin | Treffer der letzten Suche |
| `POST /api/v1/ebooks/{id}/releases/{release_id}/grab` | Admin | diesen Treffer laden |

## Grenzen

- Noch nicht an echten Indexern und Download-Programmen ausprobiert.
- Keine Reihen-Anfragen und keine Formatwahl je Person.
- AudioARR merkt sich nur die E-Books, die über AudioARR kamen. Was sonst im Ordner liegt, kennt es
  nicht.
