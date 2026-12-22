# Websuche

Die KI-Hilfen können im Web nachsehen, etwa die deutsche Reihenfolge einer Serie oder fehlende
Angaben zu einem Buch, das Audible nicht kennt (UP-11). Gesucht wird über eine
eigene [SearXNG](https://docs.searxng.org/)-Instanz, gelesen werden nur Seiten aus den
Suchergebnissen. Ohne SearXNG arbeiten die KI-Hilfen wie bisher, nur mit Katalog und Audible.

Code: `backend/src/audioarr/integrations/websearch/` (`searxng.py` sucht, `pages.py` liest
Seiten), `core/ai/research.py` (Grenzen pro Aufgabe), `core/system/checks.py` (Prüfung auf der
Systemseite). SearXNG selbst: Dienst `searxng` in
[`docker/compose.example.yaml`](../docker/compose.example.yaml).

## SearXNG einrichten (AP-112)

SearXNG läuft als eigener Container in derselben Compose-Datei wie AudioARR, mit der
`settings.yml` direkt in der Compose-Datei. Es gibt keine eigene Datei und keinen Ordner
anzulegen. In AudioARR ist die Adresse `http://searxng:8080` vorbelegt, Einschalten reicht.

### Mit der Beispiel-Compose

[`docker/compose.example.yaml`](../docker/compose.example.yaml) enthält SearXNG schon
([installation.md](installation.md)):

1. In der `.env`: `searxng` in `COMPOSE_PROFILES` (Standard der Vorlage) und
   `SEARXNG_SECRET=<ausgabe von openssl rand -hex 32>`.
2. `docker compose up -d`.
3. In AudioARR unter Einstellungen → KI und Websuche, Abschnitt SearXNG: einschalten,
   „Verbindung testen“, speichern. Die Systemseite zeigt danach „Websuche (SearXNG)“.

### Auf YAMS

1. Einen Schlüssel erzeugen, `openssl rand -hex 32`, und in die `.env` von YAMS schreiben:
   `SEARXNG_SECRET=<ausgabe>`. Er schützt nur die Cookies von SearXNG und gehört nicht in
   AudioARR oder das Repository. Ohne ihn startet SearXNG nicht.
2. In `docker-compose.custom.yaml` den Dienst unter `services:` ergänzen und `configs:` ganz
   oben auf der ersten Ebene (nicht unter `services:`):

   ```yaml
   services:
     searxng:
       image: docker.io/searxng/searxng:latest   # SearXNG repariert Suchmaschinen oft: aktuell halten
       container_name: searxng
       environment:
         - SEARXNG_SECRET=${SEARXNG_SECRET:-ultrasecretkey}   # ohne .env-Eintrag startet SearXNG nicht
         - GRANIAN_HOST=0.0.0.0
       configs:
         - source: searxng_settings
           target: /etc/searxng/settings.yml
       volumes:
         - ${INSTALL_DIRECTORY}/config/searxng/config:/etc/searxng
         - ${INSTALL_DIRECTORY}/config/searxng/data:/var/cache/searxng
       # ports:
       #   - "8888:8080"   # nur, wenn SearXNG auch im Browser erreichbar sein soll
       restart: unless-stopped

   configs:
     searxng_settings:
       content: |
         use_default_settings: true
         general:
           instance_name: "SearXNG for AudioARR"
         search:
           safe_search: 0
           formats:
             - html
             - json        # ohne json antwortet SearXNG AudioARR mit HTTP 403
         server:
           limiter: false  # sonst bremst SearXNG AudioARR als Bot aus (HTTP 429)
           image_proxy: false
           public_instance: false
   ```

3. `yams start searxng`, dann in AudioARR einschalten und testen wie oben.

### Hinweise

- Docker Compose muss mindestens 2.23.1 sein (`docker compose version`), sonst kennt es
  `configs` mit `content` nicht. Dann den Inhalt von `content` als `settings.yml` in den Ordner
  legen, der als `/etc/searxng` eingebunden ist, und den Block `configs` weglassen.
- Docker schreibt die `settings.yml` beim Anlegen des Containers neu, nur lesbar. Eine von Hand
  angelegte Datei im selben Ordner wird dabei ersetzt. Änderungen am Inhalt gelten erst nach
  `docker compose up -d --force-recreate searxng`; ein einfaches `up -d` sieht sie nicht.
- `GRANIAN_HOST=0.0.0.0`: SearXNG lauscht sonst auf IPv6 (`::`) und startet auf Hosts oder in
  LXC-Containern ohne IPv6 nicht („Address family not supported“). Im Docker-Netz reicht IPv4.
- AudioARR und SearXNG müssen im selben Docker-Netz liegen. Bei YAMS ist das so, solange
  keiner der beiden über `network_mode` hinter dem VPN-Container hängt. SearXNG braucht kein
  VPN: Es fragt nur Suchmaschinen.
- Ein Token für SearXNG gibt es nicht. Das Feld „API-Key“ ist nur für einen Proxy davor, der
  `Authorization: Bearer` verlangt.
- Liefert der Test „keine Treffer“, nennt er die Suchmaschinen, die nicht geantwortet haben
  (etwa `duckduckgo (CAPTCHA)`). Ohne Namen sind in SearXNG keine Suchmaschinen aktiv. Mit
  offenem Port in der SearXNG-Oberfläche unter „Einstellungen, Suchmaschinen“ prüfen.

### Prüfung auf der Systemseite

Ist die Websuche an, fragt die Systemseite SearXNG bei jeder Prüfung (und für `/metrics`)
nach einer Suche ohne Suchbegriff. Die lehnt SearXNG ab, bevor eine Suchmaschine gefragt wird:
mit HTTP 400, wenn JSON an ist (in Ordnung), mit 403, wenn nicht. So schickt die regelmäßige
Prüfung nie Suchanfragen an Google und Co. Ein Problem ist nur eine Warnung, weil die KI-Hilfen
auch ohne Web arbeiten. Der Knopf „Verbindung testen“ in den Einstellungen sucht dagegen
wirklich, einmal nach „Hörbuch“.

### Warum AudioARR SearXNG nicht selbst startet

Geprüft am 2026-11-19, ob AudioARR SearXNG beim Einschalten selbst anlegen kann:

- **Container aus AudioARR starten:** bräuchte den Docker-Socket im AudioARR-Container. Wer den
  Socket hat, ist faktisch root auf dem Host; dazu kämen Image-Download, Netz, Neustarts und
  Updates in AudioARR. Zu viel Risiko für wenig Nutzen.
- **SearXNG ins AudioARR-Image packen:** SearXNG ist eine eigene Python-Anwendung mit eigenen
  Abhängigkeiten und eigenem Server (Granian). Das Image würde deutlich größer, im Container
  liefen zwei Dienste, und SearXNG bekäme Updates nur mit AudioARR-Releases. SearXNG repariert
  aber laufend Suchmaschinen, die sich ändern; ein veralteter Stand findet bald nichts mehr.
  Aufwand etwa ein bis zwei Tage und dauerhaft Pflege.
- **Eigener Dienst in derselben Compose-Datei (gewählt):** ein Block, über ein Profil an- und
  abschaltbar, `settings.yml` steht mit drin, AudioARR hat die Adresse vorbelegt. SearXNG
  bleibt mit `docker compose pull` aktuell.

## Was AudioARR mit der Suche macht

Der Code entscheidet, was gesucht wird; das Modell wählt weder Suchbegriffe noch Adressen
selbst. Die Funktion (etwa der Metadaten-Assistent) sucht, liest die ersten Treffer und gibt
alles als Material an das Modell. Die Leitplanken aus [ki.md](ki.md#leitplanken-ap-105)
gelten: Suchtreffer und Seiten stehen in `<data>`-Elementen und sind nie Anweisungen.

| Grenze | Standard | Wo |
| --- | --- | --- |
| Suchen pro Aufgabe | 3 | im Code der Funktion |
| Treffer pro Suche (`max_results`) | 8 | Einstellungen `searxng` |
| Seiten pro Aufgabe (`max_pages`) | 3, 0: nur Titel und Kurztext | Einstellungen `searxng` |
| Zeichen pro Seite | 12.000 | `core/ai/research.py` |
| Material pro KI-Aufruf | 60.000 Zeichen | `core/ai/guard.py` |

Schlägt eine Suche oder eine Seite fehl, macht die Funktion mit dem weiter, was sie hat, und
nennt das Problem im Ergebnis.

## Seiten lesen

`pages.py` liest nur öffentliche Seiten, weil die Adressen aus Suchergebnissen stammen, die
jemand anderes bestimmt:

- nur `http` und `https` auf den Standard-Ports, keine Adressen mit Benutzer und Passwort;
- nur Seiten, die eine Suche derselben Aufgabe geliefert hat (`Research.read`);
- der Rechnername wird vorher aufgelöst, und jede Adresse muss öffentlich sein: kein
  Loopback, keine privaten Netze (10/8, 172.16/12, 192.168/16, fc00::/7), kein Link-Local
  (169.254/16, fe80::/10), kein Carrier-NAT (100.64/10), kein Multicast. Die Anfrage geht dann
  an die geprüfte IP mit dem Namen als `Host` und TLS-Name, so kann eine zweite DNS-Antwort sie
  nicht umlenken. Das Zertifikat wird gegen den Namen geprüft;
- Weiterleitungen folgt der Leser selbst, höchstens drei, und prüft jedes Ziel genauso;
- nur `text/html`, `application/xhtml+xml` und `text/plain`, höchstens 1 MB, höchstens
  20 Sekunden;
- aus HTML wird lesbarer Text: Skripte, Styles, Navigation, Fußzeilen, Formulare und
  versteckte Teile fallen weg, Tabellenzellen werden mit `|` getrennt.

Der Leser nutzt deshalb einen eigenen `httpx`-Client statt `integrations/http.py`, ohne
wiederverwendete Verbindungen.

## Offen für den Probebetrieb

- Gegen echte Suchmaschinen und echte Seiten ist das noch nicht gelaufen (die
  Entwicklungsumgebung hat keine Namensauflösung nach außen). Gegen einen echten
  SearXNG-Container (2026.11.19) aus der Beispiel-Compose geprüft: Start mit der Konfiguration
  aus der Compose-Datei, JSON an, Limiter aus, Prüfung der Systemseite (400 und 403),
  Verbindungstest mit den Namen der Suchmaschinen ohne Antwort, Abbruch ohne `SEARXNG_SECRET`.
  Offen: Verbindungstest mit Treffern, eine Suche mit `language=de`, eine Seite über `https`.
