# Usenet über SABnzbd (AP-048)

Usenet ist eine zweite Quelle neben MyAnonamouse. Die Usenet-Indexer kommen aus Prowlarr, wie
MyAnonamouse auch; geladen wird mit SABnzbd. Ohne beides bleibt alles wie vorher: nur
MyAnonamouse, nur qBittorrent.

Code: `backend/src/audioarr/integrations/download_clients/sabnzbd.py` (Adapter),
`integrations/indexers/prowlarr.py` (Usenet-Indexer), `core/downloads.py` (Download,
Fehlschlag, Aufräumen), `connections.py` (`search_settings`, `usenet_active`,
`download_client_for`), `jobs/pipeline.py` (Abruf beider Clients).

## Einrichten

1. In Prowlarr die Usenet-Indexer anlegen und aktivieren. AudioARR fragt alle aktiven
   Usenet-Indexer, die eine Audio-Kategorie haben (3000 bis 3999 außer Audio/Video 3020).
   Audio/Audiobook (3030) muss nicht dabei sein, siehe „Suche und Bewertung“.
2. In AudioARR unter Einstellungen → Verbindungen:
   - **Prowlarr**: „Usenet-Indexer mitsuchen“ einschalten (`prowlarr.usenet`).
   - **SABnzbd**: Adresse, API-Key (Config → General, **nicht** der NZB-Key), Kategorie
     (Standard `audioarr`), optional Speicherpfad und Pfadzuordnungen.
3. „Testen“ bei SABnzbd zeigt die Version und ob der Key stimmt. Der Prowlarr-Test nennt die
   Usenet-Indexer, bei denen gesucht wird, und sagt, wenn SABnzbd noch fehlt.

Gesucht wird im Usenet erst, wenn beides stimmt: Schalter an **und** SABnzbd mit Adresse,
API-Key und Kategorie. Ein Usenet-Treffer ohne SABnzbd ließe sich nie laden und würde als
bester Treffer einen Torrent verdrängen.

| Einstellung | Abschnitt | Standard | Wirkung |
| --- | --- | --- | --- |
| `usenet` | `prowlarr` | aus | Usenet-Indexer aus Prowlarr mitsuchen |
| `url`, `api_key` | `sabnzbd` | leer | Zugang zu SABnzbd. Der Key ist ein Geheimnis wie alle anderen |
| `category` | `sabnzbd` | `audioarr` | Eigene Kategorie. AudioARR legt sie an, wenn es sie nicht gibt, und fasst nur Aufträge dieser Kategorie an. SABnzbd schreibt Kategorien klein |
| `save_path` | `sabnzbd` | leer | Ordner der Kategorie, wie SABnzbd ihn sieht. Leer: SABnzbd nimmt einen Ordner mit dem Namen der Kategorie im Ordner für fertige Downloads. Nie die Bibliothek oder ein Ordner darin: dann schlägt der Verbindungstest fehl und AudioARR lädt nichts (gilt auch für qBittorrent) |
| `path_mappings` | `sabnzbd` | – | Nur nötig, wenn SABnzbd den Download-Ordner unter einem anderen Pfad sieht als AudioARR |
| `remove_after_import` | `sabnzbd` | an | Auftrag und Ordner nach dem Import entfernen |
| `preferred_protocol` | `search` | `torrent` | Bevorzugte Quelle, wenn beide gesucht werden: `torrent`, `usenet` oder `none` |

## Suche und Bewertung

- Eine Suche fragt den einen MyAnonamouse-Eintrag (wie bisher) und dazu jeden Usenet-Indexer.
  Gibt es keinen MAM-Eintrag, reicht Usenet allein.
- MyAnonamouse wird in Audio/Audiobook (3030) gefragt, Usenet-Indexer in ganz Audio (3000).
  Viele Usenet-Indexer führen Hörbücher unter Audio/Other (3050), Audio/Lossless (3040),
  Audio/MP3 (3010) oder nur unter Audio, und Prowlarr gibt nur Treffer der gefragten
  Kategorien zurück; mit 3030 allein käme von solchen Indexern nichts an. Ausgelassen werden
  Usenet-Treffer, die nur Audio/Video (3020, Musikvideos) oder gar keine Audio-Kategorie
  tragen (E-Books, Filme). Ob ein Treffer das Buch ist, entscheidet danach die Bewertung.
- Ein Usenet-Treffer trägt `protocol = usenet` (gespeichert in `releases.attributes`, keine
  Migration). Die API liefert `protocol` an jedem Release, die Trefferliste zeigt ein
  Abzeichen „Usenet“.
- Seeder, Mindest-Seeder und Freeleech gelten nur für Torrents. Ein Usenet-Treffer wird dafür
  weder abgelehnt noch belohnt.
