# Statistik (UP-22)

Die Seite **Statistik** (nur Admins) zeigt, was in der Bibliothek steckt, wie voll die Platten
sind, wer was angefragt hat, was geladen wurde und was in Audiobookshelf am meisten gehört wird.
Sie hat drei Reiter: **Übersicht** (`/stats`), **Personen** (`/stats/people`) und **Technik**
(`/stats/tech`). Fast alles wird beim Aufruf gelesen. Nur für den Verlauf von Upload, Download
und Speicher hält AudioARR eigene Tageswerte fest (Migration 0047).

Code: `backend/src/audioarr/core/stats/`, API `backend/src/audioarr/api/v1/stats.py`,
Oberfläche `frontend/src/routes/stats/` und `frontend/src/lib/stats/`.

## Übersicht

| Abschnitt | Inhalt | Quelle |
| --- | --- | --- |
| Kacheln | Bücher, Gesamtdauer, Größe der Hörbücher (mit ihrem Anteil an der Festplatte der Bibliothek und dem freien Platz), Hörzeit in Audiobookshelf, Anfragen, verfügbar gewordene Anfragen, fertige Downloads, durchschnittliche Ratio | alles unten |
| Speicher und Bibliothek (AP-220) | Belegung und freier Platz der Datenträger von Bibliothek und Download-Ordner; von AudioARR angelegt gegen vorhandenen Bestand; noch nicht zugeordnete Ordner; nach Format und Sprache; die zehn größten Bücher | `library_items`, Dateisystem |
| Anfragen (AP-221) | Offen, wartet auf Freigabe, verfügbar, gescheitert, abgebrochen oder abgelehnt; Anfragen pro Person; neue Anfragen pro Monat; neu in der Bibliothek pro Monat; Stand der Importe | `wishes`, `users`, `import_jobs` |
| Downloads (AP-221) | Geladene und (geschätzt) hochgeladene Datenmenge, Seed-Zeit, Downloads nach Indexer und pro Monat | `downloads`, `releases` |
| Hören in Audiobookshelf (AP-222) | Hörzeit pro Konto (mit verknüpftem AudioARR-Login), meistgehörte Autoren, Bücher und Sprecher, Hörstunden pro Monat | Audiobookshelf |

Regeln beim Zählen:

- **Bibliothek:** Ordner, die beim letzten Einlesen fehlten (`is_missing`), zählen nicht. Größe,
  Dauer, Format und Sprache kommen aus dem Einlesen des Bestands. Wurde der Bestand noch nie
  eingelesen, sagt die Seite das: Dann stehen nur die Ordner drin, die AudioARR selbst angelegt
  hat.
- **Datenträger:** gemessen wie `df` an den Ordnern, wie AudioARR sie sieht (Bibliotheksordner,
  Download-Ordner von qBittorrent und die lokale Seite der Pfadzuordnungen). Ordner auf
  demselben Dateisystem (Hardlinks!) erscheinen als ein Eintrag „Bibliothek + Downloads“. Ein
  Download-Ordner unterhalb eines anderen wird nicht eigens gemessen. Über 85 % belegt ist
  „Fast voll“, über 95 % „Voll“.
- **Anfragen:** Eine Serie zählt einmal, nicht pro Band (nur oberste Wünsche). Wünsche ohne
  Login hat AudioARR selbst angelegt (Überwachung von Serien und Autoren). Monate sind
  Kalendermonate in UTC, die letzten zwölf mit dem laufenden.
- **„Neu in der Bibliothek pro Monat“** zählt fertige Importe nach ihrem Ende. Wann ein Wunsch
  erfüllt wurde, steht in `wishes.fulfilled_at` (beim Import, wenn das Buch schon in der
  Bibliothek gefunden wird, und für eine Serie mit ihrem letzten Band); ältere Wünsche haben
  dort nichts.
