# Job-Queue und Zeitplaner

Alles, was länger dauert oder fehlschlagen kann (suchen, Downloads überwachen, importieren,
Bibliothek einlesen), läuft als gespeicherter Job. Jobs sind Zeilen in der Tabelle `jobs` und
werden von einem Worker im selben Prozess ausgeführt. Es gibt keinen zusätzlichen Dienst.

Code: `backend/src/audioarr/jobs/`.

## Was die Queue zusichert

- **Übersteht Neustarts.** Wartende Jobs bleiben stehen. Jobs, die bei einem Absturz liefen,
  kommen zurück in die Queue. Der abgebrochene Lauf zählt als Versuch, damit ein Job, der den
  Prozess mitreißt, das nicht endlos tut.
- **Sauberes Beenden.** Beim Herunterfahren bekommen laufende Jobs fünf Sekunden Zeit. Was dann
  noch läuft, wird abgebrochen und nach dem Start erneut ausgeführt, ohne einen Versuch zu
  verbrauchen.
- **Wiederholung mit wachsendem Abstand.** Ein fehlgeschlagener Job wird erneut versucht:
  nach 30 Sekunden, dann 1 Minute, 2 Minuten und so weiter, höchstens 1 Stunde, mit etwas
  Zufall. Standard sind 3 Versuche, danach steht der Job auf `failed`.
- **Begrenzung gleichzeitiger Läufe.** Insgesamt laufen höchstens 7 Jobs gleichzeitig. Jede
  Job-Art kann eine eigene Grenze haben, zum Beispiel immer nur eine M4B-Umwandlung oder höchstens
  drei KI-Prüfungen der Bibliothek.
- **Keine doppelte Arbeit.** Mit `dedupe_key` gibt es pro Schlüssel höchstens einen wartenden
  oder laufenden Job.
- **Wiederkehrende Aufgaben** laufen in einem festen Abstand. Der Rhythmus übersteht
  Neustarts. Verpasste Läufe werden nicht nachgeholt: nach einer langen Pause läuft die Aufgabe
  einmal.
- **Fehlertexte** werden vor dem Speichern maskiert, bekannte Zugangsdaten stehen nie darin.

## Einen Job anlegen

Handler werden beim Zusammenbauen der Anwendung registriert (`main.py`), **bevor** der Worker
startet. Ein wartender Job, dessen Art der Worker nicht kennt, wird als fehlgeschlagen markiert.

```python
from datetime import timedelta
from audioarr.jobs import JobContext, JobResult, PermanentJobError, RetryLater

async def search_wish(context: JobContext) -> JobResult:
    wish_id = context.payload["wish_id"]
    ...
    return {"releases": 12}          # wird am Job gespeichert

registry.register("search.wish", search_wish, max_attempts=5)
registry.register("m4b.convert", convert, concurrency=1, timeout=timedelta(hours=3))
registry.add_recurring("search.missing", "search.missing", every=timedelta(hours=6))
```

Einreihen:

```python
jobs: JobQueue = app.state.jobs

await jobs.enqueue("search.wish", {"wish_id": 7}, dedupe_key="search.wish:7")
await jobs.enqueue("download.watch", {"download_id": 3}, delay=timedelta(minutes=1))

# Zusammen mit einer eigenen Änderung: Der Job existiert genau dann, wenn der Wunsch
# gespeichert wurde.
async with session_factory() as session:
    session.add(wish)
    await session.flush()
    await jobs.enqueue("search.wish", {"wish_id": wish.id}, session=session)
    await session.commit()
```

Im Handler:

| Ergebnis | Wirkung |
| --- | --- |
| Rückgabe (Dictionary oder `None`) | Job ist `succeeded`, das Ergebnis wird gespeichert |
| `raise RetryLater(timedelta(minutes=1))` | Noch nicht fertig (zum Beispiel Download läuft noch). Neuer Lauf nach der Wartezeit, verbraucht keinen Versuch |
| `raise PermanentJobError("...")` | Wiederholen hilft nicht (zum Beispiel abgelehnter API-Key). Sofort `failed` |
| jede andere Ausnahme | Neuer Versuch mit wachsendem Abstand, nach dem letzten Versuch `failed` |

Regeln für Handler:

- Ein Handler muss **wiederholbar** sein: Er kann nach einem Abbruch noch einmal von vorn
  laufen und darf dann nichts doppelt anlegen.
- Die Nutzdaten (`payload`) sind JSON und enthalten nur Kennungen, **nie Zugangsdaten**.
- Abhängigkeiten (Sitzungen, Adapter, Einstellungen) bekommt ein Handler beim Registrieren
  mitgegeben, zum Beispiel als Methode eines Objekts.

## Verwalten

`JobQueue` bietet `get`, `list`, `cancel` (wartend oder laufend), `cancel_queued(dedupe_key)`
(nur den wartenden Job mit diesem Schlüssel, ein laufender läuft weiter; auch in der Transaktion
des Aufrufers, etwa für „Rückgängig“ einer Anfrage), `retry` (fehlgeschlagene oder abgebrochene
Jobs erneut einreihen) und `purge`. Beendete Jobs werden nach 30 Tagen automatisch
gelöscht (`jobs.purge`, läuft täglich). Ebenfalls täglich sichert `system.backup` Datenbank und
Schlüssel ([betrieb.md](betrieb.md)).

Die Tabelle `job_schedules` hält pro wiederkehrender Aufgabe den nächsten Lauf. Dort lässt sich
eine Aufgabe abschalten (`enabled`) oder ihr Abstand ändern (`interval_override_seconds`).
Die Systemseite zeigt Aufgaben und wiederkehrende Aufgaben, schaltet sie ab und an und stößt sie
von Hand an ([betrieb.md](betrieb.md#systemseite)).

## Tests

Tests steuern die Zeit selbst: `JobQueue(..., clock=...)` nimmt eine eigene Uhr, und
`await worker.run_until_idle()` führt alles aus, was gerade fällig ist. Beispiele stehen in
`backend/tests/test_jobs.py`.
