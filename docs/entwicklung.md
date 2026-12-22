# Testumgebung für die Entwicklung

`docker/compose.dev.yaml` startet Test-Instanzen von Prowlarr, qBittorrent und Audiobookshelf
(AP-005). Damit lässt sich der Wunsch-Ablauf von Hand durchspielen, ohne die echten Dienste
oder die echte Bibliothek anzufassen. Für die automatischen Tests ist die Umgebung nicht nötig,
die arbeiten mit nachgebildeten Adaptern ([teststrategie.md](teststrategie.md)).

## Starten

```sh
docker compose -f docker/compose.dev.yaml up -d                 # Prowlarr, qBittorrent, Audiobookshelf
docker compose -f docker/compose.dev.yaml --profile app up -d   # dazu AudioARR aus diesem Repository
```

Alles liegt in `dev-data/` im Wurzelordner des Repositorys (von git ignoriert):

| Ordner | Inhalt |
| --- | --- |
| `dev-data/media/downloads` | Download-Ordner, in qBittorrent und Audiobookshelf `/data/downloads` |
| `dev-data/media/books` | Test-Bibliothek, überall `/data/books` |
| `dev-data/<dienst>` | Einstellungen der Dienste |

Download-Ordner und Bibliothek liegen in einem Ordner, wie in YAMS. So funktionieren Hardlinks.
Die Ports sind nur auf `127.0.0.1` erreichbar. Zum Aufräumen die Container stoppen
(`docker compose -f docker/compose.dev.yaml down`) und `dev-data/` löschen.

Die Images sind `latest`. Wer einen Fehler gegen eine bestimmte Version nachstellen will,
setzt das Tag in der Datei.

## Dienste einrichten

Zugangsdaten werden in der Oberfläche des jeweiligen Dienstes gesetzt, nie in der
Compose-Datei.

1. **Audiobookshelf** unter `http://localhost:13378`: Root-Konto anlegen, eine Bibliothek vom
   Typ Hörbücher mit dem Ordner `/data/books` anlegen. Für AudioARR einen API-Schlüssel eines
   Admin-Kontos erzeugen (Einstellungen → API-Schlüssel, in älteren Versionen das Token beim
   Benutzer).
2. **qBittorrent** unter `http://localhost:8080`: Benutzer `admin`, das vorläufige Passwort steht
   im Log (`docker logs audioarr-dev-qbittorrent-1`). Ein eigenes Passwort setzen.
3. **Prowlarr** unter `http://localhost:9696`: Anmeldung einrichten, unter Einstellungen →
   Allgemein steht der API-Key. Ein Indexer ist für die Suche nötig; für Versuche ohne Tracker
   reicht ein öffentlicher Indexer. Echte Zugänge (MAM) gehören nicht in die Testumgebung.

## AudioARR verbinden

AudioARR läuft entweder im Container (Profil `app`) oder direkt mit `uv run audioarr` (siehe
[README](../README.md#entwickeln)).

| Einstellung | AudioARR im Container | AudioARR mit `uv run` |
| --- | --- | --- |
| Prowlarr | `http://prowlarr:9696` | `http://localhost:9696` |
| qBittorrent | `http://qbittorrent:8080` | `http://localhost:8080` |
| Audiobookshelf | `http://audiobookshelf` | `http://localhost:13378` |
| Bibliothek | `/data/books` | `<Repository>/dev-data/media/books` |
| Speicherpfad in qBittorrent | `/data/downloads/audioarr` | `/data/downloads/audioarr` |
| Pfadzuordnungen | keine | qBittorrent und Audiobookshelf: `/data` → `<Repository>/dev-data/media` |

Mit `uv run` sieht AudioARR die Ordner unter einem anderen Pfad als die Container, deshalb die
Pfadzuordnungen ([einstellungen.md](einstellungen.md)). Im Container ist überall `/data` gleich.

Zum Füllen der Test-Bibliothek eignen sich gemeinfreie Hörbücher, zum Beispiel von LibriVox,
im Layout `Autor/Serie/NN - Titel/`. Der Audio-Testkorpus der Tests ([import.md](import.md#audio-testkorpus-ap-131))
erzeugt passende kleine Dateien mit ffmpeg.
