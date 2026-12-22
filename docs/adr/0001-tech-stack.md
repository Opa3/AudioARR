# 0001 – Tech-Stack

Datum: 15.11.2026 · Stand: angenommen

## Ausgangslage

Die Wahl war offen, mit zwei Vorgaben: Es soll schnell sein und keine geplante Funktion
ausschließen. AudioARR läuft als ein Container, für vorerst einen Nutzer.

## Entscheidung

| Bereich | Wahl |
| --- | --- |
| Backend | Python 3.13, FastAPI, Pydantic, httpx, durchgehend asynchron |
| Datenbank | SQLite im WAL-Modus, SQLAlchemy 2 (asynchron über aiosqlite), Alembic |
| Jobs | Eigene Queue in SQLite, Worker im selben Prozess |
| Oberfläche | Svelte 5 mit SvelteKit 3, statisch gebaut und vom Backend ausgeliefert, Tailwind CSS 4 |
| Audio | ffprobe für die Analyse, M4B-Umwandlung über Audiobookshelf |
| Container | Ein Image, Multi-Stage-Build, Anwendung läuft nicht als root (PUID/PGID) |
| Werkzeuge | uv, ruff, mypy (strict), pytest · pnpm, prettier, eslint, svelte-check, vitest |

## Begründung

- Die rechenintensive Arbeit erledigen ffmpeg und Audiobookshelf. AudioARR selbst wartet vor
  allem auf andere Dienste. Dafür ist asynchrones Python schnell genug, die Sprache des
  Backends ist nicht der Engpass.
- Python hat die kürzesten Wege zu allem, was geplant ist: Audio-Tags, Metadatenquellen und
  die SDKs der KI-Anbieter. Keine geplante Funktion wird ausgeschlossen.
- SQLite braucht keinen zweiten Container, lässt sich als eine Datei sichern und reicht für
  einen Nutzer mit einigen tausend Büchern bei weitem. SQLAlchemy hält den Weg zu Postgres
  offen.
- Eine eigene Job-Queue in SQLite vermeidet Redis. Jobs überleben Neustarts.
- Svelte erzeugt kleine Bundles. Als statische App braucht
  die Oberfläche keinen eigenen Server im Container.

## Folgen

- Ein Prozess: Zeitplaner und Worker laufen im selben Prozess wie die API. Lange oder
  blockierende Arbeit (Dateien kopieren, ffprobe) läuft in Threads oder Unterprozessen.
- SQLite erlaubt nur einen Schreiber gleichzeitig. Schreibvorgänge bleiben kurz.

## Verworfen

- Rust (axum) oder Go: schneller zur Laufzeit, aber langsamer in der Entwicklung und mit
  weniger fertigen Bibliotheken für Metadaten und KI. Der Laufzeitvorteil käme hier nicht an.
- Postgres, Redis, Celery: zusätzliche Container ohne Nutzen bei einem Nutzer.
