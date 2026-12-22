# 0004 – CI-Prüfungen laufen im Docker-Build

Datum: 15.11.2026 · Stand: angenommen

## Ausgangslage

Die Prüfungen sollen auf jedem Runner und auf jedem Rechner mit Docker gleich laufen, ohne dort
etwas zu installieren oder zu hinterlassen.

## Entscheidung

Formatierung, Linting, Typprüfung und Tests sind Stufen des Dockerfiles (Ziel `check`). Der
CI-Job ruft nur `docker build` auf. Dasselbe Kommando läuft lokal.

## Begründung

- Auf dem Runner wird nichts installiert, weder Python noch Node.
- Der Build schreibt nichts in das Arbeitsverzeichnis des Runners. Das vermeidet das bekannte
  Problem von Container-Jobs, die dort Dateien mit fremdem Besitzer hinterlassen und den
  nächsten Lauf blockieren.
- CI und lokale Prüfung sind identisch, es gibt keine zweite Beschreibung der Werkzeuge.
- BuildKit führt Backend- und Frontend-Prüfung parallel aus und überspringt unveränderte Teile.

## Folgen

- Testausgaben stehen im Build-Protokoll (`--progress=plain`).
- Tests, die laufende Nebendienste brauchen, passen nicht in einen Build. Sie bekommen später
  einen eigenen Job mit eindeutig benannten Containern (siehe [CI-Regeln](../ci.md)).
