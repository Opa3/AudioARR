# Installation mit der Beispiel-Compose

[`docker/compose.example.yaml`](../docker/compose.example.yaml) startet AudioARR und auf Wunsch
alles drumherum aus einer Datei: SearXNG für die Websuche, Audiobookshelf, Prowlarr,
qBittorrent und SABnzbd, dazu ein auskommentierter VPN-Block mit gluetun. Für YAMS, wo die
Dienste schon laufen, gilt stattdessen die [Anleitung](anleitung.md#teil-1-einrichten-auf-yams)
mit dem Compose-Eintrag aus [betrieb.md](betrieb.md#compose-eintrag-für-yams) und für SearXNG
[websuche.md](websuche.md#auf-yams).

## Schritte

1. Einen Ordner anlegen, etwa `/opt/audioarr`, und hineinkopieren:
   `docker/compose.example.yaml` als `compose.yaml`, `docker/env.example` als `.env`.
2. `.env` anpassen:
   - `COMPOSE_PROFILES`: welche Dienste mitstarten, durch Komma getrennt (`searxng`,
     `audiobookshelf`, `prowlarr`, `qbittorrent`, `sabnzbd`). Ohne Profil startet nur AudioARR.
     Ein Dienst, der schon anderswo läuft, bleibt aus; AudioARR braucht nur seine Adresse.
   - `PUID`, `PGID`, `TZ`: Benutzer und Gruppe für Konfiguration und Medien, Zeitzone.
   - `CONFIG_ROOT`: darunter bekommt jeder Dienst einen Ordner (`audioarr`, `prowlarr`, ...).
   - `MEDIA_ROOT`: der Medienordner, in jedem Container als `/data`.
   - `SEARXNG_SECRET`: nur mit `searxng`, einmal `openssl rand -hex 32`.
3. `docker compose up -d`.
4. Weiter mit der [Anleitung ab dem ersten Start](anleitung.md#3-erster-start). Die Adressen
   für AudioARR:

| Dienst | Adresse in AudioARR | Im Browser |
| --- | --- | --- |
| Audiobookshelf | `http://audiobookshelf:80` | `http://<host>:13378` |
| Prowlarr | `http://prowlarr:9696` | `http://<host>:9696` |
| qBittorrent | `http://qbittorrent:8081` | `http://<host>:8081` |
| SABnzbd | `http://sabnzbd:8080` | `http://<host>:8080` |
| SearXNG | `http://searxng:8080` (vorbelegt) | kein Port, siehe [websuche.md](websuche.md) |
| hinter gluetun | `http://gluetun:9696`, `http://gluetun:8081` | über die Ports von gluetun |

## Medienordner

Alle Container sehen denselben Ordner als `/data`, wie bei YAMS:

| Ordner | Wer |
| --- | --- |
| `/data/books` | Bibliothek: Audiobookshelf liest, AudioARR schreibt (Einstellungen → Bibliothek) |
| `/data/downloads/torrents` | Speicherort in qBittorrent |
| `/data/downloads/usenet` | Ordner für fertige Downloads in SABnzbd |

Weil Downloads und Bibliothek auf demselben Dateisystem liegen, legt AudioARR beim Import
Hardlinks statt Kopien an, und es braucht keine Pfadzuordnung zwischen den Containern.

## Was wohin gehört

- **Compose-Datei und `.env`:** nur, was ein Container vor dem Start braucht: Benutzer, Pfade,
  `SEARXNG_SECRET` und mit VPN die Schlüssel von gluetun.
- **Oberflächen der Dienste und AudioARR:** alle Logins, API-Keys und Tokens (Prowlarr,
  qBittorrent, Audiobookshelf, Keycloak, Audible, Hardcover, KI). AudioARR speichert sie
  verschlüsselt in `/config` ([einstellungen.md](einstellungen.md)).

## Rechte des Containers

AudioARR startet als root, gibt `/config` an `PUID:PGID` und läuft danach dauerhaft als dieser
Nutzer. Mehr kann der Container in der Beispiel-Compose auch nicht: Alle übrigen Rechte von root
sind weg (`cap_drop`), kein Programm darin bekommt welche dazu (`no-new-privileges`), und sein
Dateisystem ist bis auf `/config`, `/data` und `/tmp` schreibgeschützt. So wenig wie möglich gilt
auch für `/data`: AudioARR braucht Bibliothek und Downloads, nicht den ganzen Server.

## VPN mit gluetun

MyAnonamouse bindet eine Sitzung an die IP oder das ASN, von dem sie kommt. Laufen Prowlarr und
qBittorrent hinter einem VPN, müssen auch die Anfragen von AudioARR an MyAnonamouse durch
denselben Tunnel ([mam.md](mam.md)). Dafür den gluetun-Block in der Compose-Datei
einkommentieren und den Anbieter nach dem [gluetun-Wiki](https://github.com/qdm12/gluetun-wiki)
eintragen, dann:

1. bei Prowlarr und qBittorrent `network_mode: service:gluetun` einkommentieren und deren
   `ports` entfernen (die Ports stehen dann bei gluetun);
2. in AudioARR Prowlarr als `http://gluetun:9696` und qBittorrent als `http://gluetun:8081`
   eintragen;
3. in AudioARR unter MyAnonamouse das Feld **Proxy** auf `http://gluetun:8888` setzen
   (`HTTPPROXY: "on"` bei gluetun).

AudioARR und SearXNG bleiben außerhalb des Tunnels.

## Update

`AUDIOARR_VERSION` in der `.env` setzen oder die Version in `compose.yaml` erhöhen, dann
`docker compose pull && docker compose up -d`. Vorher [CHANGELOG.md](../CHANGELOG.md) lesen.
Mit `AUDIOARR_VERSION=latest` bleibt die Nummer weg, und `pull` holt immer das neueste Release
([betrieb.md](betrieb.md#latest-statt-fester-version)).
Ändert sich der SearXNG-Teil der Compose-Datei, braucht es einmal
`docker compose up -d --force-recreate searxng` ([websuche.md](websuche.md#hinweise)).

## Prüfen

`docker compose config` zeigt die fertige Konfiguration mit allen Werten aus der `.env`. Die CI
prüft die Beispiel-Compose bei jedem Lauf mit allen Profilen auf diese Weise.
