# Gesamtübersicht: AudioARR und Filmarr auf einer Seite

Die Gesamtübersicht zeigt in drei Spalten, was in **beiden** Apps gerade wichtig ist:

| Spalte | Was darin steht | Reihenfolge |
| --- | --- | --- |
| **Hängt** | Was auf eine Entscheidung oder einen Eingriff wartet: in AudioARR Wünsche, die auf Freigabe oder einen Eingriff warten, fehlgeschlagene Wünsche, offene gemeldete Probleme und [ausgefallene Dienste](benachrichtigungen.md#ausfall-der-dienste), in Filmarr die offenen Eingriffe | was am längsten wartet, zuerst |
| **Lädt** | Was gerade gesucht, geladen, importiert oder umgewandelt wird und nicht hängt, mit Fortschrittsbalken | wer am weitesten ist, zuerst |
| **Neu** | Was in den letzten Tagen dazukam: Bücher, die in der Bibliothek stehen, Filme und Serien, die in Jellyfin angekommen sind | das Neueste zuerst |

Jede Zeile sagt, was es ist (Buch, Film, Serie), wie es heißt, in einem Satz warum es hängt,
aus welcher App es kommt und seit wann. Ein Klick führt in die App, aus der die Zeile kommt:
eine Zeile von Filmarr öffnet Filmarr in einem neuen Tab. Pro Spalte stehen höchstens zwölf
Zeilen; darunter steht, wie viele weitere es gibt.

Die Seite gibt es in **beiden** Apps und zeigt dasselbe. Sie ist **aus**, solange man sie nicht
einschaltet, und nur für Admins. Das Gegenstück in Filmarr steht in
[dessen Anleitung](https://github.com/Opa3/Filmarr/blob/main/docs/gesamtuebersicht.md).

## Einschalten

1. Beide Apps kennen einander: in AudioARR unter Einstellungen → Verbindungen den Kasten
   „Filmarr“ ausfüllen ([filmarr.md](filmarr.md)), in Filmarr den Kasten „AudioARR“. Jede App
   braucht den API-Key der anderen.
2. Unter Einstellungen → Verbindungen, ganz unten, den Kasten „Gesamtübersicht“: **Gesamtübersicht
   anzeigen** einschalten und speichern. Der Eintrag „Gesamtübersicht“ erscheint sofort in der
   Seitenleiste, ohne die Seite neu zu laden.
3. **Neu: Tage** legt fest, wie weit „Neu“ zurückreicht (7, erlaubt 1 bis 60).

Der Schalter gilt für die App, in der er steht: In AudioARR eingeschaltet heißt nicht, dass die
Seite auch in Filmarr da ist. Das Lesen des Feeds (unten) hängt nicht vom Schalter ab: AudioARR
beantwortet Filmarr auch dann, wenn die eigene Seite aus ist.

Fehlt Filmarr (nicht eingerichtet, nicht erreichbar, falscher Key, zu alte Version), zeigt die
Seite trotzdem AudioARRs Teil und darüber einen Hinweis, was fehlt und was zu tun ist. Bei
einer Version von Filmarr, die den Feed noch nicht kennt, steht dort „kennt die Gesamtübersicht
noch nicht“.

## Der Feed zwischen den Apps

Beide Apps beantworten `GET /api/v1/dashboard/feed?lang=de|en&days=N`, wie alle Routen nur für
Admins und mit dem API-Key (`X-Api-Key`). `lang` ist die Sprache der Sätze in `text`, `days` die
Länge von „Neu“. Die Seite liest den Feed der anderen App bei jedem Aufruf, mit acht Sekunden
Geduld (drei bis zum Verbindungsaufbau); die Seite fragt jede Minute neu.

```json
{
  "app": "audioarr",
  "version": "0.18.0",
  "stuck": { "total": 3, "items": [ … ] },
  "loading": { "total": 1, "items": [ … ] },
  "recent": { "total": 12, "items": [ … ] }
}
```

Ein Eintrag (`FeedItem`):

| Feld | Inhalt |
| --- | --- |
| `id` | eindeutig in der Spalte, etwa `wish:12` oder `service:prowlarr` |
| `media` | `book`, `movie`, `series` oder `null` (ein Dienst) |
| `kind` | Code, den die Seite mit einem kurzen Wort beschriftet: `approval`, `attention`, `failed`, `report`, `service` (hängt), `pending`, `searching`, `downloading`, `importing`, `converting` (lädt), `added` (neu) in AudioARR; `approval`, `import_blocked`, `download_failed`, `stalled`, `not_found`, `request_failed`, `not_in_jellyfin`, `subtitles_missing`, `service`, `downloading`, `importing`, `available` in Filmarr. Ein unbekannter Code erscheint, wie er ist. |
| `title`, `subtitle` | Name; Autoren eines Buchs (höchstens zwei, dann „u. a.“) oder Jahr eines Films |
| `text` | ein Satz in der gewünschten Sprache, oder `null` |
| `progress` | 0 bis 1, solange es lädt |
| `at` | seit wann es wartet oder lädt, wann es ankam (AudioARR: bei einem Wunsch, der importiert oder umgewandelt wird, die letzte Änderung) |
| `path` | wo es in der App steht, mit genau einem Schrägstrich am Anfang (`/wishes/12`); die Seite hängt die Adresse der App davor, ein anderer Anfang (`//host`, `\`) wird als ungültig abgelehnt |

Ein neues Feld bekommt immer einen Vorgabewert, damit eine ältere Version der anderen App den
Feed weiter versteht.

Der Feed der anderen App wird gelesen, nicht blind geglaubt: Texte werden gekürzt (Titel 300,
Satz 600, `id` und `kind` 120 Zeichen), `progress` liegt zwischen 0 und 1, eine Zeit ohne Zone
gilt als UTC, eine Zeit vor 1970 oder ab 2100 macht den Feed ungültig; eine Spalte darf höchstens
100 Einträge haben. Eine `id`, die zweimal vorkommt, zählt einmal. Das Ganze darf zehn Sekunden
dauern. Kommt etwas, das sich nicht lesen oder zusammenlegen lässt, zeigt die Seite AudioARRs
eigenen Teil und den Zustand `invalid`, nie einen Fehler.

Die Seite selbst ist `GET /api/v1/dashboard?lang=…`: der eigene Feed und der der anderen App,
zusammengelegt (`enabled`, `new_days`, die drei Spalten mit `total` und `items`, `other` mit dem
Stand der anderen App: `ok`, `not_set_up`, `unreachable`, `refused`, `outdated`, `invalid`).
Ist die Seite aus, ist die Antwort leer und fragt die andere App nicht.

### Woher AudioARR die Zeilen nimmt

- **Hängt:** Wünsche (ohne die Bände einer Serie) im Zustand „Wartet auf Freigabe“ (`approval`,
  seit der Anfrage), „Eingriff nötig“ (`attention`) und „Fehlgeschlagen“ (`failed`), beide seit
  der letzten Änderung, mit dem Grund des Wunsches als Satz (auf 300 Zeichen gekürzt), dazu
  offene Meldungen zu einem Buch (`report`, Link auf `/reports/<id>`).
- **Lädt:** Wünsche im Zustand Wartet, Sucht, Lädt, Wird importiert oder Wird umgewandelt, nach
  Zustand und Fortschritt sortiert. Bei einer Serie ist der Fortschritt der Anteil der Bände, die
  da sind („2 von 5 Bänden sind da.“); ein Import steht auf 100 %.
- **Neu:** Bücher in der Bibliothek (`LibraryItem` mit zugeordnetem Buch, nicht „fehlt“), die in
  den letzten `new_days` Tagen dazukamen, jedes Buch einmal; der Link öffnet die Bibliothek mit
  dem Titel als Suche.

## Für andere Bereiche

- Abschnitt der Einstellungen `dashboard`: `enabled` (aus), `new_days` (7, 1 bis 60). Er steht
  in `EXPOSED_SECTIONS` und braucht keine Migration.
- Backend: `audioarr/core/dashboard/feed.py` (Modelle des Feeds, `build_feed`),
  `audioarr/core/dashboard/merge.py` (die Seite), `audioarr/api/v1/dashboard.py`. Die Verbindung
  zu Filmarr kommt aus `app.state.adapters.filmarr_or_none(settings.filmarr, timeout=…)`
  ([filmarr.md](filmarr.md)). Neue Arten von Zeilen kommen in `build_feed`; ihr `kind` braucht
  dann einen Text `dashboard.kind.<code>` in `frontend/src/lib/i18n/messages/dashboard.de.ts`
  und `.en.ts` (und einen Eintrag in `knownKinds`, `frontend/src/lib/dashboard/kinds.ts`).
- Oberfläche: `frontend/src/routes/dashboard/+page.svelte`, die Zeile in
  `frontend/src/lib/dashboard/ItemRow.svelte`. Der Eintrag in der Seitenleiste hat `shown`
  ([oberflaeche.md](oberflaeche.md#rahmen-des-admin-bereichs)): er erscheint nur, solange der
  Schalter an ist (`frontend/src/lib/dashboard/switch.svelte.ts`). Das Formular des Schalters ist
  ein gewöhnlicher Abschnitt (`SectionForm`) mit `onsaved`, damit der Eintrag sofort folgt.
- Tests: `backend/tests/api/test_dashboard_api.py` (der Feed, das Zusammenlegen, die Seite mit
  einem gespielten Filmarr, jeder Zustand der anderen App), im Frontend `lib/dashboard/*.spec.ts`
  und `lib/admin/pages.spec.ts`.

## Gewählte Regeln

Vorgabe war „auf beiden einschaltbar, Standard aus“. Dazu gewählt:

- Die Seite ist nur für Admins (nicht für Rollen mit einzelnen Rechten und nicht für die
  Request-App): Sie zeigt auch Einzelheiten der anderen App.
- „Neu“ sind die letzten 7 Tage, einstellbar von 1 bis 60.
- Ist die andere App weg, zeigt die Seite den eigenen Teil und einen Hinweis, statt zu scheitern.
- Beide Apps liefern höchstens 10 Zeilen je Spalte im Feed, die Seite zeigt 12 je Spalte.
- Der Feed ist ein eigener Weg zwischen den Apps und kein Umweg über Hermes oder die Webhooks;
  jede App hat ihre eigene Seite statt einer dritten, gemeinsamen App.
- Die Sätze eines Eintrags schreibt die App, aus der er kommt, in der Sprache der Seite.

## Für den Probebetrieb offen

- Die Gründe eines Wunsches (`status_message`) speichert AudioARR auf Deutsch. In der
  englischen Oberfläche stehen sie deshalb als gespeichert dort; die festen Sätze („wartet auf
  deine Freigabe“) sind zweisprachig.
- Beim ersten Einlesen einer schon bestehenden Bibliothek zählt jedes Buch als neu (so lange wie
  „Neu: Tage“ reicht); danach nur, was dazukommt. Auch ein Buch, das bei einem Upgrade einen
  neuen Ordner bekommt, steht wieder in „Neu“.
- Die Antwort der anderen App wird ganz gelesen, bevor sie geprüft wird; eine Obergrenze für ihre
  Größe in Bytes gibt es nicht (nur für Einträge und Texte danach).
- Ob das laufende Filmarr die Version hat, die den Feed kennt (ältere antworten 404 und werden als
  „zu alt“ gemeldet).
- Wie lange der Feed bei einer großen Bibliothek braucht, und ob die Seitenleiste mit dem
  zusätzlichen Eintrag auf dem Handy noch gut zu schieben ist.
