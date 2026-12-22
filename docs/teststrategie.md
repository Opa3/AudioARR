# Teststrategie

Ziel: Fehler fallen in Tests auf, nicht in der echten Bibliothek. Kein Test braucht ein echtes
Prowlarr, qBittorrent oder Audiobookshelf, und kein Test fasst die echte Bibliothek an.

## Ebenen

| Ebene | Was wird geprüft | Womit | Wo |
| --- | --- | --- | --- |
| Unit | Reine Logik: Release-Parser, Bewertung, Namensschema, Sprach- und Ausgabenlogik, Serienzuordnung | `pytest`, `vitest` | `backend/tests/`, `frontend/src/**/*.spec.ts` |
| API | Endpunkte samt Datenbank, gegen die echte Anwendung im selben Prozess | `pytest` mit `httpx.ASGITransport`, frische SQLite-Datei pro Test | `backend/tests/` |
| Integration | Adapter gegen nachgebildete Antworten der Fremdsysteme, einschließlich Fehlerfällen (nicht erreichbar, 401, kaputte Antwort) | `httpx.MockTransport`, Antworten als bereinigte JSON-Dateien | `backend/tests/integrations/` |
| Dateisystem | Import: Hardlink oder Kopie, Arbeitsordner, Rechte, Wiedererkennen bestehender Ordner | `pytest` mit `tmp_path`, nachgebaute Bibliotheksstruktur | `backend/tests/` |
| Audio | ffprobe-Analyse und Reihenfolge der Dateien an einem Testkorpus, den ffmpeg bei jedem Lauf erzeugt ([import.md](import.md)) | `pytest -m audio` | `backend/tests/importer/` |
| Container | Image startet, wird gesund, läuft nicht als root, Oberfläche und ffmpeg vorhanden | `scripts/smoke-test.sh` | CI |
| Oberfläche | Die wichtigsten Abläufe im Browser gegen eine Anwendung mit nachgebildeten Adaptern | Playwright | folgt mit den ersten echten Abläufen (M2) |
| Probebetrieb | Läufe gegen eine Test-Bibliothek im LXC | von Hand, Checkliste pro Meilenstein | AP-132, AP-133 |

## Regeln

- Jeder behobene Fehler bekommt einen Test, der ohne die Korrektur fehlschlägt.
- Testdaten bilden die Formen echter Systeme (Release-Namen, API-Antworten) nach, mit erfundenen
  Autoren und Titeln. Nichts wird aus einer echten Bibliothek oder einem echten Download-Ordner
  übernommen, und keine Passkeys, Tokens, Benutzernamen oder internen Adressen.
- Der Release-Parser (AP-041) bekommt eine Tabelle von Release-Namen mit dem erwarteten
  Ergebnis. Neue Problemfälle kommen als weitere Zeile mit derselben Form dazu.
- Alles, was in die Bibliothek schreibt, wird zusätzlich mit einem Wiederholungslauf getestet:
  Der zweite Lauf darf nichts verändern und nichts doppelt anlegen.
- Tests sind schnell. Was länger als wenige Sekunden braucht, bekommt eine eigene Markierung
  (`integration`, `audio`) und kann getrennt laufen.
- Die Kernanforderung, dass ein Wunsch richtig einsortiert in Audiobookshelf ankommt, bekommt
  einen durchgehenden Test über alle Schritte mit nachgebildeten Adaptern (mit AP-141).
