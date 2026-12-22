# qBittorrent-Anbindung

Der Adapter liegt in `backend/src/audioarr/integrations/download_clients/` und spricht die
WebAPI v2 von qBittorrent. Entwickelt gegen qBittorrent 5.2 (WebAPI 2.14), die älteren Antworten
von 4.x und 5.0 werden ebenfalls verstanden.

| Modul | Inhalt |
| --- | --- |
| `base.py` | Schnittstelle `DownloadClient` und die ausgetauschten Daten |
| `qbittorrent.py` | `QBittorrentClient`: Anmeldung, Kategorie, Hinzufügen, Status, Entfernen |
| `torrent_file.py` | Info-Hash aus Torrent-Datei oder Magnet-Link (reine Funktionen) |
| `paths.py` | Pfadübersetzung zwischen qBittorrent und AudioARR (reine Funktionen) |

## Anmeldung

| Art | Voraussetzung | Ablauf |
| --- | --- | --- |
| API-Key | qBittorrent ab 5.2.0 (WebAPI 2.14.1) | Kopfzeile `Authorization: Bearer <Key>` bei jeder Anfrage, keine Sitzung |
| Benutzername und Passwort | jede Version mit WebAPI v2 | Anmeldung über `auth/login`, Sitzung per Cookie |
| ohne Zugangsdaten | qBittorrent lässt die Adresse von AudioARR ohne Anmeldung zu | Anfragen ohne Anmeldung |

Der API-Key wird in qBittorrent unter Einstellungen, WebUI, API Key erzeugt. Er beginnt mit
`qbt_` und ist 32 Zeichen lang. Es gibt genau einen Key pro qBittorrent, Sonarr und AudioARR
teilen ihn sich also. Wird er neu erzeugt, muss er in allen Programmen neu eingetragen werden.

Bei Benutzername und Passwort gilt:

- Läuft die Sitzung ab oder startet qBittorrent neu, meldet sich der Adapter von selbst neu an
  und wiederholt die Anfrage einmal. Mehrere gleichzeitige Anfragen lösen nur eine Anmeldung aus.
- Der Name des Sitzungs-Cookies ist seit 5.2 vom Port abhängig (`QBT_SID_<Port>`). Der Adapter
  verlässt sich nicht auf den Namen.
- Lehnt qBittorrent die Anmeldung ab, versucht der Adapter es fünf Minuten lang nicht erneut.
  qBittorrent sperrt eine Adresse nach wenigen Fehlversuchen für eine Stunde. Ohne die Pause
  würde ein falsches Passwort zusammen mit der regelmäßigen Statusabfrage AudioARR aussperren.

API-Key, Passwort und Sitzungs-Cookie werden bei `register_secret` angemeldet und erscheinen in
keiner Logzeile.

## Eigene Kategorie, eigener Unterordner

AudioARR teilt sich qBittorrent mit Sonarr, Radarr und von Hand hinzugefügten Downloads. Es
arbeitet deshalb ausschließlich in einer eigenen Kategorie mit eigenem Ordner, zum Beispiel
Kategorie `audioarr` mit dem Ordner `/data/downloads/torrents/audioarr`.

- `ensure_category` legt die Kategorie mit ihrem Ordner an. Gibt es sie schon mit einem anderen
  Ordner, wird der Ordner umgestellt. Ein zweiter Aufruf ändert nichts.
- `list`, `get` und `remove` verlangen die Kategorie und fragen qBittorrent nur nach Torrents
  dieser Kategorie. Die Antwort wird zusätzlich im Adapter gefiltert.
- Eine leere Kategorie wird abgelehnt, bevor eine Anfrage hinausgeht. Für qBittorrent bedeutet
  sie „Torrents ohne Kategorie“, und die gehören nie AudioARR.
- `get` und `remove` nehmen nur einen einzelnen Info-Hash an. `all` oder mehrere mit `|`
  getrennte Hashes werden abgelehnt, weil qBittorrent damit alle Torrents löschen würde.
- `remove` löscht nur, was in der Kategorie liegt. Alles andere bleibt unberührt, auch wenn der
  Hash stimmt.

## Hinzufügen

1. Bei einer Adresse lädt AudioARR die Torrent-Datei selbst herunter und reicht sie als Datei an
   qBittorrent weiter. So muss qBittorrent hinter dem VPN Prowlarr nicht erreichen können, und
   weder API-Key noch Sitzung von qBittorrent gehen an den Indexer. Weiterleitungen werden
   verfolgt, auch auf einen Magnet-Link.
