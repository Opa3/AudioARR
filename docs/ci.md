# CI auf den Runnern von GitHub

Die CI läuft auf den Runnern, die GitHub selbst bereitstellt (`ubuntu-latest`). Das Repository
ist öffentlich, deshalb gehört kein eigener (selbst gehosteter) Runner dahinter: Er würde Code
aus Pull Requests von Fremden ausführen.

Auf den GitHub-Runnern gibt es keinen Docker-Cache zwischen den Läufen und auch nicht zwischen
den Jobs. Ein Pull Request braucht deshalb rund 25 bis 35 Minuten. Das `concurrency`-Gerüst
bricht überholte Läufe ab, damit nichts unnötig weiterläuft.

## Pull Requests aus Forks

Pull Requests aus Forks durchlaufen dieselben Prüfungen („Prüfen und Testen“ und „Image bauen
und starten“). GitHub gibt ihnen ein `GITHUB_TOKEN`, das nur lesen darf, und keine Secrets; der
Workflow verwendet den Auslöser `pull_request`, nie `pull_request_target`. Veröffentlicht wird
nur nach einem Push auf `main` oder ein Versions-Tag in `Opa3/AudioARR`.

In den Einstellungen des Repositorys (Actions → General) gehört dazu: Läufe von Beitragenden
von außen erst nach Freigabe, und die Vorgabe für `GITHUB_TOKEN` auf „nur lesen“.

## Wie der Workflow die Regeln einhält

| Regel | Umsetzung in `.github/workflows/ci.yml` |
| --- | --- |
| Nichts auf dem Runner installieren | Alle Prüfungen laufen innerhalb von `docker build` (Ziel `check`), auch die Prüfung der Beispiel-Compose mit `docker compose config` im Image `docker:29-cli` ([installation.md](installation.md#prüfen)). Der Job selbst ruft nur `docker` auf. |
| Arbeitsverzeichnis bleibt sauber | Der Build schreibt nichts in das ausgecheckte Verzeichnis, es entstehen dort keine Dateien mit fremdem Besitzer. |
| Eindeutige Namen | Jedes Image und jeder Container heißt `audioarr-ci-<Lauf-ID>-<Versuch>`. |
| Nur Eigenes aufräumen | Ein Schritt mit `if: always()` entfernt genau diese Namen, auch nach einem Fehlschlag. Kein `prune`, kein Löschen nach Muster. |
| Keine festen Host-Ports | Der Start-Test veröffentlicht keinen Port und prüft per `docker exec` im Container. |
| Läufe stapeln sich nicht | `concurrency` pro Branch, ein neuer Lauf bricht den alten ab. |
| Zeitlimit | 40 Minuten für „Prüfen und Testen“ (die Backend-Tests brauchen ohne Cache allein rund 19 Minuten), 20 Minuten für die übrigen Jobs. |
| Minimale Rechte | `permissions: contents: read`, das Checkout speichert kein Token im Arbeitsverzeichnis. Nur der Job „Veröffentlichen nach GHCR“ bekommt zusätzlich `packages: write`. |
| Anmeldung bei GHCR | Nur im Veröffentlichungs-Job, mit dem `GITHUB_TOKEN` des Laufs und einer eigenen Docker-Konfiguration unter `$RUNNER_TEMP` (`DOCKER_CONFIG`), die am Ende gelöscht wird. |
| Kein fremder Code mit Rechten | Kein `pull_request_target`, keine Secrets für Pull Requests, keine Daten aus dem Ereignis (Titel, Branch-Namen, Texte) in Shell-Befehlen. |
| Fremde Actions | Nur `actions/checkout`, festgenagelt auf einen Commit. |

Falls Docker Hub Anfragen begrenzt, lässt sich ein Spiegel nutzen, ohne das Dockerfile zu
ändern: `docker build --build-arg BASE_REGISTRY=mirror.gcr.io/library ...`

## Stufen

| Stufe | Inhalt | Wann |
| --- | --- | --- |
| Prüfen und Testen | Formatierung, Linting, Typprüfung, Unit- und Integrationstests für Backend und Oberfläche | jeder Pull Request (auch aus Forks), jeder Push auf `main` |
| Image bauen und starten | Vollständiges Image, Start-Test: wird gesund, läuft nicht als root, ffmpeg vorhanden, Oberfläche wird ausgeliefert, fährt sauber herunter | jeder Pull Request, jeder Push auf `main` |
| Veröffentlichen nach GHCR | Baut das Image (aus dem Cache der Stufe davor) mit OCI-Labels (Quelle, Commit, Version) und lädt es nach `ghcr.io/opa3/audioarr` hoch. Tags siehe unten | Push auf `main`, Tags `v*`; nie für Pull Requests |
| `latest` setzen | Gibt dem Image des höchsten Releases zusätzlich den Tag `latest` | nach jedem Hochladen |
| Ausrollen | von Hand, nie automatisch | – |

### Image-Tags

| Auslöser | Tags |
| --- | --- |
| Push auf `main` | `main`, `sha-<12 Zeichen des Commits>` |
| Tag `v1.2.3` | `1.2.3`, `1.2`, `sha-…` |
| Tag `v1.2.3-rc.1` | `1.2.3-rc.1`, `sha-…` |

Ein Versions-Tag muss zu `version` in `backend/pyproject.toml` passen, sonst bricht der Job ab:
Die Oberfläche und `/api/v1/system/status` zeigen diese Version.

`latest` zeigt immer auf das höchste veröffentlichte Release, nie auf den Stand von `main`
und nie auf eine Vorabversion. Dafür liest der Job „latest auf das höchste Release setzen“ nach
jedem Hochladen die Releases auf GitHub, lässt Entwürfe, Vorabversionen und alles außer `vX.Y.Z`
weg und gibt dem Image der höchsten Version zusätzlich den Namen `latest`. Gebaut wird dabei
nichts. Ein später veröffentlichtes älteres Release bewegt `latest` darum nicht zurück, ein Tag
ohne Release auf GitHub bewegt es gar nicht.
Was davon in den Compose-Eintrag gehört, steht in [betrieb.md](betrieb.md#image-und-versionen).

Das Paket ist öffentlich und mit dem Repository verknüpft (Label
`org.opencontainers.image.source`), dadurch darf der `GITHUB_TOKEN` es beschreiben.
