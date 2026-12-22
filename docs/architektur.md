# Architektur und Modulgrenzen

Diese Seite beschreibt, wie die Architektur im Code abgebildet ist und welche Regeln gelten, damit mehrere Arbeitspakete parallel
entstehen können, ohne sich in die Quere zu kommen.

## Ein Prozess, ein Container

```
Browser ──> FastAPI ──> /api/v1/...      REST-API (JSON, OpenAPI unter /api/docs)
                   ├──> /healthz         Lebenszeichen für Healthcheck und Monitoring
                   └──> alles andere     gebaute Oberfläche (Single-Page-App)
```

Das Backend liefert die gebaute Oberfläche selbst aus. Unbekannte Pfade bekommen die
`index.html` der Oberfläche, unbekannte Pfade unter `/api/` bleiben ein JSON-404.

## Backend (`backend/src/audioarr/`)

| Modul | Aufgabe | Darf importieren |
| --- | --- | --- |
| `config.py` | Einstellungen aus Umgebungsvariablen (nur Port, Pfade, Logging) | – |
| `logging.py` | Logging, Maskierung von Zugangsdaten | – |
| `db/` | Engine, Sitzungen, ORM-Modelle, Migrationen | `config`, `core.types` |
| `core/` | Fachlogik: Katalog, Wünsche, Release-Auswahl, Import | `db`, Schnittstellen aus `integrations` |
| `core/settings/` | Einstellungen aus der Oberfläche, gespeichert in der Datenbank | `db`, `core.crypto`, `logging` |
| `core/ai/` | Sprachmodell: Leitplanken, Grenzen, Protokoll ([ki.md](ki.md)). Bekommt den Client über eine Fabrik übergeben | `core.settings`, `db`, Schnittstelle aus `integrations/ai` |
| `core/auth/` | Anmeldung: Admin-Zugang, API-Key, Sitzungen, Keycloak ([anmeldung.md](anmeldung.md)) | `core.settings`, Schnittstelle aus `integrations/identity` |
| `core/crypto.py` | Verschlüsselung der Zugangsdaten mit der Schlüsseldatei in `/config` | `logging` |
| `integrations/` | Adapter zu fremden Systemen | `core.types`, `logging` |
| `jobs/` | Gespeicherte Jobs und Zeitplaner, der Wunsch-Ablauf als Jobs (`pipeline.py`, `importing.py`), Bestand einlesen (`library.py`), tägliche Sicherung (`maintenance.py`) | `core`, `db`, `connections`, `backup`, Schnittstellen aus `integrations` |
| `api/` | HTTP-Schicht, keine Fachlogik | alles oben |
| `connections.py` | Baut Adapter aus den Einstellungen (einzige Stelle dafür) | `core.settings`, `integrations` |
| `backup.py` | Sicherung und Wiederherstellung von Datenbank und Schlüssel ([betrieb.md](betrieb.md)) | `config`, `db.migrate` |
| `main.py` | Baut die Anwendung zusammen | alles |

Regeln:

- `core` kennt weder FastAPI noch HTTP. Es bekommt Adapter übergeben und spricht nur mit den
  Schnittstellen aus `integrations/*/base.py`.
- Adapter kennen weder die Datenbank noch `core` (außer `core.types`). Sie bekommen ihre
  Verbindungsdaten als Argumente und geben die Datentypen aus ihrer `base.py` zurück.
- `api` enthält nur Ein- und Ausgabe: Anfrage prüfen, `core` aufrufen, Antwort formen.

### Adapter (`integrations/`)

Jede Art von Fremdsystem hat ein eigenes Paket. `base.py` legt die Schnittstelle (ein
`Protocol`) und die ausgetauschten Daten fest, daneben liegt ein Modul pro System.

| Paket | Schnittstelle | Erstes System | Arbeitspakete |
| --- | --- | --- | --- |
| `metadata/` | `MetadataProvider` | Audible/Audnexus; Hardcover für Bandnummern; die Suche von Audiobookshelf, wenn Audible nicht antwortet | AP-030 bis AP-033 |
| `indexers/` | `Indexer` | Prowlarr (aktuell nur MAM) | AP-040 |
| `download_clients/` | `DownloadClient` | qBittorrent | AP-050 bis AP-055 |
| `library/` | `LibraryTarget` | Audiobookshelf | AP-060, AP-067 |
| `ai/` | `AiClient` | Ollama, Ollama Cloud, Claude API | AP-100 |
| `websearch/` | `WebSearch`, `PageFetcher` | SearXNG, Leser für öffentliche Webseiten | AP-110, AP-111 |

Für alle Adapter gilt:

