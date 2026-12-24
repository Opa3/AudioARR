# Ratio- und Seed-Schutz für MyAnonamouse

Torrents lädt AudioARR nur von MyAnonamouse (Usenet über SABnzbd betrifft das alles nicht, siehe
[usenet.md](usenet.md)). Wer dort einen Torrent lädt, muss ihn innerhalb von 30 Tagen
72 Stunden lang seeden, sonst zählt er als **Hit & Run**. Torrents, die ihre 72 Stunden noch
nicht haben, heißen **unbefriedigt** (unsatisfied); davon darf ein Konto nur eine bestimmte
Zahl haben (User 50, Power User 100, VIP 150). Dazu kommen Ratio und Bonuspunkte. Diese Seite
beschreibt, wie AudioARR das Konto schützt (UP-21, AP-210 bis AP-215).

Code: `backend/src/audioarr/core/seeding.py` (Seed-Zeit, Warnungen), `core/mam.py`
(`MamGuard`: Konto, Grenzen, Wedges), `integrations/trackers/myanonamouse.py` (Zugriff auf
MyAnonamouse), `jobs/mam.py` (Aufgabe `mam.refresh`), API in `api/v1/mam.py`. Oberfläche:
Einstellungen → MyAnonamouse.

## Zwei Stufen

| | Ohne eigene Sitzung | Mit eigener Sitzung (`mam_id`) |
| --- | --- | --- |
| Suche | über Prowlarr | über Prowlarr |
| Mindest-Seedzeit, Wiederstarten, Hit-&-Run-Warnung | ja | ja |
| Grenze unbefriedigter Torrents | AudioARRs eigene Downloads gegen `unsatisfied_limit` | Zahl und Grenze des Kontos |
| Ratio-Schutz | – | ja |
| Freeleech-Wedges | – | ja |
| Bonuspunkte, Hit & Runs des Kontos | – | gelesen und gewarnt |

Die Suche bleibt bei Prowlarr. Für die zweite Stufe legt man auf MyAnonamouse unter
**Preferences → Security** eine eigene Sitzung für AudioARR an und trägt den `mam_id`-Wert ein.
Eine Sitzung gilt nur für die IP-Adresse oder das ASN, die beim Anlegen angegeben wurden. Laufen
Prowlarr und qBittorrent hinter gluetun, gehören die Anfragen von AudioARR auch dorthin: dafür
das Feld **Proxy** (`proxy_url`, etwa `http://gluetun:8888` mit eingeschaltetem HTTP-Proxy von
gluetun). Schickt MyAnonamouse eine neue `mam_id`, speichert AudioARR sie selbst.

AudioARR gibt **keine Bonuspunkte aus**. Die API von MyAnonamouse erlaubt das nicht
(`bonusBuy.php` antwortet „Not allowed via API“); Wedges, Upload und VIP kauft man im
Bonus-Shop. Einen vorhandenen Wedge setzt AudioARR ein, indem es die Torrent-Datei direkt von
MyAnonamouse mit `&fl=1` lädt, wie Prowlarr mit „Use Freeleech Wedges“.

## Mindest-Seedzeit (AP-210)

- Jeder Download bekommt `min_seed_seconds`: das Größere aus `downloads.min_seed_hours` und der
  Mindest-Seedzeit, die Prowlarr für den Tracker nennt (MyAnonamouse: 72 Stunden).
- **Ratio-Grenze erst danach.** qBittorrent hört bei der ersten erreichten Grenze auf. Eine
  Ratio von 1,0 nach einem Tag würde das Seeden nach 24 von 72 Stunden beenden. Darum bekommt
  qBittorrent die Ratio-Grenze (`seed_ratio_limit`) erst, wenn die Mindest-Seedzeit erreicht
  ist. Eine Ratio-Grenze, die schon vorher an einem Torrent steht (ältere AudioARR-Version,
  von Hand), nimmt AudioARR bis dahin weg. Die Zeitgrenze liegt nie unter der Mindest-Seedzeit.