2. Der Info-Hash wird vorab berechnet. Er ist die Kennung des Downloads (`client_id`).
3. Liegt der Torrent schon in der Kategorie, passiert nichts und die Kennung wird zurückgegeben.
4. Lehnt qBittorrent ab, ist die Datei ungültig oder der Torrent liegt bereits außerhalb der
   Kategorie. AudioARR übernimmt ihn dann nicht, sondern meldet einen Fehler.

Mitgegeben werden Kategorie, Ordner (dann ohne automatische Torrent-Verwaltung), Schlagwörter,
Start pausiert oder nicht, und die Seeding-Grenzen.

### Seeding

Ohne Angabe wird unbegrenzt geseedet: Ratio, Seeding-Zeit und Inaktivitätszeit werden pro
Torrent auf „unbegrenzt“ gesetzt, damit globale Grenzen in qBittorrent die Hörbücher nicht
stoppen. Über `seed_ratio_limit` und `seed_time_limit_minutes` lässt sich das pro Download
einschränken. Was beim Erreichen der Grenze passiert (stoppen oder entfernen), bestimmt die
Einstellung in qBittorrent.

## Zustände

| qBittorrent | AudioARR | Bedeutung |
| --- | --- | --- |
| `allocating`, `downloading`, `forcedDL`, `metaDL`, `forcedMetaDL` | `downloading` | lädt |
| `stalledDL` | `stalled` | lädt, aber keine Gegenstelle |
| `queuedDL` | `queued` | wartet in der Warteschlange |
| `stoppedDL` (vor 5.0: `pausedDL`) | `paused` | angehalten, unvollständig |
| `checkingDL`, `checkingUP`, `checkingResumeData`, `moving` | `checking` | qBittorrent arbeitet an den Dateien, noch nicht importieren |
| `uploading`, `forcedUP`, `stalledUP`, `queuedUP` | `seeding` | vollständig, Dateien endgültig, wird geseedet |
| `stoppedUP` (vor 5.0: `pausedUP`) | `completed` | vollständig, wird nicht mehr geseedet |
| `error`, `missingFiles`, `unknown`, alles Unbekannte | `error` | mit Hinweistext in `error` |

Importiert werden darf bei `seeding` und `completed`. `missing` vergibt nicht der Adapter: `get`
liefert `None`, wenn der Download in der Kategorie nicht (mehr) existiert.

## Pfadübersetzung

Im Normalfall sehen alle Container den Medienordner unter demselben Pfad (`/data`). Dann ist
keine Zuordnung nötig, und beide Funktionen geben den Pfad unverändert zurück.

Für Sonderfälle gibt es Zuordnungen (`PathMapping(remote=..., local=...)`):

- `to_local_path(pfad, zuordnungen)`: Pfad aus qBittorrent zu dem Pfad, den AudioARR benutzt.
- `to_remote_path(pfad, zuordnungen)`: Pfad von AudioARR zu dem, was qBittorrent gesagt bekommt.

Regeln: Es zählt nur ein Treffer auf ganze Ordnernamen (`/downloads` passt nicht auf
`/downloads-alt`), bei mehreren Treffern gewinnt die genaueste Zuordnung, doppelte und
abschließende Schrägstriche spielen keine Rolle. Nur POSIX-Pfade, ein qBittorrent unter Windows
wird nicht unterstützt.

Der Adapter selbst übersetzt nichts. `DownloadStatus.save_path` und `content_path` sind die
Pfade, wie qBittorrent sie sieht. Die Übersetzung wendet die Fachlogik beim Import an.

## Tests

`backend/tests/integrations/download_clients/` enthält ein nachgebildetes qBittorrent
(`fake_qbittorrent.py`), das sich wie 5.2 verhält und auf die Antworten älterer Versionen
umgeschaltet werden kann. Die Beispieldaten unter `fixtures/qbittorrent/` sind nach dem
dokumentierten Format von 5.2 aufgebaut und enthalten nur erfundene Hashes, gemeinfreie Titel
und keine Tracker-Adressen. Ein Abgleich mit echten Antworten der laufenden Instanz steht noch
aus und gehört zum Probebetrieb.