- HTTP nur über `integrations/http.py` (`build_client`, `request`, `request_json`). Das sorgt
  für einheitliche Zeitlimits und übersetzt Fehler in `IntegrationUnavailableError`,
  `IntegrationAuthError` und `IntegrationResponseError`. Ausnahmen: der Claude-Adapter nutzt
  das offizielle SDK ([ki.md](ki.md#claude-api)), der Seitenleser prüft jede Adresse vor dem
  Verbinden ([websuche.md](websuche.md#seiten-lesen)).
- Fehlermeldungen nennen System und Status, nie die URL. URLs können API-Keys enthalten.
  Der HTTP-Status steht zusätzlich in `status_code` des Fehlers. So kann ein Adapter „nicht
  gefunden“ (404) von „zu viele Anfragen“ (429) unterscheiden, ohne die Meldung zu lesen.
- Tests simulieren das Fremdsystem mit `httpx.MockTransport` (Parameter `transport` von
  `build_client`). Kein Test spricht mit einem echten System.
- Eine Schnittstelle darf wachsen, wenn ein Adapter mehr braucht. Die Änderung gehört dann in
  denselben Pull Request wie der Adapter.

Adapter werden nur über `connections.py` aus den Einstellungen gebaut (`build_indexer`,
`build_download_client`, `build_library_target`). Fehlt etwas, kommt `NotConfiguredError` mit
den fehlenden Feldnamen. Wer einen Adapter baut, schließt ihn auch (`async with`). Der
Metadaten-Anbieter ist die Ausnahme: Er hält Zwischenspeicher und Anfragebegrenzung für alle,
deshalb gibt es genau eine Instanz in `app.state.metadata`.

Metadaten-Anbieter teilen sich zwei Bausteine in `integrations/metadata/`:

- `cache.py` (`TTLCache`): Zwischenspeicher im Arbeitsspeicher mit Ablaufzeit je Eintrag. Lädt
  jeden Schlüssel nur einmal, auch wenn mehrere Stellen gleichzeitig fragen. Fehler werden nicht
  gespeichert. Ein Neustart leert ihn, ein dauerhafter Speicher in der Datenbank folgt später.
- `ratelimit.py` (`RateLimiter`): begrenzt die Anfragen pro Zeitfenster. Jeder Anbieter hat pro
  Fremdsystem einen eigenen.

### Datenbank

- SQLite im WAL-Modus unter `/config/audioarr.db`, Zugriff asynchron über SQLAlchemy.
- Modelle liegen in `db/models/` und werden in `db/models/__init__.py` importiert.
- Migrationen: `cd backend && uv run alembic revision --autogenerate -m "..."`. AudioARR führt
  sie beim Start selbst aus und legt vorher eine Sicherung unter `/config/backups/` an. Eine
  Datenbank einer neueren Version öffnet sie nicht ([betrieb.md](betrieb.md)).
- Es gibt genau eine Migrationskette (siehe [CONTRIBUTING.md](../CONTRIBUTING.md)).
- Tabellen und Regeln für Zeitstempel, Enums und Beziehungen: [datenmodell.md](datenmodell.md).

### Einstellungen und Zugangsdaten

- Verbindungen und Tokens stehen in der Datenbank, Geheimnisse verschlüsselt. Zugriff über
  `app.state.settings_store` ([einstellungen.md](einstellungen.md)).
- Die API gibt Abschnitte nur über `public_dump()` aus.

### Jobs

- Alles, was länger dauert oder fehlschlagen kann, läuft als gespeicherter Job über
  `app.state.jobs` ([jobs.md](jobs.md)).
- Handler werden in `main.py` registriert, bevor der Worker startet.

### API

- Alles unter `/api/v1`, ein Modul pro Ressource in `api/v1/`, eingetragen in `api/v1/router.py`.
- Jede Route unter `/api/` braucht eine Anmeldung, das erledigt `api/security.py` zentral.
  Wer wissen muss, wer fragt, nimmt `CurrentUserDep` ([anmeldung.md](anmeldung.md)).
- Ein- und Ausgaben sind Pydantic-Modelle, damit die OpenAPI-Beschreibung vollständig ist.
- Zugangsdaten werden nie zurückgegeben, auch nicht maskiert als Teil einer URL.

## Oberfläche (`frontend/`)

- SvelteKit 3 mit Svelte 5 (Runes), als statische Single-Page-App gebaut (`adapter-static`).
- Seiten liegen in `src/routes/`, gemeinsam genutzter Code in `src/lib/`. Importe über den
  Alias `#lib/...` brauchen die Dateiendung (`#lib/api/client.ts`).
- API-Zugriffe nur über `src/lib/api/` (ein Modul pro Ressource, aufbauend auf `client.ts`).
- Ein Raster ohne `grid-cols-*` (`class="grid gap-2"`) hat eine Spalte, die mit ihrem Inhalt
  wächst. Steht darin eine Zeile, die nicht umbrechen darf (`truncate`, `whitespace-nowrap`),
  wird die Spalte so breit wie der ganze Text und ragt aus ihrem Kasten. Solche Raster bekommen
  `grid-cols-1` (eine Spalte, die schrumpfen darf). Ein Bild, das seine Fläche füllen soll,
  liegt `absolute inset-0` in einem Kasten mit festem Seitenverhältnis, damit seine eigene
  Größe nichts verschiebt (`CoverTile.svelte`).
- Texte nur über `t('schlüssel')` aus `src/lib/i18n/`. Deutsch ist die Referenz, ein Test
  prüft, dass Englisch dieselben Schlüssel und Platzhalter hat.
- Farben nur über die semantischen Klassen aus `src/routes/layout.css` (`bg-surface`,
  `text-fg-muted`, `bg-accent text-accent-fg`, ...). So funktionieren helles und dunkles Design
  ohne Sonderfälle in den Komponenten. Das Aussehen heißt „Graphit“: ein neutraler Rahmen ohne
  Verläufe, die Farbe kommt von den Covern.
  - Flächen: `surface` (Grund), `surface-raised` (Karten), `surface-sunken` (Seitenleiste,
    Platzhalter), `surface-hover`. Linien: `border`, `border-strong`. Text: `fg`, `fg-muted`,
    `fg-faint`.
  - `accent` ist die Hauptaktion und der aktive Eintrag. Er hat die Farbe des Textes
    (papierweiß auf Graphit, Tinte auf Papier) und taugt deshalb nicht als Linkfarbe. Links im
    Text bekommen die Klasse `link` (Unterstrich).
  - `avatar` ist das Kürzel der angemeldeten Person, der einzige warme Fleck im Rahmen.
    `person-1` bis `person-4` sind die Kreise vor den Namen in Listen (`personTone` in
    `lib/wishes/person.ts`): vier gedeckte Farben, dieselbe Person bekommt immer dieselbe.
  - Ankreuzfelder zeichnet `layout.css` für die ganze Oberfläche (Kasten, Haken, Strich für
    „teilweise“). Ein `<input type="checkbox">` braucht nur noch seine Größe (`size-4`).
  - `scrim`, `scrim-fg` und `scrim-ink` dunkeln ein Cover unter dem ab, was darauf liegt (weiße
    Schrift, dunkle Schrift auf weißem Knopf). Cover sind Bilder und in beiden Designs gleich,
    also auch das, was auf ihnen liegt. Nichts wird weichgezeichnet (kein `backdrop-blur`).
  - `stage` ist der neutrale dunkle Grund einer Fläche, die ihre Farbe vom Cover nimmt (Vorschlag
    und Karten auf „Entdecken“, die Bühne des Hörbuchs, [entdecken.md](entdecken.md)), und der Grund
    des Erscheinungstags unten auf einem Cover; `on-stage` ist der Text darauf. Eine solche Fläche
    behält `stage`, wenn sich die Farbe nicht auslesen lässt, ist in beiden Designs dunkel und trägt
    die Klasse `on-cover`: Darin haben Papier, Tinte und die Zustandsfarben die Werte des dunklen
    Designs.
  - Zustände haben eigene Farben: `ok` (da), `warn` (wartet auf einen Menschen), `info`
    (AudioARR arbeitet), `danger` (Problem). Ein Zustand steht als ruhiges Etikett mit farbigem
    Punkt (`StatusBadge`), nicht als farbige Fläche. Die Request-App sagt ihn in einem Wort mit
    Punkt (`lib/portal/StateWord.svelte`, [oberflaeche.md](oberflaeche.md#stand-in-worten)) und
    kennt kein `danger`.
  - Schriften: Newsreader für Buchtitel und große Überschriften (`--font-title`, Klassen
    `title-page`, `title-book`, `title-section` in der Request-App, `title-admin` für die
    Seitentitel des Admin-Bereichs, `font-title` für einzelne Titel), Hanken Grotesk für alles
    andere, auch für kleinere Überschriften (`h1` bis `h3` ohne eigene Klasse). Das gilt in
    beiden Bereichen. Die Schriftdateien kommen über fontsource mit dem Build, nie von einem
    fremden Server.
  - Die Request-App (`data-area="app"` am Wurzelelement) hat eigene Maße: Ecken `rounded-cover`,
    `rounded-panel`, `rounded-card`, `rounded-sheet` und `rounded-button`, Knöpfe `h-button`
    (52 px) und `h-button-sm` (44 px), die Breakpoints `desktop` (900 px) und `wide` (1200 px),
    dazu ihr helles Papier und Dunkel als Vorgabe ([oberflaeche.md](oberflaeche.md#aussehen-der-request-app)).
  - Bewegung antwortet nur auf das, was jemand tut. In der Request-App schaltet
    `prefers-reduced-motion` Übergänge und Animationen ab; alle Dauern und Kurven stehen in
    `MOTION` in `lib/motion.ts`, für CSS als `--motion-…` ([oberflaeche.md](oberflaeche.md#bewegung)).
