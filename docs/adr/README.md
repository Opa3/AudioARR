# Entscheidungen

Kurze Protokolle der Architekturentscheidungen (Architecture Decision Records). Eine Datei pro
Entscheidung, fortlaufend nummeriert. Entscheidungen werden nicht umgeschrieben: Wer eine
ändert, legt eine neue Datei an und verweist in der alten darauf.

| Nr. | Entscheidung | Stand |
| --- | --- | --- |
| [0001](0001-tech-stack.md) | Tech-Stack: Python/FastAPI, SQLite, Svelte 5, ein Container | angenommen |
| [0002](0002-metadatenquellen.md) | Metadaten: Audible/Audnexus als Hauptquelle, Hardcover als zweite | angenommen |
| [0003](0003-anmeldung.md) | Anmeldung: Keycloak per OIDC, lokaler Admin, API-Key | angenommen |
| [0004](0004-ci-im-docker-build.md) | CI-Prüfungen laufen im Docker-Build | angenommen |
