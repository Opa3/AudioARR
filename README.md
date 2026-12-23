# AudioARR

Selbst gehostete Anwendung im Stil von Radarr und Sonarr für Hörbücher. Man wünscht sich ein
Buch oder eine Serie, AudioARR sucht über Prowlarr, lädt mit qBittorrent (Usenet optional mit
SABnzbd) und sortiert das
Ergebnis so ein, dass es in Audiobookshelf beim richtigen Autor, in der richtigen Serie und mit
der richtigen Bandnummer steht.

**Stand:** Release 0.16.0 (23.12.2026). Wünsche landen sortiert in Audiobookshelf, weitere Nutzer
können über die Request-App wünschen und Hermes aus dem Chat. Was welche Version kann, steht im
[Änderungsprotokoll](CHANGELOG.md).

## Anleitung

**[Anleitung: AudioARR einrichten und benutzen](docs/anleitung.md)**, Schritt für Schritt:

- [Einrichten auf YAMS](docs/anleitung.md#teil-1-einrichten-auf-yams): Compose-Eintrag, erster
  Start, Reverse-Proxy, Keycloak, Verbindungen zu Prowlarr, qBittorrent, SABnzbd und
  Audiobookshelf, MyAnonamouse, Hermes
- [Bedienung](docs/anleitung.md#teil-2-bedienung): Admin-Bereich, Wünsche, Freigaben, Eingriffe,
  Bibliothek, Request-App für Familie und Freunde
- [Laufender Betrieb](docs/anleitung.md#teil-3-laufender-betrieb): Update, Sicherung, Notzugang
- [Wenn etwas nicht klappt](docs/anleitung.md#teil-4-wenn-etwas-nicht-klappt)

Ohne YAMS: [Installation mit der Beispiel-Compose](docs/installation.md).

In diesem Repository liegen Code, CI und die technische Dokumentation unter [`docs/`](docs/).

## Aufbau

| Pfad                 | Inhalt                                                       |
| -------------------- | ------------------------------------------------------------ |
| `backend/`           | Python 3.13, FastAPI, SQLAlchemy mit SQLite, Alembic         |
| `frontend/`          | Svelte 5 mit SvelteKit, als statische Single-Page-App gebaut |
| `Dockerfile`         | Ein Image mit Backend, Oberfläche und ffmpeg/ffprobe         |
| `docker/`            | Startskript, Beispiel-Compose und Entwicklungs-Compose       |
| `scripts/`           | Hilfsskripte, die auch die CI benutzt                        |
| `.github/workflows/` | CI auf den GitHub-Runnern (`ubuntu-latest`)                  |
| `docs/`              | Architektur, Entscheidungen, CI-Regeln, Teststrategie        |

## Entwickeln

Voraussetzungen: [uv](https://docs.astral.sh/uv/), Node.js 22 mit pnpm (über `corepack enable`),
für das Image Docker.

```sh
# Backend auf http://localhost:8585
cd backend
uv sync
AUDIOARR_CONFIG_DIR=../config uv run audioarr

# Oberfläche mit Live-Reload auf http://localhost:5173 (leitet /api an das Backend weiter)
cd frontend
pnpm install
pnpm dev
```

Test-Instanzen von Prowlarr, qBittorrent und Audiobookshelf startet
`docker compose -f docker/compose.dev.yaml up -d`, siehe [docs/entwicklung.md](docs/entwicklung.md).

Zum Betreiben: die [Anleitung](docs/anleitung.md), ohne YAMS
[docs/installation.md](docs/installation.md) mit der Beispiel-Compose
[`docker/compose.example.yaml`](docker/compose.example.yaml) (AudioARR, auf Wunsch SearXNG,
Audiobookshelf, Prowlarr, qBittorrent, SABnzbd).

## Prüfen

Ein Befehl prüft alles genau so wie die CI (Formatierung, Linting, Typen, Tests für Backend und
Oberfläche):

```sh
docker build --target check .
```

Einzeln und schneller während der Arbeit:

```sh
cd backend && uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest
cd frontend && pnpm format && pnpm lint && pnpm check && pnpm test
```

## Image bauen und starten

```sh
docker build -t audioarr:dev .
scripts/smoke-test.sh audioarr:dev          # startet, prüft und entfernt den Container wieder
docker run --rm -p 8585:8585 -v audioarr-config:/config audioarr:dev
```

| Variable              | Standard    | Bedeutung                                                       |
| --------------------- | ----------- | --------------------------------------------------------------- |
| `PUID`, `PGID`        | `1000`      | Benutzer und Gruppe, unter denen die Anwendung läuft            |
| `UMASK`               | `022`       | Rechte neu angelegter Dateien                                   |
| `TZ`                  | –           | Zeitzone, zum Beispiel `Europe/Berlin`                          |
| `AUDIOARR_PORT`       | `8585`      | Port der Weboberfläche und API                                  |
| `AUDIOARR_LOG_LEVEL`  | `INFO`      | `DEBUG`, `INFO`, `WARNING` oder `ERROR`                         |
| `AUDIOARR_LOG_FORMAT` | `text`      | `text` oder `json`                                              |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Adresse des Reverse-Proxys, dem AudioARR `X-Forwarded-*` glaubt |

`/config` enthält Datenbank, Sicherungen und die Schlüsseldatei `secret.key`, mit der die
Tokens in der Datenbank verschlüsselt sind. Den Ordner immer als Ganzes sichern. Verbindungen
und Tokens (Prowlarr, qBittorrent, SABnzbd, Audiobookshelf, Hardcover, KI, SearXNG) werden in der
Oberfläche eingetragen, nicht über Umgebungsvariablen.

## Weiterlesen

Einrichten und Betrieb:

- [Anleitung: einrichten und benutzen](docs/anleitung.md)
- [Installation mit der Beispiel-Compose](docs/installation.md)
- [Betrieb: Image, Compose-Eintrag, Sicherung, zurück auf eine ältere Version, Umzug](docs/betrieb.md)
- [Systemseite, Zustandsprüfungen und Kennzahlen für Prometheus](docs/betrieb.md#systemseite)
- [Anmeldung: erster Start, Keycloak, Audiobookshelf-Konten, Proxy-Header, API-Key](docs/anmeldung.md)
- [Einstellungen und Zugangsdaten](docs/einstellungen.md)
- [Benachrichtigungen](docs/benachrichtigungen.md)
- [Chat-Agent: Hermes Agent wünscht Hörbücher und bekommt Rückmeldung](docs/hermes.md)
- [Filmarr: die Schwester-App für Filme und Serien verbinden](docs/filmarr.md)
- [Gesamtübersicht: was in AudioARR und Filmarr hängt, lädt und neu ist](docs/gesamtuebersicht.md)
- [Einstellungen von Filmarr übernehmen: KI, Benachrichtigungen und Download-Dienste nur einmal eintragen](docs/einstellungen-teilen.md)
- [Vorschläge aus beiden Welten: Filme und Hörbücher zusammen in die KI-Vorschläge](docs/vorschlaege-gemeinsam.md)
- [Update-Hinweis: AudioARR sagt, wenn eine neue Version da ist](docs/updates.md)

Wie AudioARR arbeitet:

- [Katalog und Wünsche](docs/wuensche.md) und [vom Wunsch bis in die Bibliothek](docs/downloads.md)
- [Suche über Prowlarr](docs/suche.md), [qBittorrent](docs/qbittorrent.md),
  [Usenet über SABnzbd](docs/usenet.md), [Ratio- und Seed-Schutz für MyAnonamouse](docs/mam.md)
- [Import in den Bibliotheksordner](docs/import.md), [M4B](docs/m4b.md),
  [Kapitelmarken prüfen und reparieren](docs/kapitel.md)
- [Bibliothek: Ordnerscan, Audiobookshelf, prüfen, umsortieren, Doppelte, Lücken](docs/bibliothek.md)
- [Request-App und Wunsch-Portal: Rollen, Freigabe, Rückfragen, Grenzen](docs/portal.md)
- [E-Books anfragen](docs/ebooks.md)
- [Oberfläche: Admin-Bereich und Request-App im Einzelnen](docs/oberflaeche.md)
- [Entdecken: Startseite der Request-App, Detailseiten, Lieblingssprecher](docs/entdecken.md)
- [Verfilmungen: welche Filme und Serien auf einem Buch beruhen, aus Wikidata](docs/verfilmungen.md)
- [Einführung für neue Nutzer: Karten und Tipps in der Request-App, geführte Tour im Admin-Bereich](docs/einfuehrung.md)
- [Listen aus Goodreads, Hardcover und Audible](docs/listen.md), [Probleme melden](docs/meldungen.md)
- [KI-Hilfen](docs/ki.md) und [Websuche mit SearXNG](docs/websuche.md)
- [Statistik: Speicher, Anfragen, Downloads, Hörzeit aus Audiobookshelf](docs/statistik.md)

Entwicklung:

- [Architektur und Modulgrenzen](docs/architektur.md)
- [Datenmodell](docs/datenmodell.md)
- [Job-Queue und Zeitplaner](docs/jobs.md)
- [Änderungsprotokoll](CHANGELOG.md)
- [Entscheidungen](docs/adr/)
- [CI: Prüfungen, Image bauen und veröffentlichen](docs/ci.md)
- [Teststrategie](docs/teststrategie.md)
- [Muss-Anforderungen](docs/anforderungen.md) und [Abnahme pro Meilenstein](docs/abnahme.md)
- [Testumgebung mit Prowlarr, qBittorrent und Audiobookshelf](docs/entwicklung.md)
- [Mitarbeiten: Commits, Branches, Stil](CONTRIBUTING.md)