- **Downloads:** „Geladen“ ist die Größe der fertigen Downloads. „Hochgeladen“ ist geschätzt:
  Ratio mal Größe, so wie qBittorrent die Ratio zuletzt gemeldet hat. Downloads ohne bekanntes
  Release stehen unter „Unbekannt oder von Hand“. Gemessene Werte pro Tag stehen unter
  [Technik](#upload-und-download).

## Personen

**Platz pro Person:** wie viele Hörbücher jemand angefragt hat, wie viel Platz sie belegen und
wie viele davon nie gehört wurden.

- Zu einer Person zählt, was sie angefragt hat (Einzelwunsch oder Serie) und jeder Einzelwunsch,
  den sie mitverfolgt. Das sind dieselben Personen wie bei den Tags in Audiobookshelf. Haben zwei
  dasselbe Buch angefragt, zählt es bei beiden, die Summe kann also größer sein als die
  Bibliothek.
- **Nie gehört** heißt: Kein Konto in Audiobookshelf hat je reingehört, auch nicht das einer
  anderen Person. Bücher, die Audiobookshelf noch nicht kennt, zählen nicht mit.
- Ohne Audiobookshelf oder wenn es nicht antwortet, stehen nur Anzahl und Größe da. War ein
  einzelnes Konto nicht lesbar, sagt die Seite das.

## Technik

### Upload und Download

Geladene und hochgeladene Datenmenge und die Ratio daraus, für 30 Tage, 12 Wochen (ab Montag)
oder 12 Monate, dazu nach Client und Kategorie und nach Indexer. Tage zählen in UTC.

- Der Download-Abruf (jede Minute) liest, was qBittorrent und SABnzbd pro Download als Summe
  melden, und schreibt den Zuwachs auf den laufenden Tag (`transfer_days`).
- Gezählt wird **nur, was AudioARR selbst gestartet hat**. Was sonst im Client liegt, auch von
  anderen Anwendungen, zählt nicht, und nichts wird doppelt gezählt.
- Gezählt wird **ab dem Update**. Bei Downloads von vorher ist der erste Stand nur der
  Ausgangspunkt.
- Meldet ein Client weniger als vorher (SABnzbd zwischen Warteschlange und Verlauf), geht die
  Zählung erst oberhalb des höchsten Stands weiter.
- Entfernt jemand einen Torrent, fehlt nur, was er seit dem letzten Abruf noch bewegt hat.

### Indexer-Qualität

Pro Indexer: Downloads, Anteil erfolgreich, gescheitert, typische Dauer und Größe.

- **Erfolgreich** heißt vollständig geladen und danach nicht gesperrt. **Gescheitert** ist, was
  gesperrt wurde (kaputt, falsch) oder mit Fehler liegen blieb oder verschwand.
- Laufende und von Hand abgebrochene Downloads zählen nicht zum Anteil.
- **Typische Dauer** ist der Median vom Start bis fertig geladen.

### Speicher-Verlauf

Belegter Platz der letzten 30 Tage je Dateisystem, das Wachstum pro Woche und wann es voll ist.

- Der Job `stats.disks` misst beim Start und alle sechs Stunden. Pro Tag bleibt der letzte Wert
  (`disk_days`).
- Das Wachstum ist die Steigung einer Ausgleichsgeraden durch die Tageswerte, damit ein
  einzelner großer Download nicht allein entscheidet. Voll in: freier Platz durch Wachstum pro
  Tag, ab mehr als einem Jahr nur noch „in über einem Jahr“.
- Eine Vorhersage gibt es ab drei Tagen Abstand zwischen erstem und letztem Wert. Ändert sich
  die Größe des Datenträgers (um mehr als ein Prozent), beginnt der Verlauf neu.

## Hören in Audiobookshelf

AudioARR fragt Audiobookshelf mit dem Admin-Token aus den Verbindungseinstellungen:

- `GET /api/users`: alle Konten.
- `GET /api/users/{id}/listening-stats` für jedes Konto: Hörzeit gesamt, pro Tag und pro Buch
  mit Titel, Autoren und Sprechern. Audiobookshelf rechnet das aus allen Hörsitzungen des Kontos
  (geprüft im Quelltext von Audiobookshelf 2.38.0, `ApiRouter.getUserListeningStatsHelpers`).

Die Antwort enthält auch die letzten Sitzungen mit Gerät und IP-Adresse. Der Adapter liest sie
nicht.

- Die Antworten bleiben **zehn Minuten** im Speicher, „Neu laden“ fragt sofort neu. Antwortet
  Audiobookshelf nicht, versucht es die Seite frühestens nach einer Minute wieder.
- **Bestenlisten zählen nur Hörbücher.** Podcasts haben in Audiobookshelf keine Autorenliste
  und fallen dort heraus. Gesamtzeit und Monate nehmen die Summen von Audiobookshelf, Podcasts
  eingeschlossen, damit sie zu dem passen, was Audiobookshelf selbst zeigt.
- Tage zählen in der Zeitzone des Audiobookshelf-Servers.
- Konten ohne Hörzeit erscheinen nicht. Ein Konto, dessen Hörzeit nicht lesbar war, fehlt; die
  Seite sagt, wie viele das sind.
- Der AudioARR-Login neben einem Konto kommt aus der Verknüpfung der Konten
  ([portal.md](portal.md#audiobookshelf-konten-ap-173)). Ein Buch der Bestenliste ist mit dem
  Katalog verbunden, wenn ein Bibliothekseintrag dieselbe Kennung in Audiobookshelf hat.
- Ohne Audiobookshelf oder wenn es nicht antwortet, fehlt nur dieser Abschnitt; die Seite nennt
  den Grund und verlinkt die Verbindungen.

## API

Alle Routen nur für Admins, sie zeigen Logins.

| Aufruf | Antwort |
| --- | --- |
| `GET /api/v1/stats` | `library`, `disks`, `requests`, `downloads` (je Indexer auch `succeeded`, `failed`, `success_rate`, `median_seconds`), `imports`, `transfers`, `storage`, `generated_at` |
| `GET /api/v1/stats/space?refresh=` | `status` wie bei `/listening`, `message`, `failed_accounts`, `people` (`login`, `name`, `books`, `size_bytes`, `unheard_books`, `unheard_bytes`) |
| `GET /api/v1/stats/listening?refresh=` | `status` (`ok`, `not_configured`, `unavailable`) mit `message`, `listeners`, `authors`, `narrators`, `books`, `months`, `total_seconds`, `failed_accounts`, `loaded_at` |

`/stats/listening` und `/stats/space` antworten auch dann mit 200, wenn Audiobookshelf fehlt
oder nicht antwortet: `status` sagt, warum es keine Zahlen gibt.

## Diagramme

Ohne Diagramm-Bibliothek, mit Tailwind gebaut (`lib/stats/`):

- `MonthlyBars.svelte`: Säulen pro Monat, eine Reihe pro Diagramm (der Titel nennt sie, keine
  Legende). Skala oben auf 1, 2 oder 5 mal einer Zehnerpotenz gerundet, die höchste Säule trägt
  ihren Wert, Zeigen oder Fokus mit der Tastatur zeigt jeden Monat, „Als Tabelle zeigen“ alle
  Werte.
- `Columns.svelte`: eine oder zwei Reihen nebeneinander über die Zeit (Upload und Download,
  Speicher-Verlauf), mit Legende bei zweien, Werten beim Zeigen und Tabelle.
- `BarList.svelte`: Rangliste mit dünnem Balken, Wert als Text am Ende der Zeile.
- `DiskMeter.svelte`: Füllstand mit Farbe nach Zustand und Text („Fast voll“), nie Farbe allein.

Farben nur über die semantischen Klassen (`bg-accent`, `bg-warn`, ..., für zwei Reihen
`bg-chart-1` Geladen und `bg-chart-2` Hochgeladen), so stimmen helles und dunkles Design.