- **Wiederstarten.** Ist ein Download in qBittorrent angehalten, bevor er seine Zeit hat,
  startet AudioARR ihn wieder (`keep_seeding`, an). Höchstens dreimal in sechs Stunden: was
  ihn immer wieder anhält, muss sich ein Mensch ansehen.
- Ist die Mindest-Seedzeit erreicht, steht das in `seed_satisfied_at` und im Verlauf
  (`download.seed_satisfied`).

## Hit-&-Run-Warnung (AP-211)

Ein Download ohne seine Mindest-Seedzeit ist in Gefahr, wenn er

- in qBittorrent angehalten ist (und nicht wieder gestartet wird),
- einen Fehler meldet,
- aus qBittorrent verschwunden ist, oder
- seine Zeit bis zur Frist nicht mehr schaffen kann (`seed_window_days`, 30 Tage ab dem
  Download).

Der Grund steht in `seed_warning` (Aktivität, Einstellungen → MyAnonamouse, Systemseite). Eine
neue Warnung ist das Ereignis `download.seed_risk` und damit eine Benachrichtigung („Hit & Run
droht“); `download.seed_safe` meldet, wenn die Gefahr vorbei ist.

Ist qBittorrent sechs Stunden lang nicht erreichbar oder ohne Netz (VPN getrennt), während
Downloads ihre 72 Stunden noch nicht haben, meldet `seeding.offline` das einmal: ihre Seedzeit
steht still, die Frist läuft weiter. Dass qBittorrent überhaupt weg ist, kommt schon nach wenigen
Minuten als „Dienst ausgefallen“ ([benachrichtigungen.md](benachrichtigungen.md#ausfall-der-dienste)).

## Grenze unbefriedigter Torrents (AP-213)

Automatische Downloads von MyAnonamouse warten, sobald die Zahl unbefriedigter Torrents
`unsatisfied_reserve` (5) unter der Grenze liegt. Der Wunsch bleibt offen mit „Wartet: 45 von
50 unbefriedigten Torrents …“ und wird bei der nächsten Suche wieder versucht.

- Mit Sitzung: Zahl und Grenze des Kontos, dazu die Downloads, die AudioARR seit dem letzten
  Lesen gestartet hat. Das zählt auch Torrents aus anderen Programmen.
- Ohne Sitzung: AudioARRs eigene Downloads der letzten `seed_window_days` ohne Mindest-Seedzeit
  gegen `unsatisfied_limit` (50, für User).

Eine Auswahl von Hand wird nie abgelehnt.

## Ratio (AP-213)

Liegt die Ratio des Kontos unter `min_ratio` (1,5; leer: keine Prüfung), lädt AudioARR von
selbst nur noch Freeleech:

- Bei der Suche kommt ein Release, das keine Ratio kostet (Freeleech oder aus dem Usenet), vor
  ein besseres ohne Freeleech.
- Gibt es nur Releases ohne Freeleech, nimmt AudioARR einen Wedge (`wedge_when_ratio_low`, an),
  solange welche übrig sind. Klappt das nicht, lädt es nicht.
- Ohne Wedge wartet der Wunsch („Ratio 1,10 unter 1,50: AudioARR lädt von selbst nur
  Freeleech“).

Von Hand ausgewählte Releases lädt AudioARR auch bei niedriger Ratio, mit Wedge, wenn einer da
ist.

## Freeleech-Wedges (AP-214)

AudioARR setzt einen Wedge ein für ein Release ohne Freeleech,

- ab `wedge_min_size_mb` (leer: nicht nach Größe), automatisch und von Hand, und
- bei niedriger Ratio (siehe oben).

Nie für VIP-Torrents (dort gilt kein Wedge) und nie mehr als bis auf `wedge_reserve` Wedges.
Schlägt der Download mit Wedge fehl, lädt AudioARR über Prowlarr wie sonst, außer der Wedge war
wegen der Ratio die Bedingung. Downloads mit Wedge tragen `freeleech_wedge` und das Abzeichen
„Freeleech-Wedge“, im Verlauf „Download gestartet (mit Freeleech-Wedge)“.

## Konto lesen und Warnungen (AP-212, AP-215)

Die Aufgabe `mam.refresh` liest das Konto beim Start und alle 30 Minuten
(`GET /jsonLoad.php?snatch_summary`): Klasse, Ratio, Upload, Download, Bonuspunkte, Wedges,
VIP-Ende, unbefriedigte Torrents mit Grenze und Hit & Runs. Der Stand bleibt nur im Speicher;
für Entscheidungen gilt er zwei Stunden.

Warnungen im Verlauf (und damit Benachrichtigungen), jede Art höchstens einmal am Tag:

| Ereignis | Wann |
| --- | --- |
| `mam.unsatisfied_limit` | Unbefriedigte Torrents an der Reserve: automatische Downloads warten |
| `mam.ratio_low` | Ratio unter `min_ratio` |
| `mam.bonus_cap` | Ab 95.000 Bonuspunkten: bei 99.999 ist Schluss, weitere verfallen |
| `mam.hit_and_run` | Das Konto zählt einen Hit & Run mehr als beim letzten Lesen (immer) |
| `mam.session_invalid` | Die Sitzung gilt nicht mehr (neu anlegen, IP oder ASN prüfen) |

Die Systemseite zeigt die Prüfung „MyAnonamouse“: Warnung bei Downloads in Gefahr, sonst Ratio,
unbefriedigte Torrents, Wedges und Bonuspunkte.

## Einstellungen (`myanonamouse`)

| Feld | Vorgabe | Bedeutung |
| --- | --- | --- |
| `session_id` | – | `mam_id` einer Sitzung für AudioARR (geheim) |
| `proxy_url` | leer | HTTP-Proxy für die Anfragen an MyAnonamouse |
| `keep_seeding` | an | Angehaltene Downloads vor ihrer Mindest-Seedzeit wieder starten |
| `seed_window_days` | 30 | Frist für die Mindest-Seedzeit ab dem Download |
| `unsatisfied_limit` | 50 | Grenze ohne Sitzung |
| `unsatisfied_reserve` | 5 | Abstand automatischer Downloads zur Grenze |
| `min_ratio` | 1,5 | Darunter nur Freeleech oder mit Wedge (leer: aus) |
| `wedge_min_size_mb` | leer | Wedge ab dieser Größe |
| `wedge_when_ratio_low` | an | Wedge bei niedriger Ratio |
| `wedge_reserve` | 0 | So viele Wedges bleiben immer übrig |

Der Test (`POST /api/v1/settings/myanonamouse/test`) liest das Konto mit der eingetragenen
Sitzung, über den Proxy, wenn einer gesetzt ist.

## API

| Aufruf | Antwort |
| --- | --- |
| `GET /api/v1/mam` | Konto (wie zuletzt gelesen), unbefriedigte Torrents mit Grenze und Reserve, ob automatische Downloads warten, Ratio-Schutz, Downloads in Gefahr |
| `POST /api/v1/mam/refresh` | Liest das Konto sofort und antwortet wie oben |

Downloads (`GET /api/v1/downloads`) haben dazu `seed_satisfied_at`, `seed_deadline`,
`seed_warning` und `freeleech_wedge`.

## Für den Probebetrieb offen

Die Sandbox erreicht MyAnonamouse nicht. Getestet ist gegen nachgebaute Antworten nach Prowlarr
(`MyAnonamouse.cs`) und den Beschreibungen von `jsonLoad.php`. Im Probebetrieb prüfen: Sitzung
über gluetun, Kontowerte gegen die Seite „Unsatisfied“, ein Download mit Wedge.
