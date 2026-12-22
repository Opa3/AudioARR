# Vorschläge aus beiden Welten

Wer gern Hörbücher hört, mag oft auch die passenden Filme, und umgekehrt. Damit die KI das
nutzt, kann jede der beiden Apps der anderen sagen, **was eine Person zuletzt gesehen oder
gehört hat**. Filmarr schlägt dann Filme und Serien auch nach den Hörbüchern vor, AudioARR
schlägt Hörbücher auch nach den Filmen und Serien vor. Es geht in beide Richtungen, jede Seite
hat ihren **eigenen Schalter**, und beide sind **aus**, bis du sie einschaltest.

## Was daraus wird

- **In Filmarr** (Seite „Vorschläge“, [ki.md](ki.md)): Die KI bekommt zusätzlich die Hörbücher,
  die die Person in AudioARR gehört oder angefragt hat (die neuesten 40, mit Autor und wie weit
  sie kam). Sie soll sie als Hinweis auf Geschichten, Genres und Stimmung lesen und Filme oder
  Serien vorschlagen, die daraus folgen: eine Verfilmung, dieselbe Welt, dieselbe Stimmung. Ein
  Hörbuch schlägt sie nie vor. Unter den Vorschlägen steht, wie viele Hörbücher sie gesehen hat.
- **In AudioARR** („Für dich von der KI“ auf der Entdecken-Seite): Die KI bekommt zusätzlich die
  Filme und Serien, die die Person in Jellyfin gesehen hat, und liest sie als Hinweis auf
  Geschmack und Stimmung.
- Reicht der eigene Verlauf noch nicht (jemand hat noch nichts gesehen, aber viel gehört), sind
  die Hörbücher in Filmarr genug, um loszulegen. In AudioARR braucht es weiter etwas Gehörtes
  oder Angefragtes: Die Vorschläge werden dort im Hintergrund vorbereitet, und AudioARR soll dafür
  nicht jede Stunde bei Filmarr nachfragen.

## Einschalten

Der Schalter sitzt dort, **wo die Vorschläge entstehen**:

| App      | Wo                                              | Schalter                                                  |
| -------- | ----------------------------------------------- | --------------------------------------------------------- |
| Filmarr  | Einstellungen → Verbindungen, Kasten „AudioARR“ | „Gehörte Hörbücher in die Vorschläge einbeziehen“         |
| AudioARR | Einstellungen → Verbindungen, Kasten „Filmarr“  | „Gesehene Filme und Serien in die Vorschläge einbeziehen“ |

Voraussetzung ist, dass beide Apps einander kennen (Adresse und API-Key der anderen App im Kasten,
wie für die [Gesamtübersicht](gesamtuebersicht.md)). Die andere App muss nichts einschalten: Sie
gibt die Liste einer Person heraus, wenn sie danach gefragt wird, aber nur an den API-Key der
anderen App und nie an einen Browser. Auch ein älterer Stand der anderen App ist kein Fehler: Die
Vorschläge laufen dann wie bisher.

## Wer ist die Person?

Die Apps kennen einander über den **Login**. Beide melden sich über denselben Keycloak an, also
heißt dieselbe Person in beiden gleich.

- **In Filmarr** muss die Person unter Einstellungen → Personen ihren **Login** als Konto
  eingetragen haben ([personen.md](personen.md)), neben ihrem Konto in Jellyfin. Wer nur ein Konto
  in Jellyfin hat und nichts weiter, bekommt Vorschläge ohne Hörbücher. Für „alle zusammen“ gibt es
  nie Hörbücher: Das wäre der Geschmack von niemandem.
- **In AudioARR** ist der Login der Name, mit dem sich die Person angemeldet hat. Filmarr kennt sie
  nur, wenn dort ein Mensch mit genau diesem Login eingetragen ist (Groß- und Kleinschreibung
  egal). Sonst bleibt die Liste leer und die Vorschläge laufen ohne.

## Was die KI sieht

Nur Titel, nie Namen: Titel, Jahr oder Autor, wie weit die Person kam (`finished`, `heard 40 %`,
`N episodes seen`) und der Tag zuletzt. Weder der Login noch ein Konto noch ein Name der Person
geht an die KI; die Titel stehen in einem eigenen Datenblock, den die KI nur als Material liest
(wie der Verlauf, [ki.md](ki.md#leitplanken)). Ohne den Schalter fragt die App die andere gar
nicht erst.

## Grenzen

- Es sind Vorschläge. Was daraus wird, entscheidet wie bisher die Person mit einem Klick.
- Die Liste ist auf die neuesten 40 Titel gekürzt, damit die Anfrage klein bleibt.
- Antwortet die andere App nicht (nicht erreichbar, falscher Key, ein älterer Stand ohne diese
  Funktion, eine Antwort, die nicht dem Vertrag entspricht), läuft die Vorschlagsrunde ohne ihre
  Titel. Ein Fehler wird nur ins Protokoll geschrieben.
- Noch nicht gegen echte Dienste ausprobiert.

## API

`GET /api/v1/companion/taste?login=<Login>&limit=<n>` (n bis 100, Standard 40). Nur mit dem
**API-Key** (eine Browser-Sitzung bekommt 403, ohne Anmeldung 401). Antwort:

```json
{
  "app": "filmarr",
  "version": "0.5.0",
  "person": "found",
  "items": [
    {
      "kind": "series",
      "title": "Dark",
      "year": 2017,
      "creator": null,
      "state": "4 episodes seen, 3 finished",
      "at": "2026-12-14T19:00:00Z"
    }
  ]
}
```

- `person` ist `found` oder `unknown` (der Login gehört niemandem: leere Liste, kein Fehler).
- `kind`: `movie`, `series` oder `audiobook`; `creator` nennt bei Hörbüchern die Autoren.
- Die Liste ist nach `at` absteigend sortiert, das Neueste zuerst. AudioARR liefert Hörbücher in
  beiden Sprachen, jedes Buch einmal (Gehörtes vor Angefragtem), Filmarr Filme und Serien aus den
  Wiedergaben der Jellyfin-Konten der Person.

Im Code, **Filmarr**: `core/companion/taste.py` (Modelle, `offer`, `lines`), `api/v1/companion.py`
(die Route), `jobs/handlers/suggestions.py` (`audiobooks_of`, holt die Hörbücher für den Lauf) und
`core/ai/suggestions.py` (`suggest(..., audiobooks=...)`). Tests: `tests/ai/test_suggestions.py`
(Abschnitt „audiobooks of AudioARR“).

Im Code, **AudioARR**: `core/companion/taste.py` (Modelle, `offer`, `lines`, `films_of`),
`api/v1/companion.py` (die Route), `core/ai/recommendations.py` (`recommend(..., films=...)`,
Block `films_watched`) und `jobs/ai.py`. Tests: `tests/portal/test_discover_ai.py` (Abschnitt
„films and series of Filmarr“).

## Gewählte Lösungen

- Der Schalter sitzt bei der App, die die Vorschläge macht, nicht bei der, die die Liste gibt:
  Zwei Schalter pro Richtung wären verwirrend, und die Liste verlässt die App ohnehin nur an den
  API-Key, der schon alles lesen darf.
- Der Login ist der Schlüssel, nicht die E-Mail-Adresse: Beide Apps kennen ihn aus Keycloak, und
  Filmarr hat ihn ohnehin als Konto einer Person.
- Mehrere Logins einer Person: Filmarr fragt der Reihe nach, bis AudioARR einen kennt.
- Gemeinsame Vorschläge („alle zusammen“) bleiben bei den eigenen Titeln.
