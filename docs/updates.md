# Update-Hinweis: AudioARR sagt, wenn eine neue Version da ist

AudioARR fragt GitHub, ob es ein neueres Release gibt als das, das gerade läuft. Gibt es eins,
steht oben in der Leiste „Update 0.14.0“, und auf der Systemseite zeigt die Karte **Updates**:

- die neue Version und seit wann es sie gibt,
- **die Zeile für den Compose-Eintrag** (`image: ghcr.io/opa3/audioarr:0.14.0`) und den Befehl
  `yams start audioarr`, jeweils mit „Kopieren“,
- **was neu ist**: die Beschreibung jedes Releases seit der laufenden Version (bis zu zehn,
  das neueste aufgeklappt), so wie sie auf GitHub steht, mit Link dorthin.

AudioARR **installiert nichts**. Die neue Version kommt wie immer über den Compose-Eintrag
([betrieb.md](betrieb.md#image-und-versionen)); die Karte nimmt nur das Suchen, Abtippen und
Nachlesen ab. Der Hinweis ist nur für Admins sichtbar.

## Einschalten

Der Hinweis ist **aus**, bis man ihn einschaltet: in AudioARR unter Einstellungen →
Verbindungen, ganz unten, den Kasten „Update-Hinweis“, **Auf neue Versionen hinweisen**
einschalten, **Verbindung testen** (nennt die neueste Version), speichern.

Ein Token ist nicht nötig: Das Repository ist öffentlich, und GitHub erlaubt ohne Anmeldung 60
Anfragen pro Stunde je Adresse (AudioARR braucht eine alle sechs Stunden).

**Nur für ein privates Repository** (etwa einen privaten Fork, dann mit angepasstem
`REPOSITORY` in `integrations/github/releases.py`): auf GitHub unter Settings → Developer
settings → **Fine-grained tokens** ein Token nur für dieses Repository anlegen, Repository
permissions **Contents: Read-only** (Metadata kommt von selbst dazu), und im Kasten eintragen.
Ein Token mit `read:packages`, wie es Docker für ein privates Image braucht, reicht dafür nicht.
Das Token liegt verschlüsselt in `/config` wie alle anderen Zugangsdaten, wird nie angezeigt
und geht nur an `api.github.com`.

## Wie oft AudioARR fragt

- Nur, solange der Hinweis eingeschaltet ist, und nur, wenn ein Admin eine Seite öffnet: ein
  Hintergrundjob läuft nicht.
- Die Antwort gilt **sechs Stunden**, eine fehlgeschlagene Abfrage **fünfzehn Minuten**.
  „Jetzt prüfen“ in der Karte fragt sofort, ebenso ein neues Token.
- Die Antwort steht nur im Arbeitsspeicher: Nach einem Neustart fragt AudioARR beim nächsten
  Seitenaufruf neu.

## Was zählt als neue Version

- Ein Release zählt, wenn es veröffentlicht ist (kein Entwurf, kein Vorab-Release) und sein Tag
  eine einfache Version ist (`v0.14.0`). Verglichen wird nach Zahlen: 0.10.0 ist neuer als 0.9.0.
- Läuft eine Version, die kein Release ist (ein Entwicklungsstand ohne Versionsnummer), vergleicht
  AudioARR nichts und sagt das auch.
- Läuft ein Stand, der neuer ist als jedes Release (ein `main`-Image), gibt es keinen Hinweis.
- Die Beschreibung eines Releases wird als Text gezeigt, nie als HTML: Überschriften, Listen,
  **fett**, `Code` und Links (nur `http` und `https`) werden erkannt, alles andere bleibt, wie es
  geschrieben steht. Sie ist auf 8000 Zeichen gekürzt. Der Link zum Release wird aus Repository
  und Version gebaut, nicht aus der Antwort übernommen.

## Wenn es nicht klappt

Die Karte nennt den Grund, darunter steht GitHubs Antwort:

| Karte sagt | Heißt | Was tun |
| --- | --- | --- |
| GitHub zeigt das Repository nicht | GitHub antwortet 404: Das Repository ist privat (und das Token fehlt oder darf es nicht lesen) oder umgezogen | bei einem privaten Repository ein Token mit „Contents: Read-only“ für genau dieses Repository eintragen |
| GitHub hat das Token abgelehnt | 401 oder 403: falsch kopiert, abgelaufen, zurückgezogen | neues Token eintragen |
| GitHub nimmt gerade keine Anfragen an | Limit erreicht (429) | warten oder Token eintragen |
| GitHub ist nicht erreichbar | Netz, DNS oder Proxy des Containers | `api.github.com` muss vom Container aus erreichbar sein |

## Schnittstelle

- `GET /api/v1/system/update[?refresh=true]` (Admin oder API-Key): `status` (`off`, `ok`,
  `needs_token`, `token_rejected`, `rate_limited`, `unreachable`, `invalid`), `current`,
  `update_available`, `latest`, `newer` (neueste zuerst, mit `version`, `name`, `notes`,
  `published_at`, `url`), `image`, `compose_line`, `service`, `checked_at`.
- Einstellungen: Abschnitt `updates` (`enabled`, aus; `github_token`, geheim). Der Test
  (`POST /api/v1/settings/updates/test`) liest die Releases mit den Werten des Formulars und
  nennt die neueste Version; er speichert nichts.
- Code: `backend/src/audioarr/core/updates/` (Suchen und Vergleichen),
  `integrations/github/releases.py` (die Abfrage), in der Oberfläche `lib/updates/` (Hinweis,
  Darstellung der Beschreibung) und `lib/system/UpdatesCard.svelte`.
- Filmarr hat denselben Hinweis, dort für sich selbst (`ghcr.io/opa3/filmarr`).
