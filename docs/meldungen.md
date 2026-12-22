# Probleme melden (AP-174)

Wie die Meldungen in Seerr: Wer ein Buch aus der Bibliothek hört und ein Problem findet, meldet
es. Daraus wird eine kleine Unterhaltung mit den Admins, und ein Admin kann direkt aus der
Meldung **neu suchen**.

## Melden

- Auf der Seite einer verfügbaren Anfrage steht **„Problem melden“**. Gründe zur Auswahl:
  kaputte Datei, Kapitel fehlen oder sind falsch, schlechte Qualität, falsches Buch, falsche
  Sprache, Sonstiges. Dazu ein freier Text (bis 4000 Zeichen, freiwillig).
- Gibt es zu dem Buch schon offene Meldungen, stehen sie über dem Knopf („Schon gemeldet: …“),
  damit niemand doppelt meldet.
- Die Meldung merkt sich den Ordner in der Bibliothek, die Anfrage (nur die eigene, bei Admins
  jede) und den Titel. Der Titel bleibt lesbar, auch wenn das Buch später verschwindet.
- Admins hören über ihre Kanäle davon (`report.created`, Schalter „Entscheidung nötig“),
  Nachrichten der meldenden Person kommen als `report.commented` (Schalter „Alltägliches“). Der
  Link führt auf `/reports/{id}`.

## Ansehen und antworten

- Admins: **`/reports`** mit allen Meldungen, Filter offen, erledigt, alle und „Nur meine“.
  Eine Meldung unter `/reports/{id}`.
- Alle anderen: **`/app/reports`** mit den eigenen Meldungen, eine unter `/app/reports/{id}`.
  Fremde Meldungen antworten 404.
- Beide schreiben in der Meldung hin und her. Die meldende Person und Admins können sie
  **erledigen** (auf Wunsch mit einer letzten Nachricht) und **wieder öffnen**.
- In der Request-App sieht, wer kein Admin ist, nie den Namen eines Admins: Nachrichten von
  Admins stehen dort unter „Ein Admin“, und „Erledigt …“ nennt keinen Namen
  (`speakerOf` in `lib/reports/labels.ts`). Admins sehen die Namen weiter, im Admin-Bereich
  wie in der Request-App. Die API liefert die Namen weiterhin mit.
- Die meldende Person bekommt eine Nachricht (AP-192, Anlass „Antwort auf eine
  Problem-Meldung“), wenn ein Admin antwortet (`report.replied`) und wenn ein anderer die
  Meldung erledigt (`report.resolved`). Empfänger stehen in `data.logins`, der Text der Antwort in
  `data.reply`; der Link führt auf `/app/reports/{id}`. Eine neue Antwort ersetzt auf dem Gerät
  die vorige Nachricht zur selben Meldung.
- Live-Aktualisierung: Admins sehen jede Änderung sofort. Andere bekommen über `/api/v1/events`
  nur Ereignisse, die sie in `data.logins` nennen, und laden dann neu.

## Neu suchen

Nur Admins, nur solange das Buch in der Bibliothek ist:

1. Das Release, aus dem der Ordner kam (Ordner → Import → Download → Release), kommt auf die
   **Sperrliste**, mit dem Grund „Problem gemeldet: …“. Ordner, die AudioARR nicht selbst
   geladen hat, haben kein Release; dann wird nur gesucht.
2. Ein **Ersatz-Wunsch** sucht ein anderes Release und legt es an die Stelle des alten Ordners,
   wie ein Upgrade ([wuensche.md](wuensche.md)). Anders als ein Upgrade muss der Ersatz nicht
   besser sein: Auch ein Ordner, der das Profil erfüllt, wird ersetzt, und die Suche lehnt
   gleich gute Treffer nicht ab. Wie ein Upgrade wird er höchstens einmal pro Woche gesucht,
   der erste Lauf startet sofort.
3. Die meldende Person folgt dem Ersatz („Benachrichtige mich“) und hört, wenn er da ist; der
   Link der Nachricht führt sie auf ihre Meldung.
4. In der Unterhaltung steht ein Eintrag von AudioARR, im Verlauf `report.search_again`.

Gibt es für das Buch schon einen offenen Wunsch (z. B. ein Upgrade), lehnt AudioARR mit 409 ab.

## Rechte

Seit AP-180 ([portal.md](portal.md)) regeln zwei Rechte die Meldungen, Admins dürfen alles:

- **„Probleme melden“** (`report_issues`): Meldungen anlegen. Die Rollen Freigeber,
  Vertrauter Nutzer und Nutzer haben es, Gast nicht. Ohne das Recht fehlt der Knopf, die
  offenen Meldungen zum Buch bleiben sichtbar.
- **„Probleme verwalten“** (`manage_issues`): alle Meldungen sehen (`/reports` im
  Admin-Bereich), als Team antworten und neu suchen. Die Rolle Freigeber hat es.

Die eigenen Meldungen ansehen, antworten, erledigen und wieder öffnen darf jede angemeldete
Person, auch ohne „Probleme melden“. Wo oben „Admins“ steht, gilt das für alle mit
„Probleme verwalten“.

## API

| Aufruf | Wer | Was |
| --- | --- | --- |
| `POST /api/v1/reports` | `report_issues` | `book_id`, `wish_id` (freiwillig), `reason`, `text`; 404 ohne Buch |
| `GET /api/v1/reports` | alle | Neueste Änderung zuerst. Filter `status`, `book_id`, `mine`, `limit`. Ohne `manage_issues` nur eigene |
| `GET /api/v1/reports/counts` | alle | `open` und `resolved` |
| `GET /api/v1/reports/{id}` | alle | mit `messages` |
| `POST /api/v1/reports/{id}/messages` | alle | `text` |
| `POST /api/v1/reports/{id}/resolve` | alle | `text` als letzte Nachricht, freiwillig |
| `POST /api/v1/reports/{id}/reopen` | alle | |
| `POST /api/v1/reports/{id}/search-again` | `manage_issues` | 409, wenn es nicht geht (Grund im `detail`) |

„Alle“ heißt: angemeldet, und nur die eigenen Meldungen, außer mit `manage_issues`.

## Daten

Tabellen `problem_reports` und `problem_report_messages`, siehe [datenmodell.md](datenmodell.md).
Code: `core/reports.py`, `api/v1/reports.py`, Oberfläche in `frontend/src/lib/reports/`.