- Die bevorzugte Quelle bekommt 15 Punkte, so viel wie die bevorzugte Art (Lesung oder
  Hörspiel). Ein besseres Format gewinnt trotzdem. Die Punkte gibt es nur, solange Usenet
  wirklich gesucht wird.
- Release-Namen aus dem Usenet folgen keinem festen Schema wie bei MAM. Der Parser liest sie
  wie Ordnernamen; ein Treffer muss Titel und Autor erkennen lassen, sonst wird er nicht
  automatisch geladen.

## Download

- Jedes Release geht an den Client seines Protokolls: Usenet an SABnzbd, Torrents an
  qBittorrent. Ein Usenet-Release an qBittorrent (oder umgekehrt) lehnt AudioARR ab.
- AudioARR holt die NZB-Datei selbst von Prowlarr und lädt sie in SABnzbd hoch
  (`mode=addfile`), mit dem Release-Namen als Auftragsname. SABnzbd braucht so keinen Weg zu
  Prowlarr, und der Link mit Prowlarrs API-Key landet nie in SABnzbds Verlauf. Die NZB wird mit
  einem eigenen HTTP-Client geholt, der SABnzbd-Key geht nie an einen Indexer.
- Ein Auftrag gleichen Namens in der Kategorie, der nicht fehlgeschlagen ist, wird nicht noch
  einmal angelegt.
- Kein Seeding: Mindest-Seedzeit und Seed-Grenzen gelten nicht.
- `downloads.client` ist `sabnzbd`. `downloads.poll` fragt beide Clients nacheinander, jeden nur,
  wenn er Downloads hat. Fällt SABnzbd aus, läuft qBittorrent weiter und umgekehrt.

| SABnzbd meldet | AudioARR tut |
| --- | --- |
| Warteschlange: Queued, Grabbing, Propagating | `queued` |
| Downloading, Fetching | `downloading`, mit Prozent und Restzeit |
| Paused | `paused` |
| Verlauf: Verify, Repair, Extracting, Moving, ... | `checking`: die Dateien sind noch nicht fertig |
| Completed | Import-Auftrag wie bei Torrents, Pfad über die Pfadzuordnungen von SABnzbd |
| Failed (fehlende Artikel, gelöscht, defektes Archiv) | Auftrag samt Dateien entfernt, Release gesperrt, Wunsch `not_found` und sofort neu gesucht. Verlauf `download.failed`, Nachricht „Usenet-Download fehlgeschlagen, es wird weiter gesucht“ |
| Alle aktiven News-Server mit Fehler | Wie „VPN getrennt“ bei qBittorrent: laufende Downloads zählen nicht als hängend, Wunsch zeigt „Wartet: SABnzbd hat keinen News-Server“ |
| SABnzbd antwortet nicht | Wie bei qBittorrent: Stand bleibt, nach 5 Minuten zeigen ladende Wünsche „Wartet: SABnzbd ist seit … nicht erreichbar“, und die Admins bekommen „Dienst ausgefallen“ |

## Aufräumen nach dem Import

Mit `remove_after_import` (Standard) entfernt AudioARR den Auftrag aus SABnzbds Verlauf und
löscht seinen Ordner, sobald das Buch in der Bibliothek ist und kein Import mehr daraus liest.
SABnzbd löscht beim Entfernen eines fertigen Auftrags den Ordner nicht selbst.

Gelöscht wird nur ein Ordner, der

- direkt im Ordner der Kategorie liegt (`save_path`, sonst ein Ordner mit dem Namen der
  Kategorie), nie der Kategorie-Ordner selbst,
- mindestens drei Ebenen tief liegt und
- weder in der Bibliothek liegt noch sie enthält.

Sonst bleibt er liegen, der Verlauf `download.removed` nennt ihn (`kept_folder`). Ein Hardlink
in die Bibliothek bleibt beim Löschen heil.

## API

| Aufruf | Zweck |
| --- | --- |
| `POST /api/v1/settings/sabnzbd/test` | Verbindungstest (Version, API-Key) |
| `GET /api/v1/downloads/clients` | Stand jedes Download-Clients aus dem letzten Abruf (`client`, `name`, `reachable`, `connection`, ...). SABnzbd erscheint, sobald AudioARR dort einen Download verfolgt |
| `GET /api/v1/downloads/client` | Wie bisher: nur qBittorrent |

## Grenzen

- Getestet gegen eine nachgebaute SABnzbd-API (4.5/5.1). Ein Probelauf mit echtem SABnzbd und
  echten Usenet-Indexern steht noch aus.
- Usenet-Indexer haben eigene API-Grenzen. AudioARR zählt Suchen für alle Indexer zusammen
  (`search.max_searches_per_hour`).
