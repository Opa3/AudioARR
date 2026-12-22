# Mitarbeiten

## Sprache

- Dokumentation und Issues: Deutsch.
- Code, Bezeichner und Code-Kommentare: Englisch.
- Texte der Oberfläche: immer in beiden Sprachen (`frontend/src/lib/i18n/messages/`).

## Branches und Pull Requests

- `main` ist immer baubar. Änderungen kommen über Pull Requests, die CI muss grün sein.
- Ein Pull Request behandelt eine Sache oder wenige zusammenhängende und sagt in der
  Beschreibung, welche.
- Datenbankmigrationen bilden eine einzige Kette. Wer rebased und eine fremde Migration
  vorfindet, hängt die eigene dahinter (`down_revision` anpassen). Ein Test prüft das.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/de/), Betreff auf Englisch im
Imperativ, höchstens 72 Zeichen:

```
feat(indexers): add Prowlarr search adapter
fix(import): keep existing series folder name
```

Typen: `feat`, `fix`, `refactor`, `test`, `docs`, `ci`, `build`, `chore`. Der Bereich in
Klammern ist das Modul (`api`, `core`, `db`, `jobs`, `indexers`, `downloads`, `library`,
`metadata`, `ui`, `docker`).

## Stil

Formatierung und Linting sind automatisiert und werden von der CI erzwungen:

- Backend: `ruff format`, `ruff check`, `mypy --strict`
- Oberfläche: `prettier`, `eslint`, `svelte-check`

Vor dem Push genügt `docker build --target check .`

## Zugangsdaten

Keine Zugangsdaten, API-Keys oder Passkeys im Repository, in Testdaten, in Logs oder in
Fehlermeldungen. Testdaten aus echten Systemen werden vorher bereinigt (Download-URLs von MAM
enthalten einen Passkey). Jeder Token, den der Code zur Laufzeit kennt, wird mit
`audioarr.logging.register_secret` angemeldet, damit er in keiner Logzeile erscheinen kann.
