# Betrieb

Wie AudioARR auf YAMS läuft: Image und Versionen (AP-012, AP-016), Image laden
(AP-017), Compose-Eintrag (AP-013), Sicherung und Rückweg (AP-122), Umzug per Knopf (UP-23,
AP-230 bis AP-234). Code der Sicherung: `backend/src/audioarr/backup.py`, `db/migrate.py`, Job
in `jobs/maintenance.py`, API in `api/v1/system.py`, Befehle in `__main__.py`. Umzugspakete und
Hochladen: `backup_package.py`, `api/backup_upload.py`; Neustart: `restart.py`.

Dazu die erste Inbetriebnahme (AP-123), die Systemseite (AP-086) und die Überwachung mit
Zustandsprüfungen und Kennzahlen für Prometheus (AP-121). Code: `core/system/` (Prüfungen,
Kennzahlen), `logbuffer.py` (Protokoll der Systemseite), `api/metrics.py`, Oberfläche in
`frontend/src/routes/system/` und `frontend/src/lib/system/`.

Schritt für Schritt vom Compose-Eintrag bis zum ersten Wunsch, mit Keycloak, Verbindungen und
Hermes: [anleitung.md](anleitung.md).

## Image und Versionen

Die CI lädt jedes Image von `main` und jedes Versions-Tag nach `ghcr.io/opa3/audioarr`
([ci.md](ci.md#image-tags)): `main` und `sha-<commit>` für den Stand von `main`, `1.2.3` und
`1.2` für ein Release, `latest` für das höchste veröffentlichte Release. Auf YAMS steht eine
feste Version oder [`latest`](#latest-statt-fester-version), nie `main`.

Ein Release:

1. In einem Pull Request `version` in `backend/pyproject.toml` und `frontend/package.json`
   erhöhen (SemVer), in `backend/` `uv lock` laufen lassen (die Lockdatei enthält die Version)
   und die Einträge unter „Unveröffentlicht“ in [CHANGELOG.md](../CHANGELOG.md) unter die neue
   Version schieben. Die Version in [`docker/compose.example.yaml`](../docker/compose.example.yaml)
   (`AUDIOARR_VERSION:-…`), im Compose-Eintrag unten und in der
   [Anleitung](anleitung.md#2-compose-eintrag-und-start) mit erhöhen.
2. Nach dem Merge auf `main` das Release auf GitHub mit dem Tag `v1.2.3` und dem Ziel `main`
   veröffentlichen. `latest` folgt nur veröffentlichten Releases, ein Tag allein genügt nicht.
3. Die CI prüft, dass Tag und Version zusammenpassen, lädt `1.2.3` und `1.2` hoch und setzt
   `latest` auf das höchste Release.

### `latest` statt fester Version

Statt der Nummer lässt sich `ghcr.io/opa3/audioarr:latest` eintragen. `latest` ist immer das
höchste veröffentlichte Release, nie der Stand von `main` und nie eine Vorabversion. Docker holt
dafür aber nicht von selbst etwas Neues: Ein Update ist dann
`docker compose pull audioarr && docker compose up -d audioarr`. Soll jedes `up` das neueste
Release holen, kommt `pull_policy: always` in den Eintrag.

- Ein Update ändert keine Nummer mehr: vorher [CHANGELOG.md](../CHANGELOG.md) lesen.
- Zurück geht es nur, wenn statt `latest` wieder die vorige Nummer im Eintrag steht
  ([Zurück auf eine ältere Version](#zurück-auf-eine-ältere-version)).

## Image laden

Das Paket `ghcr.io/opa3/audioarr` ist öffentlich: `docker compose pull` braucht keine
Anmeldung. Prüfen: `docker pull ghcr.io/opa3/audioarr:<version>`.

Nur wer aus einem Fork ein privates Paket zieht, meldet sich vorher einmal auf dem Host an
(`docker login ghcr.io -u <GitHub-Name>`, als Passwort ein Personal Access Token (classic)
nur mit dem Recht `read:packages`).

## Compose-Eintrag für YAMS

Ohne YAMS, alles in einer Datei: [installation.md](installation.md) mit
[`docker/compose.example.yaml`](../docker/compose.example.yaml).

Für `docker-compose.custom.yaml`. Zugangsdaten für Prowlarr, qBittorrent, Audiobookshelf und
Keycloak gehören nicht hierher: Sie werden in der Oberfläche eingetragen und verschlüsselt in
`/config` gespeichert.

```yaml
  audioarr:
    image: ghcr.io/opa3/audioarr:0.21.0  # feste Version, nie main
    container_name: audioarr
    environment:
      - PUID=${PUID}
      - PGID=${PGID}
      - TZ=Europe/Berlin
    volumes:
      - ${INSTALL_DIRECTORY}/config/audioarr:/config
      - ${MEDIA_DIRECTORY}:/data
    ports:
      - "8585:8585"
    restart: unless-stopped
```

- `/data` ist derselbe Pfad wie in qBittorrent, dadurch braucht es keine Pfadzuordnung, und
  Hardlinks funktionieren, weil Downloads und Bibliothek auf demselben Dateisystem liegen.
- Der Container startet als root, gibt `/config` an `PUID:PGID` und läuft dann als dieser
  Benutzer. Medienordner werden nie umgestellt.
- Der Healthcheck steckt im Image (`/healthz`). Optional: `AUDIOARR_LOG_LEVEL=DEBUG`,
  `AUDIOARR_LOG_FORMAT=json`.
- Erste Inbetriebnahme mit einer Test-Bibliothek in einem eigenen Ordner; die echte Bibliothek
  erst, wenn der Import abgenommen ist.

Starten und jede Änderung am Eintrag übernehmen: `yams start audioarr`. Ohne YAMS:
`docker compose up -d audioarr`.

`docker compose` direkt (für `run`, `exec` und `stop` weiter unten) braucht auf YAMS beide
Dateien. Im Installationsordner von YAMS:
`docker compose -f docker-compose.yaml -f docker-compose.custom.yaml <befehl>`.

## Erste Inbetriebnahme

1. Compose-Eintrag (oben) ergänzen, `yams start audioarr` (ohne YAMS
   `docker compose up -d audioarr`).
2. Den Einrichtungscode aus dem Log holen: `docker logs audioarr 2>&1 | grep "setup code"`,
   AudioARR unter `http://<host>:8585` öffnen und damit das Admin-Konto anlegen
   ([anmeldung.md](anmeldung.md#erster-start)).
3. Einstellungen → Verbindungen: Prowlarr, qBittorrent und Audiobookshelf eintragen, jeweils
   „Verbindung testen“. Die Zugangsdaten landen verschlüsselt in `/config`, nie in Compose oder
   `.env` ([einstellungen.md](einstellungen.md)).
4. Einstellungen → Bibliothek: Bibliotheksordner (`/data/books`) und Namensschema prüfen. Für
   den ersten Lauf einen eigenen Testordner nehmen.
5. Einstellungen → Anmeldung: Keycloak eintragen ([anmeldung.md](anmeldung.md#keycloak-einrichten)),
   bei Bedarf einen API-Key erzeugen (für die Kennzahlen unten).
6. Einstellungen → Benachrichtigungen: mindestens einen Kanal einschalten und testen, etwa Push
   aufs Handy ([benachrichtigungen.md](benachrichtigungen.md)). Darüber meldet AudioARR auch, wenn
   ein Dienst ausfällt.
7. System öffnen: Alle Prüfungen sollten „In Ordnung“ oder „Nicht eingerichtet“ zeigen. „Jetzt
   sichern“ legt die erste vollständige Sicherung an.
8. Hinter einem Reverse Proxy `FORWARDED_ALLOW_IPS` setzen
   ([anmeldung.md](anmeldung.md#hinter-einem-reverse-proxy)); die Live-Aktualisierung braucht
   ungepufferte Antworten ([oberflaeche.md](oberflaeche.md#live-aktualisierung)).

Ein Update: Version im Compose-Eintrag erhöhen, `yams start audioarr`: Docker lädt die neue
Version, weil es sie noch nicht hat, und ersetzt den Container. Ohne YAMS:
`docker compose pull audioarr && docker compose up -d audioarr`. Die Migrationen laufen beim
Start, vorher legt AudioARR eine Kopie der Datenbank an (siehe unten). Vorher
[CHANGELOG.md](../CHANGELOG.md) lesen. Ob es eine neue Version gibt, zeigt AudioARR selbst,
wenn man den [Update-Hinweis](updates.md) einschaltet. In einer Installation von `arr` macht das
ein [Knopf auf der Systemseite](updates.md#per-knopf-installieren-mit-arr), mit Sicherung und Rückweg.

## Was zum Stand gehört

Alles liegt in `/config`:

| Datei | Inhalt |
| --- | --- |
| `audioarr.db` (mit `-wal` und `-shm`) | Datenbank: Einstellungen, Wünsche, Downloads, Importe, Verlauf, Bestand |
| `secret.key` | Schlüssel für die Tokens in der Datenbank ([einstellungen.md](einstellungen.md)) |
| `backups/` | Sicherungen |
| `audioarr.lock` | Zeigt, dass AudioARR läuft (siehe unten). Muss nicht gesichert werden |

Die Mediendateien (Bibliothek, Downloads) gehören nicht dazu: Sie liegen in `/data` und werden
mit den Mitteln des Hosts gesichert.

## Sicherungen

| Art | Datei | Inhalt | Wann | Aufbewahrt |
| --- | --- | --- | --- | --- |
| Täglich | `audioarr-backup-<zeit>-daily.tar` | Datenbank, `secret.key`, `manifest.json` | Job `system.backup`, einmal am Tag | die letzten 7 |
| Von Hand | `audioarr-backup-<zeit>-manual.tar` | wie oben | `POST /api/v1/system/backups` oder `audioarr backup` | bis man sie löscht |
| Vor einer Wiederherstellung | `audioarr-backup-<zeit>-before-restore.tar` | wie oben | jede Wiederherstellung | bis man sie löscht |
| Für ein Umzugspaket | `audioarr-backup-<zeit>-export.tar` | wie oben | „Umzugspaket“ oder `audioarr export` | bis man sie löscht |
| Hochgeladen | `audioarr-backup-<zeit>-uploaded.tar` | wie oben, aus einem anderen AudioARR | „Hochladen“, Übernahme beim ersten Start, `audioarr restore` mit Umzugspaket | bis man sie löscht |
| Vor einer Migration | `audioarr-<zeit>-before-<revision>.db` | nur die Datenbank, **ohne** Schlüssel | beim Start, wenn eine neue Version die Datenbank ändert | die letzten 10 |

- Die Datenbank wird über die Online-Sicherung von SQLite kopiert. Das geht im laufenden
  Betrieb und ist auch mitten im Schreiben in sich stimmig.
- Archive enthalten den Schlüssel und damit die Tokens. Sie sind nur für ihren Besitzer lesbar
  (`600`) und gehören nicht in fremde Hände. Zur Fehlersuche gibt man die `.db`-Kopie vor einer
  Migration weiter, die keine lesbaren Tokens enthält.
- `manifest.json` nennt Format, AudioARR-Version, Datenbank-Revision und Zeitpunkt.
- Für eine Kopie außerhalb des Hosts reicht es, `/config/backups/` mitzusichern.

## Wiederherstellen

Eine Wiederherstellung ersetzt die Datenbank und, wenn die Sicherung ihn enthält, den
Schlüssel. Vorher sichert AudioARR den aktuellen Stand (`before-restore`), damit sich auch das
rückgängig machen lässt. Ein liegengebliebenes Write-Ahead-Log der alten Datenbank wird gelöscht,
damit es nie auf die eingespielte angewendet wird. Beim nächsten Start bringen die Migrationen
die Datenbank auf den Stand der laufenden Version.

Geprüft wird vorher: Archiv vollständig und ohne fremde Dateien, Format bekannt, Datenbank
unbeschädigt (`PRAGMA integrity_check`), Revision dieser Version bekannt. Eine Sicherung einer
neueren Version wird abgelehnt.

**Über die Oberfläche oder API** (AudioARR läuft):

1. System → Sicherungen → „Einspielen“ → „Einspielen und neu starten“
   (`POST /api/v1/system/backups/{name}/restore?restart=true`, 202). Eine Sicherung, die diese
   Version nicht verwenden kann, gibt 409. „Beim nächsten Start einspielen“ (ohne `restart`)
   plant nur; dann „Jetzt neu starten“ oder den Container neu starten.
2. AudioARR startet neu und spielt die Sicherung vor den Migrationen ein. Die Seite wartet und
   lädt neu, sobald AudioARR wieder antwortet.
3. Die Systemseite zeigt „Sicherung eingespielt“ mit dem Namen der Sicherung des vorigen Stands
   und prüft den Zustand sofort neu; der Verlauf zeigt `system.restored`. Klappt es nicht (Datei
   beschädigt oder weg), startet AudioARR mit dem bisherigen Stand, die Systemseite zeigt
   „Wiederherstellung fehlgeschlagen“ mit dem Grund und der Verlauf `system.restore_failed`.

`GET /api/v1/system/status` zeigt eine geplante Wiederherstellung (`pending_restore`),
`DELETE /api/v1/system/restore` nimmt sie zurück.

**Auf der Kommandozeile** (AudioARR gestoppt):

```sh
docker compose stop audioarr
docker compose run --rm audioarr audioarr backups
docker compose run --rm audioarr audioarr restore audioarr-backup-20261118-030000-daily.tar
docker compose start audioarr
```

`audioarr restore` nimmt einen Namen aus `/config/backups` oder einen Pfad zu einer Datei im
Container, auch ein Umzugspaket (siehe unten). Läuft AudioARR noch, bricht der Befehl ab: AudioARR hält beim Laufen eine Sperre auf
`/config/audioarr.lock`, und ein zweiter AudioARR auf demselben `/config` startet aus demselben
Grund nicht.

`docker compose exec audioarr audioarr backup` legt im laufenden Betrieb eine Sicherung an. Als
root aufgerufen, übergibt der Befehl die neuen Dateien an den Besitzer von `/config`.

## Neustart per Knopf

„Jetzt neu starten“ auf der Systemseite (`POST /api/v1/system/restart`, nur Admins) beendet
AudioARR wie ein `docker stop` (Aufgaben, offene Live-Verbindungen, höchstens 5 Sekunden) und
startet es im selben Prozess neu: Der Container läuft weiter, `restart:` im Compose-Eintrag
spielt keine Rolle. Eine geplante Wiederherstellung läuft bei diesem Start. Der Verlauf zeigt
`system.restart` mit dem Namen der Person.

Das geht nur, wenn AudioARR mit `audioarr` beziehungsweise `audioarr serve` läuft, wie im Image.
Sonst (Entwicklung mit `uvicorn --factory`) zeigt die Systemseite einen Hinweis statt des
Knopfs, und die API antwortet 409.

## Umzug auf einen anderen Host

Ein Umzug nimmt alles mit, was in der Datenbank steht: Einstellungen, Tokens (mit dem
Schlüssel), Zugänge, Wünsche, Downloads, Importe, Verlauf, Nutzer und Rechte. **Nicht** dabei
sind die Mediendateien in `/data` (Bibliothek, Downloads) und der Compose-Eintrag; die zieht
man mit den Mitteln des Hosts um.

### Umzugspaket

Eine vollständige Sicherung enthält den Schlüssel und damit alle Tokens. Damit sie den Host
verlassen kann, verschlüsselt AudioARR sie als **Umzugspaket** (`audioarr-umzug-<zeit>.audioarr`)
mit einem Passwort, das nirgends gespeichert wird (mindestens 10 Zeichen):

- Schlüssel aus dem Passwort per scrypt (N = 2^17, r = 8, p = 1, etwa eine halbe Sekunde).
- Der Inhalt in Abschnitten von 1 MiB, jeder mit AES-256-GCM verschlüsselt. Reihenfolge und
  Ende sind mit verschlüsselt: Ein abgeschnittenes, umsortiertes oder verändertes Paket wird
  beim Öffnen erkannt („beschädigt oder unvollständig“), ein falsches Passwort davon getrennt
  („Das Passwort stimmt nicht“).
- Das Paket wird beim Herunterladen erzeugt und nicht auf dem Server abgelegt. Die Sicherung
  darin bleibt als `export` in `/config/backups`.

### Mit der Oberfläche

1. **Alter Host:** System → Sicherungen → „Umzugspaket“, Passwort zweimal eingeben,
   „Herunterladen“. Danach AudioARR auf dem alten Host stoppen, damit nicht beide gleichzeitig
   suchen und laden.
2. **Neuer Host:** AudioARR mit leerem `/config` starten (Compose-Eintrag wie bisher, gleiche
   Pfade unter `/data` sind am einfachsten). Die Anmeldeseite zeigt die Einrichtung.
3. „Von einem anderen AudioARR übernehmen“: Einrichtungscode aus dem Log
   (`docker logs audioarr 2>&1 | grep "setup code"`), das Umzugspaket und sein Passwort.
   AudioARR prüft das Paket, spielt es ein und startet neu.
4. Anmelden wie auf dem alten Host (lokaler Admin-Zugang oder Keycloak). Die Systemseite zeigt
   „Sicherung eingespielt“ und prüft sofort, ob Prowlarr, qBittorrent, Audiobookshelf und die
   Ordner von hier aus erreichbar sind. Was rot ist, unter Einstellungen → Verbindungen
   beziehungsweise Bibliothek anpassen. Läuft Keycloak über eine neue Adresse, dort die
   Redirect-URI anpassen ([anmeldung.md](anmeldung.md#keycloak-einrichten)).

Auf einem AudioARR, das schon eingerichtet ist, geht dasselbe über System → Sicherungen →
„Hochladen“ (mit „Gleich einspielen und neu starten“). Hochladen lassen sich Umzugspakete und
vollständige Sicherungen (`.tar`) aus `/config/backups` eines anderen AudioARR, bis 2 GB. Eine
Sicherung einer neueren AudioARR-Version wird abgelehnt: erst das Image auf dem neuen Host
aktualisieren. Eine ältere wird beim Start migriert.

### Auf der Kommandozeile

```sh
# alter Host, im laufenden Betrieb
docker compose exec -it audioarr audioarr export /config/umzug.audioarr
# Datei nach /config auf dem neuen Host kopieren, dort mit gestopptem AudioARR:
docker compose run --rm -it audioarr audioarr restore /config/umzug.audioarr
docker compose up -d audioarr
```

Beide fragen nach dem Passwort (`-it`); in Skripten nimmt `AUDIOARR_PACKAGE_PASSWORD` es
stattdessen. `audioarr export --backup NAME` packt eine vorhandene Sicherung statt einer neuen.
`audioarr restore` mit einem Umzugspaket legt es erst als `uploaded` in `/config/backups` ab und
spielt es dann ein.

## Zurück auf eine ältere Version

Eine neue Version migriert die Datenbank beim Start und legt vorher die `.db`-Kopie an. Eine
ältere Version kann eine migrierte Datenbank nicht öffnen und startet nicht: Das Log nennt die
unbekannte Revision. So geht es zurück:

1. Container stoppen.
2. Im Compose-Eintrag die vorige Image-Version eintragen.
3. Die Sicherung von vor dem Update einspielen, mit der **vorigen** Version:
   `docker compose run --rm audioarr audioarr restore audioarr-<zeit>-before-<revision>.db`
   (oder ein Archiv von vor dem Update).
4. Container starten.

Was zwischen Update und Rückweg passiert ist (neue Wünsche, Downloads), fehlt danach in der
Datenbank. Dateien in der Bibliothek bleiben, wo sie sind; der nächste Abgleich mit dem Bestand
findet sie wieder.

## Systemseite

Unter „System“ (nur Admins), von oben nach unten:

- **Status:** Version, Datenbankstand, Laufzeit, ffmpeg und ffprobe, in einer Zeile. Darunter
  „Jetzt neu starten“ mit zweitem Klick (siehe [Neustart per Knopf](#neustart-per-knopf));
  kann AudioARR sich nicht selbst neu starten, steht dort ein Hinweis statt des Knopfs.
- **Einrichtung prüfen:** ein Knopf, der die ganze Einrichtung auf einmal ansieht und sagt,
  was nicht zusammenpasst (siehe [Einrichtung prüfen](#einrichtung-prüfen)).
- **Dienste:** Audiobookshelf, Prowlarr, qBittorrent, SABnzbd, MyAnonamouse, Websuche (SearXNG)
  und Filmarr, eine Zeile je Dienst: Zustand, die Version, die der Dienst nennt, und „Geprüft
  vor …“. Ein Dienst, der nicht in Ordnung ist, nennt darunter den Grund und einen Link auf
  die Seite, auf der sich die Ursache beheben lässt. Nicht eingerichtete Dienste stehen
  zuletzt, leise, mit „Einrichten“. „Verbindungen verwalten“ führt zu den Einstellungen,
  „Jetzt prüfen“ prüft sofort.
- **Meldungen der Dienste:** was Prowlarr, SABnzbd und qBittorrent selbst über sich melden, in
  ihren Worten (siehe [Meldungen der Dienste](#meldungen-der-dienste)).
- **Zustand:** wie es AudioARR selbst geht (Datenbank, ffmpeg und ffprobe, Platz, Aufgaben,
  Importe, Downloads, Benachrichtigungen, Sicherungen), mit Ergebnis und einem Link auf die
  Seite, auf der sich die Ursache beheben lässt. Ergebnisse gelten 30 Sekunden, „Jetzt
  prüfen“ prüft sofort.
- **Aufgaben:** die wiederkehrenden Aufgaben mit Abstand, letztem und nächstem Lauf. „An“
  schaltet eine Aufgabe ab (sie läuft dann nur noch über „Jetzt ausführen“). Darunter die
  letzten Aufgaben, ohne Filter alle außer erledigten, mit „Wiederholen“ bei fehlgeschlagenen
  und abgebrochenen und „Abbrechen“ bei wartenden und laufenden.
- **Hinweis nach einer Wiederherstellung** (ganz oben): „Sicherung eingespielt“ mit dem Namen
  der Sicherung des vorigen Stands und Links zu Verbindungen und Bibliothek, oder
  „Wiederherstellung fehlgeschlagen“ mit dem Grund. Bleibt bis zum nächsten Start oder bis
  „Schließen“ (pro Browser).
- **Sicherungen:** Liste mit Herunterladen, Einspielen (sofort mit Neustart oder beim nächsten
  Start) und Löschen (beides mit zweitem Klick), „Jetzt sichern“, „Umzugspaket“, „Hochladen“,
  Hinweis auf eine geplante Wiederherstellung mit „Jetzt neu starten“ und „Nicht einspielen“.
- **Protokoll:** die letzten 2000 Zeilen seit dem Start im Speicher, ab einer wählbaren Stufe,
  neueste oben, „Mitlaufen“ holt alle 5 Sekunden neue Zeilen. Geheimnisse sind wie im
  Container-Log maskiert, Anfragen (`uvicorn.access`) fehlen. Das ganze Log bleibt
  `docker logs audioarr`.

Die Seite lädt Zustand und Aufgaben neu, wenn im Verlauf `system.*`, `job.failed`, `import.*`
`download.*` oder `service.*` auftaucht, die Aufgaben außerdem alle 30 Sekunden.

## Meldungen der Dienste

Dienste mit eigener Prüfung sagen hier selbst, was nicht stimmt. Pro Dienst eine Gruppe mit
einem Link „In … ansehen“ (die Adresse aus den Einstellungen) und den Zeilen, schlimmste zuerst:

| Dienst | Quelle | Beispiele |
| --- | --- | --- |
| Prowlarr | die Gesundheitsprüfung (`GET /api/v1/health`), mit Link „Mehr dazu“ auf die Erklärung im Wiki | Indexer seit über 6 Stunden nicht erreichbar, Proxy-Test fehlgeschlagen |
| SABnzbd | die Warnungen der Oberfläche (`mode=warnings`, die letzten fünf aus den letzten sieben Tagen, neueste zuerst) und Newsserver mit Fehler (`mode=fullstatus`) | Festplatte voll, Newsserver lehnt die Anmeldung ab |
| qBittorrent | der Netzwerkstatus aus `transfer/info` | keine Verbindung (VPN vor qBittorrent?), hinter einer Firewall |

Audiobookshelf, MyAnonamouse, die Websuche und Filmarr haben keine solche Prüfung; sie stehen
nur in der Liste der Dienste. Die Texte gibt AudioARR so wieder, wie der Dienst sie nennt
(auf eine Zeile gekürzt, ohne Zugangsdaten), also oft englisch. Kann ein Dienst nicht gefragt werden, steht
statt der Zeilen „Nicht erreicht: …“; die anderen Dienste werden trotzdem gelesen.

AudioARR fragt beim Öffnen der Seite, wenn die letzte Antwort älter als zehn Minuten ist, und
sonst nie von selbst; „Jetzt prüfen“ fragt sofort. Die Antwort liegt im Speicher und wird von
allen geteilt, nach einem Neustart ist sie leer, bis jemand die Seite öffnet.

## Einrichtung prüfen

Die Karte „Einrichtung prüfen“ auf der Systemseite (nur Admins) schaut mit einem Klick auf alles
zusammen. Die Zustandsprüfungen unten sagen, ob ein Dienst antwortet; hier steht, ob die Teile
zueinander passen, woran eine erste Einrichtung meistens scheitert. Die Prüfung **ändert
nichts**, legt keine Kategorie an, schreibt keine Datei und schaut nie in einen Download, den
AudioARR nicht selbst gestartet hat. Sie dauert bis zu einer halben Minute (jede Frage an einen
Dienst höchstens 20 Sekunden), das letzte Ergebnis bleibt bis zum nächsten Start im Speicher.

Jede Zeile hat Zustand (In Ordnung, Warnung, Fehler; „Nicht eingerichtet“ und „Nicht
geprüft“ stehen leise), einen Satz, wenn nötig einen Hinweis, was zu tun ist, und einen Link auf
die Einstellung. Schlimmes steht je Teil zuerst.

**Verbindungen** (`connection.*`): jeder Dienst wird noch einmal gefragt, sofort und ohne den
Zwischenspeicher der Zustandsprüfungen.

| Zeile | Fehler | Warnung |
| --- | --- | --- |
| `prowlarr`, `audiobookshelf` | nicht eingerichtet oder nicht erreichbar | |
| `qbittorrent`, `sabnzbd` | nicht erreichbar; beide nicht eingerichtet (`download_client`): AudioARR kann nichts laden | |
| `searxng`, `filmarr` (beide freiwillig) | | nicht erreichbar |
| `prowlarr_indexers` | kein eingeschalteter Indexer, der Hörbücher kennt | die eingestellte Indexer-Nummer gibt es nicht |
| `library` (die Bibliothek in Audiobookshelf) | keine gewählt, gibt es nicht (mehr), ist keine Bücher-Bibliothek | |

**Kategorien** (`category.*`, je für qBittorrent und SABnzbd, wenn eingerichtet und erreichbar):

- `category.<client>`: AudioARRs Kategorie darf nicht die einer anderen App sein. Als solche
  gelten die Namen, die Radarr, Sonarr, Lidarr, Readarr, Whisparr und Prowlarr ab Werk benutzen
  (`radarr`, `sonarr`, `tv-sonarr`, `movies`, `tv`, `music`, …; Groß und klein ist egal). Mit
  so einer Kategorie hielte AudioARR die Downloads der anderen App für seine und die andere
  App die von AudioARR für ihre. Sonst steht da, wohin die Kategorie lädt, oder dass AudioARR
  sie beim ersten Download anlegt.
- `category.<client>.moved`: die letzten 300 Downloads, die AudioARR selbst gestartet hat (aus
  seiner Datenbank, nicht abgeschlossen entfernt), werden **einzeln nach Info-Hash oder Job-Nummer**
  im Client gesucht, in welcher Kategorie sie liegen. Liegt einer woanders, etwa in `radarr`,
  ist das ein Fehler mit der Zahl je Kategorie und einigen Namen: AudioARR sieht den Download
  in seiner Kategorie nicht mehr und führt ihn als „fehlt“. Das ist auch die Ursache, wenn
  Filmarr Hörbücher als „Movie title mismatch“ aus Radarrs Warteschlange zeigt (siehe
  [filmarr.md](filmarr.md)). Behoben wird es im Client: den Download in die Kategorie von
  AudioARR verschieben.
  Downloads, die der Client gar nicht mehr kennt, zählen hier nicht (das zeigt die Zustandsprüfung
  `downloads`).

**Ordner und Pfade** (`path.*`):

| Zeile | Was geprüft wird | Fehler | Warnung |
| --- | --- | --- | --- |
| `library` | der Bibliotheksordner | fehlt, ist kein Ordner, AudioARR darf nicht lesen und schreiben | unter 10 GB frei |
| `download.<client>` | der eingetragene Speicherort des Clients, so wie AudioARR ihn sieht (nach den Pfadzuordnungen) | gibt es für AudioARR nicht | |
| `separate` | Bibliothek und Download-Ordner sind getrennt | ein Download-Ordner liegt in der Bibliothek oder umgekehrt, oder ein abgeschlossener Download liegt in der Bibliothek | |
| `files` | bis zu 20 abgeschlossene Downloads: liegen die Dateien da, wo der Client sie nennt (nach den Pfadzuordnungen)? | Dateien nicht gefunden: der Client sieht die Ordner unter einem anderen Pfad | |
| `hardlink` | Bibliothek und Downloads liegen auf demselben Laufwerk und in derselben Einbindung (zwei getrennte Volumes im Container gehen nicht), nur im Modus „Hardlink“ | | verschiedene Laufwerke oder Einbindungen: AudioARR kopiert, der Platz wird doppelt gebraucht |

Usenet-Downloads zählen bei `files` nur, wenn SABnzbd sie nach dem Import nicht löscht
(„Nach dem Import entfernen“ aus), sonst gibt es die Dateien nach dem Import nicht mehr. Ohne
eingetragenen Speicherort und ohne abgeschlossenen Download stehen `separate` und `hardlink`
auf „Nicht geprüft“: AudioARR kennt dann keinen Download-Ordner.

Eine Zeile, die selbst scheitert, wird zur Warnung „Prüfung fehlgeschlagen, siehe Protokoll“
und hält die anderen nicht auf.

## Zustandsprüfungen

| Prüfung | Warnung | Fehler |
| --- | --- | --- |
| `database` | | `SELECT 1` schlägt fehl |
| `tools` | ffmpeg fehlt | ffprobe fehlt (Importe können keine Dateien prüfen) |
| `disk_config` | unter 2 GB frei in `/config` | unter 256 MB frei |
| `disk_library` | unter 10 GB frei im Bibliotheksordner | unter 1 GB frei oder Ordner fehlt |
| `prowlarr`, `qbittorrent`, `audiobookshelf` | | Verbindungstest schlägt fehl oder dauert über 15 Sekunden; nicht eingerichtet: übersprungen |
| `searxng` | Websuche an, aber SearXNG nicht erreichbar, JSON aus oder keine Adresse; Websuche aus: übersprungen. Fragt nie eine Suchmaschine ([websuche.md](websuche.md#prüfung-auf-der-systemseite)) | |
| `jobs` | Aufgaben seit über 15 Minuten nicht gestartet, oder fehlgeschlagene in 24 Stunden | |
| `imports` | Importe warten auf eine Entscheidung | |
| `downloads` | Downloads hängen (`stalled`), fehlen (`missing`) oder melden einen Fehler | |
| `myanonamouse` | Downloads droht ein Hit & Run, die Sitzung gilt nicht, automatische Downloads warten (Grenze unbefriedigter Torrents) oder Ratio zu niedrig; ohne Sitzung übersprungen ([mam.md](mam.md)) | |
| `notifications` | Nachrichten in 24 Stunden nicht zugestellt; kein Kanal an: übersprungen | |
| `backups` | keine vollständige Sicherung, die neueste älter als 2 Tage, oder eine Wiederherstellung ist geplant | |

Die Texte sind deutscher Klartext und erscheinen so auch in der englischen Oberfläche.

## Überwachung

- **`/healthz`** bleibt offen und schlank: nur ob AudioARR und die Datenbank antworten. Dafür
  sind der Healthcheck des Images und Erreichbarkeitsprüfungen (Beszel, Uptime-Monitor) da.
- **`/metrics`** liefert Kennzahlen im Prometheus-Textformat, nur mit dem API-Key: als
  `Authorization: Bearer <key>` (das können alle Prometheus-kompatiblen Sammler) oder
  `X-Api-Key`. Ohne gültigen Key 401. Den Key gibt es unter Einstellungen → Anmeldung; er gehört
  in eine Datei oder Variable des Sammlers, nie in die Dokumentation.

| Kennzahl | Bedeutung |
| --- | --- |
| `audioarr_info{version}` | immer 1, trägt die Version |
| `audioarr_uptime_seconds` | Sekunden seit dem Start |
| `audioarr_wishes{status}` | Wünsche je Status, Bände von Serienwünschen mitgezählt |
| `audioarr_imports{status}`, `audioarr_downloads{stage}`, `audioarr_jobs{status}` | Importe, Downloads, Aufgaben je Zustand (jeder Zustand, auch mit 0) |
| `audioarr_library_items` | Hörbücher im Bibliotheksordner |
| `audioarr_history_events_total` | Einträge im Verlauf |
| `audioarr_notifications_total{channel,status}` | Benachrichtigungen je Kanal, `sent`, `failed` oder `gone` (Gerät für Push abgemeldet) |
| `audioarr_live_connections` | offene Live-Verbindungen von Browser-Tabs |
| `audioarr_check_status{check}` | Zustandsprüfung: 0 in Ordnung, 1 Warnung, 2 Fehler (übersprungene fehlen) |
| `audioarr_check_timestamp_seconds` | wann die Prüfungen zuletzt liefen |
| `audioarr_disk_free_bytes{folder}` | freier Platz, `folder` ist `config` oder `library` |
| `audioarr_last_backup_timestamp_seconds` | Zeitpunkt der neuesten vollständigen Sicherung |

Die Zählungen kommen bei jedem Abruf aus der Datenbank. Die Prüfungen nicht: Ist ihr Ergebnis
älter als 5 Minuten, kommt trotzdem das letzte, und eine neue Prüfung läuft im Hintergrund. So
wartet ein Abruf nie auf Prowlarr oder qBittorrent. Nur der erste Abruf nach dem Start wartet
höchstens 5 Sekunden; ist dann noch kein Ergebnis da, fehlen die `audioarr_check_*`-Zeilen
einmal. Ein Abstand von 60 Sekunden reicht.

Grafana Alloy:

```alloy
prometheus.scrape "audioarr" {
  targets         = [{"__address__" = "audioarr:8585"}]
  metrics_path    = "/metrics"
  scrape_interval = "60s"
  authorization {
    type        = "Bearer"
    credentials = sys.env("AUDIOARR_API_KEY")
  }
  forward_to = [prometheus.remote_write.default.receiver]
}
```

Prometheus:

```yaml
scrape_configs:
  - job_name: audioarr
    metrics_path: /metrics
    authorization:
      credentials_file: /etc/prometheus/audioarr.key
    static_configs:
      - targets: ["audioarr:8585"]
```

Sinnvolle Alarme:

```promql
audioarr_check_status == 2                                   # eine Prüfung meldet Fehler
time() - audioarr_last_backup_timestamp_seconds > 2 * 86400  # keine Sicherung seit 2 Tagen
audioarr_imports{status="needs_attention"} > 0               # Import wartet auf Entscheidung
increase(audioarr_notifications_total{status="failed"}[1h]) > 0
```

Was passiert, meldet AudioARR ohnehin selbst über die Benachrichtigungen, auch den Ausfall eines
Dienstes ([benachrichtigungen.md](benachrichtigungen.md#ausfall-der-dienste)); die Kennzahlen sind für Verläufe und für
Alarme, wenn AudioARR selbst nicht mehr meldet.

## API

| Aufruf | Zweck |
| --- | --- |
| `GET /api/v1/system/backups` | Sicherungen, neueste zuerst: Name, Art (`full` oder `database`), Anlass, Größe, Version, Revision, mit Schlüssel |
| `POST /api/v1/system/backups` | Sicherung jetzt (201), Verlauf `system.backup` |
| `GET /api/v1/system/backups/{name}` | Datei herunterladen |
| `POST /api/v1/system/backups/package` | Umzugspaket herunterladen: `{"password": "…", "backup": null}`, ohne `backup` mit einer neuen Sicherung (`export`); 422 bei zu kurzem Passwort, 409 für eine Kopie ohne Schlüssel; Verlauf `system.package` |
| `POST /api/v1/system/backups/upload` | Umzugspaket oder `.tar` als Rumpf (`application/octet-stream`), Kopfzeilen `X-Backup-Password` und `X-Backup-Filename` URL-kodiert; 201 mit der neuen Sicherung (`uploaded`), 422 bei falschem oder fehlendem Passwort und beschädigtem Paket, 409 wenn diese Version sie nicht verwenden kann, 413 über 2 GB; Verlauf `system.backup_uploaded` |
| `DELETE /api/v1/system/backups/{name}` | Sicherung löschen (204) |
| `POST /api/v1/system/backups/{name}/restore` | Beim nächsten Start einspielen (202), mit `?restart=true` sofort neu starten (`restarting`); Verlauf `system.restore_planned`; 409, wenn diese Version sie nicht verwenden kann |
| `POST /api/v1/system/restart` | Neu starten (202), Verlauf `system.restart`; 409, wenn AudioARR nicht über `audioarr serve` läuft |
| `POST /api/v1/auth/setup/restore` | Ohne Anmeldung, nur solange kein Admin-Zugang existiert: Übernahme beim ersten Start, wie `upload` plus Kopfzeile `X-Setup-Code`; plant die Wiederherstellung und startet neu (202). 401 bei falschem Code (zählt zur Sperre nach Fehlversuchen), 409 `setup_done` |
| `DELETE /api/v1/system/restore` | Geplante Wiederherstellung zurücknehmen (204, 404 wenn keine geplant) |
| `GET /api/v1/system/health` | Zustandsprüfungen: Gesamtstatus, Zeitpunkt, je Prüfung `name`, `status` (`ok`, `warning`, `error`, `skipped`), `message`, `link`; bei den Diensten auch `version` und `checked_at` (wann AudioARR den Dienst fragte; nicht eingerichtet: `null`); `?refresh=true` prüft sofort |
| `GET /api/v1/system/setup-check` | Das letzte Ergebnis von „Einrichtung prüfen“ seit dem Start oder `null`; fragt niemanden |
| `POST /api/v1/system/setup-check` | „Einrichtung prüfen“ jetzt ausführen, bis zu einer halben Minute: `status` (`ok`, `warning`, `error`), `checked_at` und `findings` mit `id` (`connection.prowlarr`, `category.qbittorrent.moved`, `path.library`, …), `area` (`connections`, `categories`, `paths`), `subject`, `status` (zusätzlich `skipped`), `message`, `hint`, `link`, `examples`; ändert nichts |
| `GET /api/v1/system/service-reports` | Meldungen der Dienste: `read_at` und je eingerichtetem Dienst (`prowlarr`, `sabnzbd`, `qbittorrent`) `name`, `link`, `error` (warum er nicht gefragt werden konnte) und `messages` mit `level` (`notice`, `warning`, `error`), `message`, `wiki_url`, `at`; zehn Minuten geteilt, `?refresh=true` fragt sofort |
| `GET /api/v1/system/jobs` | Aufgaben, neueste zuerst; Filter `status` (mehrfach), `kind`, `limit` (bis 200), `offset` |
| `POST /api/v1/system/jobs/{id}/retry` | Fehlgeschlagene oder abgebrochene Aufgabe neu einreihen; 409 bei anderen |
| `POST /api/v1/system/jobs/{id}/cancel` | Wartende oder laufende Aufgabe abbrechen (204); 409 wenn beendet |
| `GET /api/v1/system/schedules` | Wiederkehrende Aufgaben mit Abstand, letztem und nächstem Lauf, `active` |
| `PATCH /api/v1/system/schedules/{name}` | `{"enabled": false}` schaltet sie ab, `true` wieder an |
| `POST /api/v1/system/schedules/{name}/run` | Jetzt ausführen (202); läuft schon eine, kommt diese zurück |
| `GET /api/v1/system/logs` | Protokollzeilen seit dem Start, älteste zuerst; `level` (`DEBUG` bis `ERROR`), `after` (nur neuere als diese `id`), `limit` (bis 1000) |
| `GET /metrics` | Kennzahlen für Prometheus, nur mit API-Key, nicht in OpenAPI (siehe [Überwachung](#überwachung)) |
