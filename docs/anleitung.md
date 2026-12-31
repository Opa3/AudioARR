# Anleitung: AudioARR einrichten und benutzen

Diese Seite führt einmal durch alles, in der Reihenfolge, in der man es braucht: AudioARR auf YAMS
aufsetzen, Anmeldung über Keycloak, die Dienste verbinden, Hermes anschließen, danach die
Bedienung im Admin-Bereich und in der Request-App, der laufende Betrieb und was zu tun ist, wenn
etwas hängt. Sie sagt, was man tut. Warum und wie genau es funktioniert, steht auf den
Fachseiten unter [`docs/`](./), auf die jeder Abschnitt verweist.

- [Was du brauchst](#was-du-brauchst)
- [Teil 1: Einrichten auf YAMS](#teil-1-einrichten-auf-yams)
- [Teil 2: Bedienung](#teil-2-bedienung)
- [Teil 3: Laufender Betrieb](#teil-3-laufender-betrieb)
- [Teil 4: Wenn etwas nicht klappt](#teil-4-wenn-etwas-nicht-klappt)

Ohne YAMS startet [installation.md](installation.md) AudioARR und auf Wunsch alle Dienste aus
einer Beispiel-Compose. Ab dem [ersten Start](#3-erster-start) gilt diese Anleitung genauso; wo
sie `yams start audioarr` sagt, heißt es dort `docker compose up -d audioarr`, und die Dienste
haben die Adressen aus [installation.md](installation.md#schritte).

## Was du brauchst

| Was | Wofür | Nötig |
| --- | --- | --- |
| YAMS oder ein anderer Docker-Host | AudioARR läuft als ein Container | ja |
| Audiobookshelf | zeigt die Bibliothek an; AudioARR legt die Bücher hinein und startet danach einen Scan | ja |
| Prowlarr mit einem Eintrag für MyAnonamouse | Suche nach Releases | ja |
| qBittorrent | lädt die Torrents | ja |
| SABnzbd und Usenet-Indexer in Prowlarr | Usenet als zweite Quelle | nein |
| Keycloak | Anmeldung für dich, Familie und Freunde | empfohlen; ohne Keycloak können sich nur Admins anmelden, die Request-App bleibt anderen verschlossen |
| Hermes Agent | Hörbücher aus dem Chat wünschen und Rückmeldung bekommen | nein |
| KI-Anbieter, SearXNG | KI-Hilfen und Websuche | nein |
| Token von Hardcover | Bandnummern, die Audible nicht kennt | nein |

**Ordner.** Alle Container sehen den Medienordner von YAMS als `/data`:

| Ordner | Wer |
| --- | --- |
| `/data/books` | Bibliothek: Audiobookshelf liest, AudioARR schreibt |
| `/data/downloads/torrents` | Speicherort von qBittorrent |
| `/data/downloads/usenet` | fertige Downloads von SABnzbd |

Weil alles auf einem Dateisystem liegt, legt AudioARR beim Import Hardlinks an: Das Buch braucht
keinen zweiten Platz, und der Torrent seedet unverändert weiter. Downloads dürfen nie in der
Bibliothek liegen, auch nicht in einem Ordner darunter.

## Teil 1: Einrichten auf YAMS

Die Beispiele nehmen die Adresse `https://requests.example.com`; dort steht die eigene.

### 1. Image

Das Image `ghcr.io/opa3/audioarr` ist öffentlich und wird ohne Anmeldung geladen. Am besten
eine feste Version eintragen ([betrieb.md](betrieb.md#image-und-versionen)).

### 2. Compose-Eintrag und Start

1. Im Installationsordner von YAMS (etwa `/opt/yams`) `docker-compose.custom.yaml` öffnen.
   Ist es der erste eigene Container, die Zeile `services:` dort erst einkommentieren (ohne
   Leerzeichen davor).
2. Darunter diesen Eintrag einfügen:

   ```yaml
   services:
     audioarr:
       image: ghcr.io/opa3/audioarr:0.20.0  # feste Version, nie main
       container_name: audioarr
       environment:
         - PUID=${PUID}
         - PGID=${PGID}
         - TZ=Europe/Berlin
         - FORWARDED_ALLOW_IPS=172.60.0.0/24  # Adresse des Reverse-Proxys, siehe Schritt 4
       volumes:
         - ${INSTALL_DIRECTORY}/config/audioarr:/config
         - ${MEDIA_DIRECTORY}:/data
       ports:
         - "8585:8585"
       security_opt: ["no-new-privileges:true"]
       cap_drop: [ALL]
       cap_add: [CHOWN, DAC_OVERRIDE, SETGID, SETUID]
       restart: unless-stopped
   ```

   - `image`: die Version des neuesten Releases ([CHANGELOG.md](../CHANGELOG.md)), nie `main`.
     Mit fester Version bleibt jedes Update eine bewusste Entscheidung. Wer lieber immer das
     neueste Release will, trägt [`latest`](betrieb.md#latest-statt-fester-version) ein.
   - `PUID`, `PGID`, `INSTALL_DIRECTORY` und `MEDIA_DIRECTORY` kommen aus der `.env` von YAMS.
     Der Container gibt `/config` beim Start an `PUID:PGID`; Medienordner stellt er nie um.
   - Die drei Zeilen vor `restart` nehmen dem Container alle Rechte, die AudioARR nicht braucht.
   - `/data` ist derselbe Pfad wie in qBittorrent und Audiobookshelf. Darum braucht es keine
     Pfadzuordnung, und Hardlinks funktionieren.
   - Zugangsdaten gehören nicht hierher. Alle Adressen, Logins und Tokens werden in der
     Oberfläche eingetragen und verschlüsselt in `/config` gespeichert.
   - Wahlweise: `AUDIOARR_LOG_LEVEL=DEBUG` für mehr im Protokoll. Weitere Variablen stehen im
     [README](../README.md#image-bauen-und-starten).
3. `yams start audioarr`.
4. Prüfen: `docker logs audioarr` zeigt den Start, die Migrationen und den Einrichtungscode,
   `docker ps` zeigt den Container nach einer halben Minute als `healthy`.

Container aus `docker-compose.custom.yaml` hängen von selbst im Netz von YAMS
(`172.60.0.0/24`). AudioARR erreicht die anderen Dienste dort über ihren Namen, etwa
`http://prowlarr:9696`.

### 3. Erster Start

1. Den Einrichtungscode holen: `docker logs audioarr 2>&1 | grep "setup code"`.
2. Im Heimnetz `http://<YAMS>:8585` öffnen und mit dem Code einen Benutzernamen und ein Passwort
   (mindestens 10 Zeichen) anlegen. Das ist der lokale Admin-Zugang. Er bleibt der Notzugang,
   wenn Keycloak einmal nicht antwortet: `/login?local` zeigt sein Formular immer.
3. Eine kurze Einführung zeigt den Admin-Bereich und fragt Sprache und Design. Sie lässt sich
   überspringen und später über „Einführung“ im Menü des Kontos wieder öffnen
   ([einfuehrung.md](einfuehrung.md#admin-bereich)).

Zieht AudioARR von einem anderen Host um, legt man keinen neuen Zugang an, sondern wählt „Von
einem anderen AudioARR übernehmen“ ([betrieb.md](betrieb.md#umzug-auf-einen-anderen-host)).

### 4. Adresse von außen

1. Im Reverse-Proxy einen Host `requests.example.com` mit HTTPS anlegen, Ziel
   `audioarr:8585` oder `<YAMS>:8585`. Keine Anmeldung im Proxy davorschalten (Basic Auth,
   Forward-Auth): AudioARR meldet selbst an, und Hermes kommt mit seinem Token an `/mcp` sonst
   nicht durch. Die Anmeldung über den Header eines Proxys ist ein eigener Weg mit eigenen
   Regeln ([anmeldung.md](anmeldung.md#über-den-header-des-reverse-proxys)).
2. `FORWARDED_ALLOW_IPS` im Compose-Eintrag ist die Adresse des Proxys, dem AudioARR `https` und
   die echte Adresse des Browsers glaubt. `172.60.0.0/24` passt, wenn der Proxy als Container
   im Netz von YAMS läuft. Hat er dort eine feste Adresse oder läuft er auf einem anderen
   Rechner, nur dessen IP eintragen und `yams start audioarr`. Nie `*`
   ([anmeldung.md](anmeldung.md#hinter-einem-reverse-proxy)).
3. In AudioARR unter Einstellungen → Anmeldung die **Adresse von AudioARR** eintragen:
   `https://requests.example.com`. Daraus entstehen die Redirect-URI für Keycloak und die
   Links in Nachrichten.

Der Proxy muss zwei Dinge unverändert durchlassen: die Live-Aktualisierung
(`/api/v1/events`, ein Datenstrom, der offen bleibt und nicht gepuffert werden darf) und den
Kopf `Authorization` (Hermes). Nginx Proxy Manager und Traefik tun beides in der
Grundeinstellung ([oberflaeche.md](oberflaeche.md#live-aktualisierung)).

Wahlweise bekommt die Request-App eine eigene Adresse: Einstellungen → Wunsch-Portal → „Adresse
der Request-App“, ein zweiter Host im Proxy auf denselben Container und eine zweite Redirect-URI
in Keycloak ([portal.md](portal.md#zwei-oberflächen)).

### 5. Anmeldung über Keycloak

In Keycloak im Realm deiner Wahl einen Client anlegen
([anmeldung.md](anmeldung.md#keycloak-einrichten)):

| Feld in Keycloak | Wert |
| --- | --- |
| Client type | OpenID Connect |
| Client ID | `audioarr` |
| Client authentication | an (das Secret steht danach unter *Credentials*) |
| Authentication flow | nur „Standard flow“ |
| Valid redirect URIs | `https://requests.example.com/api/v1/auth/oidc/callback`, genau so, wie AudioARR sie unter Einstellungen → Anmeldung anzeigt; mit eigener Adresse der Request-App auch deren |
| Valid post logout redirect URIs | `https://requests.example.com/login` und `https://requests.example.com/app/login`, nur für „Beim Abmelden auch bei Keycloak abmelden“ |
| Mapper (*Client scopes → audioarr-dedicated → Add mapper → By configuration*) | „User Realm Role“, Token Claim Name `groups`, Multivalued an, „Add to ID token“ an |

Mit diesem Mapper stehen die Realm-Rollen im Claim `groups`. Wer in Keycloak mit Gruppen statt Rollen arbeitet, nimmt stattdessen den Mapper „Group
Membership“ mit demselben Claim-Namen.

Dann in AudioARR:

1. Einstellungen → Anmeldung: **Aussteller (Issuer-URL)** `https://<keycloak>/realms/<realm>`,
   **Client-ID** `audioarr`, **Client-Secret**, speichern, „Verbindung testen“.
2. Einstellungen → Rollen → **Zuordnung aus Keycloak**: eine Zeile je Gruppe. Die Art ist
   **Gruppe**, weil die Realm-Rollen im Claim `groups` ankommen. Ein Beispiel:

   | Art | Name in Keycloak | Rolle in AudioARR |
   | --- | --- | --- |
   | Gruppe | `audioarr-admins` | Admin |
   | Gruppe | `audioarr-users` | Nutzer |

   **Standardrolle** für alle anderen: Gast (darf nur stöbern) oder „Kein Zugang“. Speichern;
   erst das Speichern stellt auf die Rollen um.
3. Zurück unter Einstellungen → Anmeldung „Anmeldung über OpenID Connect einschalten“ und
   speichern. Abmelden und mit „Mit Keycloak anmelden“ prüfen.

Die eingebauten Rollen: **Admin** (alles), **Freigeber** (gibt Wünsche frei, sieht im
Admin-Bereich nur „Wünsche“), **Vertrauter Nutzer** (Wünsche starten ohne Freigabe),
**Nutzer** (wünscht, ein Admin gibt frei) und **Gast** (stöbert nur). Die drei letzten sehen nur
die Request-App. Eigene Rollen, alle Rechte und Rechte für einzelne Personen:
[portal.md](portal.md#rollen-und-rechte). Eine neue Gruppe in Keycloak zählt erst nach der
nächsten Anmeldung.

### 6. Die Dienste verbinden

Einstellungen → Verbindungen: je Dienst die Felder ausfüllen, „Verbindung testen“, speichern.
Laufen Prowlarr und qBittorrent bei YAMS hinter dem VPN (`network_mode: "service:gluetun"`),
erreicht AudioARR sie über `gluetun` statt über ihren eigenen Namen.

| Dienst | Adresse | Zugang | Darauf achten |
| --- | --- | --- | --- |
| Prowlarr | `http://prowlarr:9696`, hinter dem VPN `http://gluetun:9696` | API-Key aus Prowlarr, Settings → General → Security | „Einträge laden“ und beim **MyAnonamouse-Eintrag** den einen Eintrag wählen, bei dem gesucht wird. AudioARR fragt immer nur ihn, nie andere Tracker ([suche.md](suche.md)) |
| qBittorrent | `http://qbittorrent:8081`, hinter dem VPN `http://gluetun:8081` | Benutzer und Passwort der WebUI, ab qBittorrent 5.2 auch ein API-Key | **Kategorie** `audioarr`, **Speicherpfad der Kategorie** `/data/downloads/torrents`. AudioARR trägt beides in qBittorrent ein und fasst nur Downloads dieser Kategorie an ([qbittorrent.md](qbittorrent.md)) |
| SABnzbd, wahlweise | `http://sabnzbd:8080` | API-Key aus Config → General, nicht der NZB-Key | Kategorie `audioarr`, Speicherpfad leer lassen oder `/data/downloads/usenet`. Danach bei Prowlarr „Usenet-Indexer mitsuchen“ einschalten ([usenet.md](usenet.md)) |
| Audiobookshelf | **Interne Adresse** `http://audiobookshelf:80` (der Port im Container, nicht 13378), **Öffentliche Adresse** so, wie Nutzer Audiobookshelf im Browser öffnen | API-Schlüssel eines Admin-Kontos: Audiobookshelf → Einstellungen → API-Schlüssel, in älteren Versionen das Token beim Benutzer | „Bibliotheken laden“ und die Bibliothek wählen, die `/data/books` zeigt ([bibliothek.md](bibliothek.md#audiobookshelf)) |

- Der **Speicherpfad der Kategorie** gehört vor den ersten Download eingetragen. Er darf nie in
  der Bibliothek liegen: Sonst schlägt der Verbindungstest fehl, und AudioARR lädt nichts. Er
  ist außerdem der Ordner, den „Anderen Ordner importieren“ anbietet.
- **Pfadzuordnungen** sind nur nötig, wenn ein Dienst die Ordner unter einem anderen Pfad sieht
  als AudioARR. Auf YAMS sehen alle `/data`, also bleiben sie leer.
- Bei Audiobookshelf: **Nach dem Import abgleichen** (an) lässt Audiobookshelf das Buch bei
  Audible abgleichen. **Anfragende als Tag eintragen** (an) setzt am Buch den Tag „Angefragt von
  …“. **Jede Person sieht nur ihre Bücher** sperrt das verknüpfte Audiobookshelf-Konto jeder
  Person, die kein Admin ist, auf die Bücher mit ihrem Tag
  ([bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)).

Danach auf der Systemseite bei **Einrichtung prüfen** auf „Jetzt prüfen“ klicken: Die Karte
sieht auf einmal nach, ob die Dienste antworten, ob die Kategorie nur AudioARR gehört, ob
Bibliothek und Download-Ordner getrennt sind und AudioARR die Dateien der Downloads findet. Was
nicht passt, steht rot oder gelb da, mit einem Hinweis und einem Link auf die Einstellung. Die
Prüfung ändert nichts ([betrieb.md](betrieb.md#einrichtung-prüfen)).

### 7. MyAnonamouse, Metadaten, KI und Websuche

- **Einstellungen → MyAnonamouse** (empfohlen): Auf MyAnonamouse unter Preferences → Security
  eine eigene Sitzung für AudioARR anlegen und ihren `mam_id`-Wert bei **Sitzung (mam_id)**
  eintragen. Damit schützt AudioARR Ratio, Seedzeit und die Grenze unbefriedigter Torrents
  anhand des echten Kontos. Die Sitzung gilt nur für die IP oder das ASN, die beim Anlegen
  angegeben wurden: Laufen Prowlarr und qBittorrent hinter dem VPN, bei **Proxy**
  `http://gluetun:8888` eintragen (bei gluetun `HTTPPROXY=on`) ([mam.md](mam.md)).
- **Einstellungen → Metadaten**: Audible braucht kein Konto; „Verbindung testen“ zeigt, ob der
  Katalog antwortet. Für Hardcover „Verwenden“ einschalten und das Token aus dem
  Hardcover-Konto (Einstellungen, Hardcover API) eintragen. Es läuft nach der dort gewählten
  Zeit ab.
  Weiter unten schaltet „Verfilmungen anzeigen“ (Vorgabe: aus) auf der Seite eines Buchs die
  Filme und Serien ein, die darauf beruhen. Sie kommen von Wikidata, dafür gehen Titel und
  Autor des Buchs dorthin ([verfilmungen.md](verfilmungen.md)).
- **Einstellungen → KI und Websuche**, wahlweise: Anbieter, API-Key und Modell, testen
  ([ki.md](ki.md)). Für die Websuche SearXNG als eigenen Container dazunehmen
  ([websuche.md](websuche.md#auf-yams)), dann hier einschalten und testen.

### 8. Bibliothek, Suche und Wunsch-Portal

- **Einstellungen → Bibliothek**: Bibliotheksordner `/data/books`. Das Namensschema
  (Vorgabe: `{author}/{series} ({language})/{position} - {title}`, Einzeltitel
  `{author}/{title}`) und „Hardlink, Kopie nur wo nötig“ passen zu Audiobookshelf. Auf derselben
  Seite: M4B-Umwandlung, bevorzugte Sprache und Ausweichsprache beim Wünschen
  ([import.md](import.md#namensschema), [m4b.md](m4b.md)).
- **Einstellungen → Qualitätsprofile**: welche Releases erlaubt sind und welche vorgehen, zum
  Beispiel ungekürzt vor gekürzt.
- **Einstellungen → Suche und Downloads**: Die automatische Suche versucht offene Wünsche alle 6
  Stunden wieder, höchstens 20 Downloads am Tag, Torrents seeden mindestens 72 Stunden
  (Vorgaben).
- **Einstellungen → Wunsch-Portal**: „Freigabe nötig“ (an: Wünsche von Nutzern warten auf einen
  Admin), „Sichere Treffer ohne Freigabe laden“, Grenzen je Nutzer (Vorgabe 20 offene Wünsche
  und 10 in 7 Tagen) ([portal.md](portal.md#ablauf-eines-wunschs)).

### 9. Benachrichtigungen

Einstellungen → Benachrichtigungen: Kanäle für die Admins (Push, E-Mail, Matrix, ntfy, Webhook),
jeder mit einem Test. „Was wohin geht“ wählt je Kanal, was er meldet: Hörbuch verfügbar,
Freigabe, Eingriff nötig, Problemmeldung, Dienste (Prowlarr, Audiobookshelf oder ein anderer fällt
aus oder ist wieder da), Fehler, Alltägliches und die Wochenübersicht. Für Push die Seite auf dem
Handy öffnen und „Dieses Gerät anmelden“ drücken. Jede Person wählt in der Request-App unter Profil →
Benachrichtigungen selbst, ob sie per Web-Push oder E-Mail Bescheid bekommt. Web-Push geht auf
iPhone und iPad nur, wenn AudioARR zum Home-Bildschirm hinzugefügt ist (Teilen → „Zum
Home-Bildschirm“) ([benachrichtigungen.md](benachrichtigungen.md)).

### 10. Hermes anschließen

Hermes wünscht Hörbücher aus dem Chat (Matrix) und meldet zurück, was daraus wird. Alle
Einzelheiten stehen in [hermes.md](hermes.md#einrichten), in Kürze:

1. **In AudioARR**, Einstellungen → Hermes: „Werkzeuge für den Agenten bereitstellen“
   einschalten, speichern, „Token erzeugen“ (es steht nur dieses eine Mal da). „Anfragen laufen
   unter“: der Login, unter dem die Anfragen des Agenten stehen; leer heißt `hermes`. Soll der
   Agent auch Eingriffe und Freigaben beantworten: „Eingriffe über den Agenten erlauben“. Soll
   er ein Hörbuch nach Rückfrage in den Papierkorb legen dürfen: „Löschen erlauben“. Sind E-Books
   an, fragt er die ohne weiteren Schalter an.
   Schreiben mehrere Personen demselben Hermes: erst auf der Seite „Nutzer“ bei jeder
   Person „Name im Chat“ und „Über den Agenten“ setzen (dich selbst auf „Alles, wie ein Admin“),
   dann „Personen unterscheiden“ einschalten ([hermes.md](hermes.md#wer-schreibt)).
2. **In `~/.hermes/config.yaml`** AudioARR als MCP-Server eintragen, mit dem Token als
   `Authorization: "Bearer <TOKEN>"`. Adresse: im selben Docker-Netz
   `http://audioarr:8585/mcp`, läuft Hermes auf einem anderen Host
   `https://requests.example.com/mcp`.
3. **Skill kopieren**: [`hermes/SKILL.md`](hermes/SKILL.md) nach
   `~/.hermes/skills/media/audioarr/SKILL.md` auf dem Host von Hermes (unter Docker in den
   eingebundenen Datenordner), dann im Chat mit Hermes `/reset` schicken. Erst danach kennt der
   Agent die Regeln. Nach jedem Update des Skills dasselbe noch einmal. Hängt auch Filmarr an
   Hermes, kommt der gemeinsame Skill `medien` dazu ([hermes.md](hermes.md#4-skill-für-den-agenten-empfohlen)).
4. **Rückmeldungen**: In Hermes die Webhook-Plattform einschalten und eine Route `audioarr` mit
   einem selbst gewählten Secret anlegen. In AudioARR unter „Rückmeldungen an den Agenten“ den
   **Webhook des Agenten** (`http://<hermes>:8644/webhooks/audioarr`, so wie AudioARR Hermes
   erreicht) und das **Secret der Route** eintragen, „Rückmeldungen senden“ einschalten,
   speichern, „Verbindung testen“. Die Testnachricht muss im Chat ankommen. „Alle Anfragen
   melden“ schickt auch Rückmeldungen zu Anfragen aus der Oberfläche und der Request-App.
5. **Ausprobieren**: Hermes im Chat um ein Hörbuch bitten, etwa „Hol mir Die Jagd beginnt als
   Hörbuch“, oder fragen: „Welche Hörbücher sind neu?“, „Was lädt gerade?“, „Läuft alles?“.
   Mit E-Books an auch „Hol mir Die Jagd beginnt als E-Book“.

### 11. Zum Schluss prüfen

1. **System**: Alle Prüfungen zeigen „In Ordnung“ oder „Nicht eingerichtet“. „Jetzt sichern“
   legt die erste Sicherung an.
2. **Ein erster Wunsch**: Wünsche → „Wunsch anlegen“, ein Buch suchen und wünschen. Auf der
   Übersicht und unter Aktivität verfolgen, bis es „In der Bibliothek“ steht und in
   Audiobookshelf erscheint.
3. **Die Request-App**: mit einem Keycloak-Konto der Gruppe für Nutzer unter
   `https://requests.example.com/app` anmelden, etwas anfragen und es als Admin unter
   Wünsche → „Wartet auf Freigabe“ freigeben.

## Teil 2: Bedienung

AudioARR hat zwei Oberflächen in einem Container: den **Admin-Bereich** unter `/` und die
**Request-App** unter `/app`. Admins sehen beide („Request-App“ in der Navigation), alle anderen
nur die Request-App.

### Der Admin-Bereich

| Seite | Wofür |
| --- | --- |
| Übersicht | Was auf dich wartet (Freigaben, Eingriffe, Meldungen, Vorschläge der Bibliotheksprüfung), was gerade läuft, der Zustand der Dienste, Speicherplatz, Neues in der Bibliothek |
| Gesamtübersicht | Was in AudioARR **und** Filmarr hängt, lädt und neu ist, in drei Spalten. Aus, bis du sie unter Einstellungen → Verbindungen einschaltest ([gesamtuebersicht.md](gesamtuebersicht.md)) |
| Bibliothek | Jedes Buch mit seinem Zustand (vorhanden, gewünscht, fehlt), Bestand und Einlesen, dazu die Werkzeuge unten |
| Wünsche | Alle Wünsche mit den Reitern Alle, Wartet auf Freigabe, Läuft, Eingriff nötig, In der Bibliothek, Abgelehnt, Abgebrochen; bei „Eingriff nötig“ nach Grund eingrenzen und mehrere Wünsche auf einmal erneut versuchen oder abbrechen |
| Listen | Leselisten aus Goodreads, Hardcover und Audible, die AudioARR regelmäßig abgleicht ([listen.md](listen.md)) |
| Kalender | Gesuchte Wünsche und wann sie wieder gesucht werden, Bücher, die demnächst erscheinen |
| Aktivität | Downloads, Importe und der Verlauf, live |
| Meldungen | Probleme, die Nutzer zu einem Buch gemeldet haben ([meldungen.md](meldungen.md)) |
| Statistik | Speicher, Anfragen, Downloads, Hörzeit aus Audiobookshelf; Platz pro Person; Upload und Download, Indexer-Qualität und Speicher-Verlauf ([statistik.md](statistik.md)) |
| System | Status, Updates ([updates.md](updates.md)), Dienste mit Version, was Prowlarr, SABnzbd und qBittorrent melden, Prüfungen, Protokoll, Sicherungen, Neustart ([betrieb.md](betrieb.md#systemseite)) |
| Nutzer | Personen mit Rolle, Rechten, Grenzen, verknüpftem Audiobookshelf-Konto und Namen im Chat |
| Einstellungen | Alles aus Teil 1. Das Suchfeld über den Reitern findet jede Einstellung („Kategorie“, „KI“) und springt hin; auf Wunsch sucht es auch in den Einstellungen von Filmarr ([einstellungen.md](einstellungen.md#suche-in-den-einstellungen)) |

### Ein Hörbuch wünschen

1. Wünsche → **Wunsch anlegen**, Titel oder Autor suchen, die Sprache wählen. Jeder Treffer
   zeigt, ob das Buch schon in der Bibliothek oder gewünscht ist.
2. **Wünschen** legt den Wunsch an; AudioARR nimmt das beste Release, das das Qualitätsprofil
   erlaubt. **Nur diese Fassung** gilt genau für diese Ausgabe, etwa einen bestimmten Sprecher
   oder ein Hörspiel. Ein Klick auf die Serie zeigt alle Bände; **Serie wünschen** wünscht alle,
   die fehlen.
3. Mit eingerichteter KI legt **Aus Text anlegen** Wünsche aus eigenen Worten an
   ([ki.md](ki.md)).

Danach läuft alles von selbst: Wartet → Sucht → Lädt → Wird importiert → (Wird umgewandelt, bei
M4B) → **In der Bibliothek**. AudioARR legt das Buch nach dem Namensschema ab, startet einen
Scan in Audiobookshelf und gleicht es dort mit Audible ab. Findet die Suche nichts, steht der
Wunsch auf „Nicht gefunden“ und wird regelmäßig wieder gesucht; „Jetzt suchen“ im Menü „⋯“ des
Wunschs sucht sofort ([wuensche.md](wuensche.md), [downloads.md](downloads.md)).

### Freigeben, nachfragen, ablehnen

Wünsche von Nutzern warten unter Wünsche → **Wartet auf Freigabe**, die Übersicht zählt sie.

- **Freigeben** startet die Suche, bei einer Serie für jeden Band.
- Das **Fragezeichen** fragt nach, statt abzulehnen: Grund wählen, die Person sieht die Frage in
  der Request-App und antwortet dort. „Geht gerade nicht“ lehnt mit dem Grund ab
  ([portal.md](portal.md#rückfragen-statt-ablehnen)).
- Mehrere auf einmal: die Kästchen der wartenden Wünsche wählen, dann „Freigeben“ oder „Geht
  gerade nicht“ in der Leiste darüber.

### Wenn ein Wunsch „Eingriff nötig“ zeigt

AudioARR hält an, wo es nicht sicher ist: wenn die Laufzeit des Downloads stark vom Katalog
abweicht, die Sprache nicht stimmt, Teile fehlen oder ein Ordner mehrdeutig ist. **Entscheiden**
öffnet die Entscheidung auf der Seite des Wunschs. Sie zeigt, warum der Import angehalten hat,
und stellt Katalog und Download nebeneinander. Dann:

| Wahl | Wirkung |
| --- | --- |
| Trotzdem importieren | Übernimmt den Download, wie er ist. Geht nur bei Problemen, die sich bestätigen lassen |
| Import erneut versuchen | Prüft den Download noch einmal, etwa nachdem die Ursache behoben ist |
| Anderes Release wählen | Bei den Treffern unten ein anderes Release nehmen; **Stattdessen laden** ersetzt den fertigen Download und sperrt ihn |
| Anderen Ordner importieren | Das richtige Buch liegt schon an anderer Stelle im Download-Ordner |

Ein fehlgeschlagener Wunsch hat **Erneut versuchen**. Mit „Eingriffe über den Agenten erlauben“
beantwortest du dasselbe im Chat über Hermes und kannst es auf später zurückstellen
([hermes.md](hermes.md#eingriffe-über-den-agenten)).

**Mehrere auf einmal:** Im Reiter „Eingriff nötig“ grenzt du oben nach dem Grund ein („Import
angehalten“, „Download-Problem“, „Fehlgeschlagen“), kreuzt Wünsche an (das Kästchen im Kopf wählt
alle) und wendest in der Leiste eine Aktion auf alle an:

- **Erneut versuchen (n)** öffnet fehlgeschlagene und abgebrochene Wünsche und sucht sie neu und
  lässt angehaltene Importe noch einmal laufen. Das gilt nur für Importe, bei denen auch im
  Einzelnen „Import erneut versuchen“ die Wahl ist. Wer „Trotzdem importieren“ bestätigen oder
  einen Ordner wählen muss, bleibt angekreuzt, mit dem Grund unter der Leiste; das entscheidest
  du auf der Seite des Wunschs.
- **Abbrechen (n)** fragt einmal nach und bricht die offenen Wünsche ab. Laufende Downloads
  bleiben im Download-Client; „Erneut versuchen“ öffnet einen abgebrochenen Wunsch wieder.

### Die Bibliothek in Ordnung halten

Unter Bibliothek stehen Werkzeuge für Bücher, die schon da sind, auch solche, die nicht über
AudioARR kamen:

| Werkzeug | Wofür |
| --- | --- |
| Bibliothek prüfen, Swipen | Ordner, die nicht zum Katalog oder Namensschema passen, mit einem Vorschlag; Swipen geht die Vorschläge Karte für Karte durch |
| Umsortieren | Was „Bibliothek prüfen“ vorschlägt, an den Platz verschieben, den das Namensschema vorsieht: erst Probelauf, dann verschieben, mit Rückgängig. Nur umbenannt, Hardlinks bleiben |
| Doppelte Hörbücher | Dasselbe Buch mehrfach in der Bibliothek, mit Behalten und Papierkorb |
| Bestand zu M4B | Bücher aus vielen Dateien zu einer M4B-Datei umwandeln |
| Qualität nachrüsten | Bessere Releases für vorhandene Bücher suchen |
| Kapitelmarken | Fehlende oder kaputte Kapitel aus Audible übernehmen ([kapitel.md](kapitel.md)) |
| Ordner ohne Buch | Ordner der Bibliothek, die keinem Buch zugeordnet sind. Sichere Treffer ordnet AudioARR selbst zu (Suche bei Audible, sonst KI), und was Audible nicht hat, legt es selbst an. Bleibt ein Ordner offen, steht der Grund dabei; dann ordnest du ihn per ASIN oder Suche zu oder nimmst „Ohne Audible anlegen“ |

Mehr dazu in [oberflaeche.md](oberflaeche.md#bibliothek-library) und
[bibliothek.md](bibliothek.md).

### Die Request-App für Familie und Freunde

Unter `https://requests.example.com/app` (oder der eigenen Adresse der Request-App).
Angemeldet wird nur über Keycloak. Beim ersten Besuch erklären ein paar Karten, wie es geht,
und fragen Sprache, Design und die Sprachen der eigenen Hörbücher
([einfuehrung.md](einfuehrung.md#request-app)). Drei Tabs:

- **Entdecken**: Reihen mit Neuem, Serien und Empfehlungen, oben die Suche nach Titel, Autor
  oder Sprecher ([entdecken.md](entdecken.md)).
- **Meine Hörbücher**: die eigenen Anfragen mit ihrem Stand in Worten, von „Wartet auf
  Freigabe“ bis „Bereit zum Hören“, mit Fortschritt beim Laden. „Jetzt hören“ öffnet das Buch in
  Audiobookshelf.
- **Profil**: Benachrichtigungen, Sprache, Design und Farbthema (acht zur Wahl, jedes in Hell und
  Dunkel; [oberflaeche.md](oberflaeche.md#farbthemen)), unter „Mehr“ Merkliste, Kalender,
  Lücken in Serien, Listen und Meldungen.

So fragt man an: auf der Seite eines Hörbuchs **Anfragen**, auf Wunsch mit Sprache, Fassung und
einer Nachricht an den Admin. Wer darf, fragt eine ganze Serie an oder folgt ihr; neue Bände
werden dann am Erscheinungstag angefragt. Eine Rückfrage des Admins steht an der Anfrage und
wird dort beantwortet. Zurückziehen geht, solange noch nichts lädt. Stimmt mit einem Buch
etwas nicht, meldet man es auf seiner Seite ([meldungen.md](meldungen.md)).

Als App auf dem Handy: in Chrome oder Edge „App installieren“, auf iPhone und iPad Teilen → „Zum
Home-Bildschirm“.

## Teil 3: Laufender Betrieb

### Update

1. Ein Release erscheint auf GitHub. Danach lädt die CI das Image hoch; das dauert ein paar
   Minuten. Wer den [Update-Hinweis](updates.md) eingeschaltet hat, sieht es oben in der Leiste
   und auf der Systemseite, mit dem, was neu ist, und der fertigen Zeile für den Compose-Eintrag.
2. Im [CHANGELOG.md](../CHANGELOG.md) den Abschnitt der neuen Version lesen. Dort steht, ob nach
   dem Update etwas zu tun ist (etwa einen Schalter einschalten oder den Skill für Hermes neu
   kopieren).
3. In `docker-compose.custom.yaml` die Version im Eintrag erhöhen, `yams start audioarr`.
   Docker lädt das neue Image und ersetzt den Container. Die Migrationen laufen beim Start,
   vorher legt AudioARR eine Kopie der Datenbank an.
4. Die Systemseite zeigt die neue Version und ob alles in Ordnung ist.

### Sicherung

- AudioARR sichert Datenbank und Schlüssel einmal am Tag nach `/config/backups` und behält die
  letzten sieben. „Jetzt sichern“ auf der Systemseite legt eine zusätzliche an.
- `/config` immer als Ganzes sichern, auch außerhalb des Hosts: Ohne `secret.key` lassen sich
  die gespeicherten Tokens nicht mehr lesen. Die Bibliothek und die Downloads in `/data` sichert
  man mit den Mitteln des Hosts.
- Wiederherstellen, zurück auf eine ältere Version, Umzug auf einen anderen Host:
  [betrieb.md](betrieb.md#wiederherstellen).

### Protokoll und Notzugang

- Das Protokoll steht auf der Systemseite, vollständig mit `docker logs audioarr`. Die Zeiten
  sind in der Zeitzone aus `TZ`.
- Passwort des lokalen Zugangs vergessen: `docker exec audioarr touch /config/reset-login`,
  Container neu starten, mit dem neuen Einrichtungscode aus dem Log ein neues Passwort setzen
  ([anmeldung.md](anmeldung.md#passwort-vergessen)).
- `docker compose` direkt (für `run`, `exec`, `stop` in [betrieb.md](betrieb.md)) braucht auf
  YAMS beide Dateien. Im Installationsordner von YAMS:
  `docker compose -f docker-compose.yaml -f docker-compose.custom.yaml <befehl>`.

## Teil 4: Wenn etwas nicht klappt

| Was man sieht | Ursache | Was hilft |
| --- | --- | --- |
| `yams start audioarr` meldet „manifest unknown“ oder „not found“ | Das Image eines frischen Releases ist noch nicht hochgeladen | Ein paar Minuten warten, dann noch einmal |
| Beim Laden des Images `denied` oder `unauthorized` | Auf dem Host liegt eine alte, abgelaufene Anmeldung an GHCR | `docker logout ghcr.io`, dann noch einmal laden ([betrieb.md](betrieb.md#image-laden)) |
| Keycloak meldet „Invalid parameter: redirect_uri“ | Die Redirect-URI in Keycloak passt nicht zu der, die AudioARR schickt | Adresse von AudioARR eintragen und `FORWARDED_ALLOW_IPS` setzen ([Schritt 4](#4-adresse-von-außen)), dann die URI genau so, wie Einstellungen → Anmeldung sie zeigt, in Keycloak eintragen |
| Nach der Anmeldung über Keycloak kommt man nicht hinein oder landet in der falschen Oberfläche | Keine Zeile unter Rollen passt, oder der Mapper schickt `groups` nicht im ID-Token | Mapper mit „Add to ID token“ prüfen, Zeilen unter Einstellungen → Rollen prüfen, neu anmelden ([Schritt 5](#5-anmeldung-über-keycloak)) |
| Wünsche bleiben bei „Sucht“ oder „Nicht gefunden“, die Aktivität nennt HTTP 429 | Prowlarr hat den MyAnonamouse-Eintrag nach zu vielen Anfragen gesperrt | AudioARR wartet von selbst und sucht danach weiter. In Prowlarr den Eintrag prüfen ([suche.md](suche.md#gesperrte-indexer-http-429)) |
| „Eingriff nötig“ mit „Unsicherer Zielpfad“ | Der fertige Download liegt in der Bibliothek, weil der Speicherpfad der Kategorie dorthin zeigt | Bei qBittorrent bzw. SABnzbd den **Speicherpfad der Kategorie** auf den Download-Ordner setzen, den Ordner aus der Bibliothek dorthin verschieben, dann „Anderen Ordner importieren“ |
| „Anderen Ordner importieren“ meldet „Nur Ordner in … sind erlaubt“ | AudioARR kennt den Download-Ordner nicht | Den Speicherpfad der Kategorie bei qBittorrent und SABnzbd eintragen ([Schritt 6](#6-die-dienste-verbinden)) |
| Downloads von AudioARR stehen bei „Fehlt“, und in Radarr erscheinen Hörbücher als „Movie title mismatch“ | Die Downloads liegen im Client in der Kategorie einer anderen App (zum Beispiel `radarr`), nicht in `audioarr` | Auf der Systemseite „Einrichtung prüfen“: Unter Kategorien steht, wie viele und wo. Im Client in die Kategorie `audioarr` verschieben |
| Seiten aktualisieren sich nicht von selbst | Der Proxy puffert die Live-Aktualisierung oder schließt sie | Pufferung für AudioARR ausschalten ([oberflaeche.md](oberflaeche.md#live-aktualisierung)) |
| Hermes kennt neue Werkzeuge oder Regeln nicht | Alter Skill oder altes Gespräch | Skill neu nach `~/.hermes/skills/media/audioarr/SKILL.md` kopieren, im Chat `/reset` |
| Rückmeldungen kommen nicht im Chat an | Adresse oder Secret des Webhooks stimmen nicht, oder Hermes erreicht Matrix nicht | Einstellungen → Hermes → „Verbindung testen“, das Protokoll von Hermes ansehen ([hermes.md](hermes.md#3-rückmeldungen-route-in-hermes-adresse-in-audioarr)) |
| Verlauf zeigt „MyAnonamouse-Sitzung ungültig“ | Die `mam_id` ist abgelaufen oder kommt von einer anderen IP oder einem anderen ASN | Neue Sitzung auf MyAnonamouse anlegen, bei VPN den Proxy eintragen ([Schritt 7](#7-myanonamouse-metadaten-ki-und-websuche)) |
| Eine Person sieht ein fertiges Buch nicht in Audiobookshelf | „Jede Person sieht nur ihre Bücher“ ist an, und ihr Konto ist nicht verknüpft oder der Tag fehlt noch | Unter Nutzer das Audiobookshelf-Konto der Person prüfen; einen fehlenden Tag setzt AudioARR innerhalb einer halben Stunde ([bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)) |

Was davon für den Probebetrieb noch offen ist, steht je Thema am Ende der Fachseiten
(„Für den Probebetrieb offen“) und in [abnahme.md](abnahme.md).
