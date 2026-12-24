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
- **Bibliothek in Audiobookshelf:** die Bibliothek, die diesen Ordner zeigt
  ([In Audiobookshelf lesen](#in-audiobookshelf-lesen)).
- **Cover im Hochformat suchen** (an): siehe [Cover](#cover).

Außerdem braucht Prowlarr mindestens einen Indexer, der die Kategorie Bücher (7000) führt. Gesucht
wird über dieselben Indexer-Einstellungen wie bei Hörbüchern, heruntergeladen über qBittorrent oder
SABnzbd in derselben Kategorie.

## In Audiobookshelf lesen

Gelesen wird im Reader von Audiobookshelf. Dafür braucht der E-Book-Ordner dort eine eigene
Bibliothek:

1. In Audiobookshelf eine Bibliothek vom Typ **Bücher** anlegen, die den E-Book-Ordner zeigt. Die
   Option **Nur Hörbücher** muss dort aus sein, sonst blendet Audiobookshelf E-Books aus.
2. In AudioARR unter Einstellungen → Wunsch-Portal → **E-Books** diese Bibliothek wählen. Adresse
   und Token kommen aus der Verbindung zu Audiobookshelf.

Liegt ein E-Book im Ordner, lässt AudioARR die Bibliothek scannen und wartet, bis das Buch dort
steht. Danach:

- Das Buch bekommt den Tag der Personen, die es angefragt haben, wie ein Hörbuch
  ([Tags](bibliothek.md#wer-angefragt-hat-tags-in-audiobookshelf)). Damit sieht es auch, wessen
  Konto auf die eigenen Bücher begrenzt ist.
- Die Personen bekommen ihre [Nachricht](#benachrichtigungen).
- In der App steht der Knopf **In Audiobookshelf lesen**: am Buch im Regal, unter **Unterwegs**,
  unter „Meine Hörbücher“ und auf der Admin-Seite. Er öffnet das Buch in Audiobookshelf, dort
  startet **Lesen** den Reader.

Steht das Buch nach 15 Minuten noch nicht dort, geht die Nachricht ohne Link hinaus, und auf der
Admin-Seite steht der Hinweis, die Bibliothek zu prüfen. Antwortet Audiobookshelf gar nicht, wartet
AudioARR einen Tag. Alle 6 Stunden und nach einer Änderung der Einstellungen gleicht AudioARR die
Links mit der Bibliothek ab.

Ohne gewählte Bibliothek geht die Nachricht hinaus, sobald die Datei im Ordner liegt, und es gibt
keinen Knopf.

## Anfragen

In der Request-App in der Ansicht [Bücherregal](portal.md#bücherregal): oben **E-Books** wählen,
suchen, Buch antippen, **E-Book anfragen** oder **In den Korb**.

Die Suche fragt denselben Katalog wie bei Hörbüchern (Audible). Ein Buch, das es dort nicht gibt,
lässt sich mit Titel, Autor und Sprache selbst eintragen.

Hat schon jemand dasselbe E-Book angefragt, kommt man zu dieser Anfrage dazu: Es wird einmal
geladen, und alle bekommen Nachricht und Knopf. Wer zurückzieht, nimmt nur sich heraus, solange
noch jemand anderes wartet. Diese gemeinsame Anfrage zählt nur bei der ersten Person zur Grenze.

Freigabe und Grenzen gelten wie bei Hörbüchern: Braucht ein Wunsch eine Freigabe, braucht sie auch
das E-Book, und offene sowie in sieben Tagen angefragte E-Books zählen zur selben Grenze.

## Cover

Der Katalog kennt nur das quadratische Cover des Hörbuchs. Das hochformatige des E-Books sucht
AudioARR bei **Apple Books** (iTunes Search API, ohne Anmeldung) und nimmt es nur, wenn Titel und
Autor dort dasselbe Buch sind. An Apple gehen Suchwort oder Titel und Autor, vom Server aus und nicht
vom Gerät der Person. Das Bild selbst lädt der Browser von Apples Bildserver, wie bei Audible.

- AudioARR fragt höchstens 15-mal in der Minute und merkt sich die Antworten. Beim ersten Öffnen
  kommen die Cover deshalb nach und nach.
- Ohne Treffer bleibt das quadratische Cover, im Regal auf einem Umschlag mit der Aufschrift
  „E-Book“.
- Steht das E-Book in Audiobookshelf und Apple kennt es nicht, nimmt AudioARR das Cover aus
  Audiobookshelf.
- **Cover im Hochformat suchen** aus: Apple wird nicht gefragt.

## Ablauf

| Zustand | Bedeutung |
| --- | --- |
| Wartet auf Freigabe | Ein Admin gibt frei oder lehnt ab |
| Wird gesucht | Die Suche läuft |
| Nicht gefunden | Kein Treffer ist sicher das Buch. AudioARR sucht alle 6 Stunden wieder |
| Wird geladen | Liegt im Download-Programm |
| Fertig | Die Datei liegt im E-Book-Ordner. Der Knopf zum Lesen kommt dazu, sobald Audiobookshelf das Buch zeigt |
| Fehlgeschlagen | Ablegen ging nicht, der Grund steht dabei. Nach dem Beheben **Neu suchen** |

- Automatisch geladen wird nur ein Treffer, der sicher das Buch ist. Bevorzugt werden EPUB, dann
  AZW3, MOBI und PDF.
- Die Ablage nutzt die Ordnervorlagen und die Übertragungsart der Hörbuch-Bibliothek. Die Datei im
  Download bleibt liegen, damit ein Torrent weiter seedet.
- Abgelegt wird nur, was auch dem Inhalt nach ein EPUB, AZW3, MOBI oder PDF ist, bis 2 GB. Ein
  Programm mit dem Namen `buch.epub` bleibt im Download, die Anfrage nennt dann den Grund.
- Der [MyAnonamouse-Schutz](mam.md) gilt auch für E-Books.
- Wird eine Anfrage zurückgezogen, entfernt AudioARR einen noch unvollständigen Download. Ein
  fertiger Download seedet weiter.

## Über den Chat-Agenten

Ist Hermes angeschlossen, lassen sich E-Books auch im Chat anfragen und zurückziehen, mit
denselben Grenzen und derselben Freigabe, und der Agent hört, was daraus wird
([hermes.md](hermes.md#e-books)).

## Admin-Seite

Ist das eingeschaltet, hat der Admin-Bereich die Seite **E-Books**: alle Anfragen, freigeben,
ablehnen (mit Grund), neu suchen, abbrechen. Admins sehen dort außerdem die Treffer der letzten
Suche und können einen von Hand laden, auch einen abgelehnten.

Wer die Rechte für Wünsche hat (ansehen oder verwalten), sieht die Seite ebenfalls.

## Benachrichtigungen

Admins bekommen Meldungen zu neuen, geladenen, fertigen und gescheiterten E-Books über die
eingerichteten [Kanäle](benachrichtigungen.md#was-wohin-geht), in denselben Gruppen wie bei
Hörbüchern.

Wer angefragt hat, bekommt dieselben [eigenen Nachrichten](benachrichtigungen.md#nachrichten-pro-person-ap-192)
wie bei einem Hörbuch: freigegeben, abgelehnt (mit Grund), Download gestartet (Vorgabe aus) und
**ist da** mit dem Link in Audiobookshelf. Anlässe, Weg und Sprache wählt jede Person im
Profil, einen eigenen Schalter für E-Books gibt es nicht. Admins bekommen sie für ihre eigenen
E-Books nur, wenn sie dort etwas gewählt haben.

Der Stand steht in der Request-App unter **Unterwegs** (Bücherregal) und unter „Meine Hörbücher“ in
beiden Ansichten. Fertige E-Books stehen dort 30 Tage unter „Bereit zum Lesen“, danach unter
„Früher“.

## API

| Aufruf | Wer | Zweck |
| --- | --- | --- |
| `GET /api/v1/ebooks/config` | alle | ob E-Books an sind (`enabled`) und Cover gesucht werden (`portrait_covers`) |
| `POST /api/v1/ebooks/covers` | alle | hochformatige Cover für bis zu 100 Bücher, `{language, query, books: [{title, authors, series}]}`. `pending`: in ein paar Sekunden noch einmal fragen |
| `GET /api/v1/ebooks/mine` | alle | eigene Anfragen, auch die, zu denen man dazukam |
| `POST /api/v1/ebooks` | alle mit Recht zu wünschen | `{asin}` oder `{title, author, language}` |
| `DELETE /api/v1/ebooks/{id}` | eigene oder Verwalter | zurückziehen oder abbrechen. Mit `?only_me=true` nimmt auch ein Verwalter nur sich heraus. Antwort `null`: Die Anfrage läuft für andere weiter |
| `GET /api/v1/ebooks` | Wünsche ansehen oder verwalten | alle Anfragen |
| `POST /api/v1/ebooks/{id}/approve`, `/reject`, `/retry` | Wünsche verwalten | entscheiden, neu suchen |
| `GET /api/v1/ebooks/{id}/releases` | Admin | Treffer der letzten Suche |
| `POST /api/v1/ebooks/{id}/releases/{release_id}/grab` | Admin | diesen Treffer laden |

## Grenzen

- Noch nicht an echten Indexern und Download-Programmen ausprobiert. Der Weg nach Audiobookshelf ist
  mit 2.38 und 3.0 ausprobiert.
- Der Knopf führt auf die Seite des Buchs, nicht gleich in den Reader: Audiobookshelf hat keinen
  Link dorthin.
- Kein Versand an Kindle oder Tolino.
- Keine Reihen-Anfragen und keine Formatwahl je Person.
- AudioARR merkt sich nur die E-Books, die über AudioARR kamen. Was sonst im Ordner liegt, kennt es
  nicht.
