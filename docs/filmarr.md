# Filmarr: die Schwester-App für Filme und Serien

[Filmarr](https://github.com/Opa3/Filmarr) steuert Filme und Serien (Radarr, Sonarr, Jellyfin
und Co.) so, wie AudioARR die Hörbücher steuert. Die beiden Apps laufen getrennt und haben
getrennte Datenbanken. Damit sie voneinander wissen, bekommt jede die Adresse und den API-Key
der anderen. AudioARR **liest** nur aus Filmarr und ändert dort nichts.

## Verbindung einrichten

1. In Filmarr den API-Key anlegen: Einstellungen → Anmeldung → API-Key.
2. In AudioARR unter Einstellungen → Verbindungen den Kasten „Filmarr“ ausfüllen:
   - **Adresse**: so erreicht AudioARR Filmarr, zum Beispiel `http://filmarr:8586` im selben
     Docker-Netz.
   - **API-Key**: der Key aus Schritt 1.
   - **Öffentliche Adresse**: so öffnest du Filmarr im Browser (zum Beispiel
     `https://requests.example.com`). Links aus AudioARR führen dorthin. Leer: die Adresse
     oben.
3. „Verbindung testen“ zeigt die Version von Filmarr. Wer nichts einträgt, merkt nichts davon:
   AudioARR arbeitet dann wie bisher.

Auf der Systemseite steht die Verbindung als Prüfung „Filmarr“. Ist Filmarr nicht erreichbar,
ist das nur ein Hinweis und kein Fehler, weil AudioARR ohne die Schwester-App läuft.

## Was die Verbindung bringt

Die [Gesamtübersicht](gesamtuebersicht.md) liest über diese Verbindung, was in Filmarr hängt,
lädt und neu ist, und zeigt es neben AudioARRs eigenen Zeilen. Sie ist aus, bis man sie unter
Einstellungen → Verbindungen einschaltet.

Auf der Seite eines Buchs steht bei den [Verfilmungen](verfilmungen.md), wo man den Film ansehen
(Jellyfin) oder anfragen (Seerr) kann. Umgekehrt zeigt Filmarr auf der Seite eines Films das
Hörbuch zum Buch. Beides gehört zu den Schaltern der beiden Apps „Verfilmungen anzeigen“ und
„Bücher zu Filmen und Serien“ (aus, bis man sie einschaltet).

Wer Filmarr nach AudioARR einrichtet (oder umgekehrt), muss KI-Zugang, Benachrichtigungswege und
Download-Dienste nicht noch einmal eintippen: [Einstellungen von Filmarr
übernehmen](einstellungen-teilen.md).

Die Vorschläge der KI können beide Welten nutzen: Filmarr schlägt Filme auch nach gehörten
Hörbüchern vor, „Für dich von der KI“ schlägt Hörbücher auch nach gesehenen Filmen vor, beides
mit eigenem Schalter und standardmäßig aus: [Vorschläge aus beiden
Welten](vorschlaege-gemeinsam.md).

## Für andere Bereiche

- Abschnitt der Einstellungen: `filmarr` (`url`, `api_key`, `public_url`; `configured()` sagt,
  ob Adresse und Key da sind, `link_url` ist die Basis für Links, ohne Schrägstrich am Ende).
  Der Abschnitt steht in `EXPOSED_SECTIONS`, der Key erscheint nur als `api_key_set`.
- Client: `audioarr.integrations.filmarr.client.FilmarrClient`, gebaut über
  `app.state.adapters.filmarr(settings)` (wirft `NotConfiguredError`, wenn Adresse oder Key
  fehlen) oder `filmarr_or_none(settings)` (liefert `None`: für Dinge, die nur etwas
  hinzufügen und ohne Filmarr still verschwinden sollen). Immer `async with` benutzen.
- `get_json(path, params)` und `get_bytes(path, params)` lesen nur Pfade unter `/api/`.
  Fehler sind `IntegrationUnavailableError` (nicht erreichbar, Zeitüberschreitung, 5xx),
  `IntegrationAuthError` (401/403: Key falsch) und `IntegrationResponseError` (alles andere,
  auch eine Weiterleitung, die nicht verfolgt wird).
- `client.link("/titles/12")` baut einen Link für den Browser aus der öffentlichen Adresse.
- Tests: `tests/integrations/fake_filmarr.py` spielt Filmarr (401 ohne Key, Status, frei
  belegbare Pfade), `FakeAdapters.fake_filmarr` reicht es durch.

## Gewählte Lösungen

- Filmarr wird nur mit dem API-Key gelesen, nicht mit einer Anmeldung als Person.
- Die Verbindung gehört in Einstellungen → Verbindungen, nicht in einen eigenen Reiter.
- Eine nicht erreichbare Schwester-App ist auf der Systemseite eine Warnung, kein Fehler.
