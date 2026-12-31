# Änderungsprotokoll

Versionen nach [SemVer](https://semver.org/lang/de/). Wie ein Release entsteht, steht in
[docs/betrieb.md](docs/betrieb.md#image-und-versionen).

## Unveröffentlicht

## 0.21.0 – 2026-12-31

Die ganze Bibliothek lässt sich auf Knopfdruck prüfen, die Papierkörbe leeren sich nach 30 Tagen,
und weniger Ordner bleiben ohne Buch. Keine Migration, die Skills für Hermes bleiben, wie sie sind.

### Neu

- **Gesamtprüfung.** Ein Knopf unter Bibliothek → Gesamtprüfung lässt die KI jedes Buch noch
  einmal ansehen, drei gleichzeitig, und zeigt am Ende, ob alles passt oder wo etwas auffällt:
  falsches Buch, Länge, Sprache, Sprecher, Bandnummer, Name, Serie, Ordner, Kapitel, doppelt.
  Dafür muss eine KI eingerichtet sein; an deren Grenzen für Tokens und Kosten wartet die Prüfung
  und läuft von selbst weiter ([docs/bibliothek.md](docs/bibliothek.md#gesamtprüfung)).
- **Der Papierkorb leert sich nach 30 Tagen.** AudioARR löscht endgültig, was länger als
  30 Tage in `.audioarr-papierkorb` oder `.audioarr-recycle` liegt (weggelegte Ordner, ersetzte
  Fassungen, Originale von M4B-Umwandlungen). Gezählt wird ab dem Tag, an dem es dort ankam.
  **Was schon länger dort liegt, geht beim ersten Start nach dem Update.** Andere Zeit oder 0
  für „nie“ unter Einstellungen → Bibliothek
  ([docs/bibliothek.md](docs/bibliothek.md#papierkorb-leeren)).
- **Tag `latest`.** Wer im Compose-Eintrag `ghcr.io/opa3/audioarr:latest` einträgt, bekommt mit
  `docker compose pull` das höchste veröffentlichte Release. Eine feste Version bleibt möglich
  und ist weiter die Vorgabe.

### Behoben

- **„Ordner ohne Buch“: weniger Ordner bleiben offen.**
  - Ordner, die in der Prüfung der Bibliothek auf „So lassen“ stehen, wurden nie gesucht. „So
    lassen“ betrifft jetzt nur noch, wo ein Ordner liegt.
  - Antworten der KI wurden verworfen, wenn sie eine Bandnummer als Zahl statt als Text enthielten.
    Das betrifft alle Funktionen mit KI. Schlägt die KI mehrmals fehl, wartet der Ordner nicht mehr
    auf sie.
  - Folgen einer Serie ohne Bandnummer im Ordner, Lesungen neben dem Hörspiel mit demselben Titel
    und leicht andere Titel werden erkannt, wenn die Länge genau passt.
  - Gehört die Bandnummer bei Audible einem ganz anderen Buch, wird das Buch ohne Nummer angelegt,
    statt offen zu bleiben.

## 0.20.0 – 2026-12-31

AudioARR legt Bücher, die Audible nicht hat, jetzt selbst an und ordnet Folgen langer Serien und
geteilte Bücher besser zu. Keine Migration, die Skills für Hermes bleiben, wie sie sind.

### Neu

- **Bücher, die Audible nicht hat, legt AudioARR selbst an.** Die Angaben kommen von der
  Deutschen Nationalbibliothek, von Hardcover (falls eingeschaltet) oder aus dem Ordner. Verkauft
  Audible ein Buch nur in Teilen, entscheidet die Länge: Passt der Ordner zu einem Teil, wird
  dieser zugeordnet; ist er so lang wie alle Teile zusammen, wird das ganze Buch angelegt. Dafür
  gehen Titel und Autor offener Ordner an diese Dienste. Ausschalten wie bisher unter
  Einstellungen → Bibliothek
  ([docs/bibliothek.md](docs/bibliothek.md#ordner-ohne-buch-automatisch-zuordnen)).
- **„Ordner ohne Buch“ sagt, warum ein Ordner offen bleibt**, etwa weil Audible die Bandnummer
  unter einem anderen Titel führt.

### Behoben

- **Seed-Limits mit qBittorrent ab 5.2.** qBittorrent lehnte das Setzen der Limits ab, sobald
  eine Seed-Ratio eingestellt war. Danach aktualisierte AudioARR keinen Download aus
  qBittorrent mehr und importierte keinen.
- **Folgen langer Hörspielserien werden jetzt zugeordnet.** Audible nennt sie „<Serie> und …“,
  während dem Titel im Ordner der Serienname fehlt und dort oft ein anderer Autor steht. Die
  automatische Zuordnung fand solche Folgen deshalb nicht.
- **Geteilte Bücher aus vielen Dateien.** Die Länge eines Ordners kommt jetzt aus
  Audiobookshelf, sonst aus allen Dateien, auch wenn es mehr als 150 sind. Ohne Länge wurde kein
  Teil eines Buchs zugeordnet.
- **System → Aufgaben:** In schmalen Spalten (breiter Bildschirm, Handy) war die Tabelle rechts
  abgeschnitten, „Jetzt ausführen“ war nicht ganz zu sehen. Jetzt stehen Abstand und Läufe dort
  unter dem Namen.
- Alle Hintergrundaufgaben haben einen Namen, statt Kürzeln wie `ebooks.check`.

## 0.19.0 – 2026-12-31

Ordner ohne Buch ordnet AudioARR jetzt selbst zu, Bücher, die Audible nicht hat, lassen sich
anlegen, und die Statistik hat Reiter für Personen und Technik. Migration 0047; AudioARR legt
vorher selbst eine Kopie der Datenbank an. Die Skills für Hermes bleiben, wie sie sind.

### Neu

- **Statistik mit drei Reitern** ([docs/statistik.md](docs/statistik.md)): **Personen** zeigt
  Platz pro Person und wie viel davon nie gehört wurde. **Technik** zeigt Upload und Download
  pro Tag, Kategorie und Indexer (gezählt ab diesem Update, nur eigene Downloads), wie
  zuverlässig und schnell die Indexer sind und wie schnell die Platten voll werden.
- **Bücher, die Audible nicht hat.** Auf „Ordner ohne Buch“ lässt sich ein Buch mit den Angaben
  aus dem Ordner anlegen („Ohne Audible anlegen“). Findet die Suche bei Audible es nicht, fragt
  AudioARR dazu die Deutsche Nationalbibliothek und, falls eingeschaltet, Hardcover; die
  Suchwörter gehen dabei an diese Dienste
  ([docs/bibliothek.md](docs/bibliothek.md#bücher-die-audible-nicht-hat)).
- **Ordner ohne Buch ordnet AudioARR selbst zu**, wenn der Treffer sicher ist: erst über die
  Suche bei Audible, dann, falls eingerichtet, über die KI. Das gilt auch für Bücher, die Audible
  in Teilen und unter einem anderen Namen verkauft: Hier entscheiden Serie, Bandnummer und Länge.
  Ab Werk an; ausschalten unter Einstellungen → Bibliothek
  ([docs/bibliothek.md](docs/bibliothek.md#ordner-ohne-buch-automatisch-zuordnen)). Verschoben
  wird deswegen nichts.

## 0.18.1 – 2026-12-31

Eine kleine Fehlerbehebung. Keine Migration, die Skills für Hermes bleiben, wie sie sind.

### Behoben

- **Hermes-Seite auf Ultrawide-Monitoren.** Jede der drei Karten hat jetzt ihre feste Spalte.
  Bisher konnte beim Ändern eines Schalters eine Spalte leer bleiben, sodass die Karten rechts
  daneben eine Spalte weiterrutschten.

## 0.18.0 – 2026-12-24

Der Chat-Agent kann jetzt, was er bei Filmarr schon konnte, und fragt E-Books an. Migration 0046;
AudioARR legt vorher selbst eine Kopie der Datenbank an. Danach den Skill für Hermes neu kopieren
(1.5.0) und im Chat `/reset` schicken.

### Neu

- **E-Books im Chat.** Sind E-Books an, fragt der Agent sie an und zieht sie zurück, sucht und
  Listen zeigen sie, und er meldet, was aus ihnen wird
  ([docs/hermes.md](docs/hermes.md#e-books)).
- **Löschen über den Agenten**, ab Werk aus („Löschen erlauben“): nach Rückfrage kommen die Ordner
  eines Hörbuchs in den Papierkorb der Bibliothek, aus dem du sie zurückholen kannst
  ([docs/hermes.md](docs/hermes.md#löschen)).
- **Eingriffe zurückstellen.** „Erinnere mich morgen“: Der Agent lässt den Eingriff bis dahin in
  Ruhe und meldet ihn dann noch einmal. Migration 0046.
- **Hermes-Seite.** Die Werkzeuge stehen in einer eigenen Karte wie in Filmarr, mit dem Namen in
  Hermes, ob sie etwas ändern oder entfernen und welchen Schalter sie brauchen.

### Behoben

- **Statistik auf Ultrawide-Monitoren.** Die Seite nutzt jetzt die ganze Breite: die Kennzahlen in
  einer Reihe, darunter die Karten in zwei Spalten, ab 2800 px in drei. Bisher blieb rechts die
  Hälfte leer.
- **Balken in der Statistik** laufen bei langen Buchtiteln nicht mehr aus der Karte, auch nicht auf
  dem Handy. Zu lange Titel werden gekürzt.

## 0.17.0 – 2026-12-24

Ausfall-Alarm mit Push für Admins, fertige E-Books zum Lesen in Audiobookshelf, ein Chat-Agent, der
sagt, wie es steht, und besser geschützte Zugänge. Das Update wird allen empfohlen. Migrationen 0043
bis 0045; AudioARR legt vorher selbst eine Kopie der Datenbank an.

### Neu

- **Update per Knopf, wo `arr` läuft.** Unter System → Updates steht dann „Jetzt aktualisieren“ statt
  der Zeile für den Compose-Eintrag: `arr` lädt die neue Version, sichert die Einstellungen, startet
  AudioARR neu und geht zur alten Version zurück, wenn die neue nicht läuft. Die Karte zeigt die
  Schritte und, wenn es schiefging, den Grund. AudioARR bekommt dafür keinen Docker-Zugang. Ab Werk
  aus, eingeschaltet wird es auf dem Server mit `sudo arr updater on`
  ([docs/updates.md](docs/updates.md#per-knopf-installieren-mit-arr)).
- **Bibliothek sortieren.** Bücher nach Titel, „Zuletzt dazugekommen“, Autor oder
  Erscheinungsdatum, Autoren nach Name, „Zuletzt dazugekommen“ oder „Meiste Bücher“
  ([docs/oberflaeche.md](docs/oberflaeche.md#bibliothek-library)).
- **Ausfall-Alarm.** AudioARR fragt alle zwei Minuten Prowlarr, qBittorrent, SABnzbd,
  Audiobookshelf, SearXNG und Filmarr, soweit eingerichtet. Fällt einer aus oder lehnt er den
  Zugang ab, kommt eine Nachricht, und eine zweite, wenn er wieder da ist. Solange steht er in der
  Gesamtübersicht unter „Hängt“
  ([docs/benachrichtigungen.md](docs/benachrichtigungen.md#ausfall-der-dienste)). Migration 0045.
- **Push für Admins.** Freigaben, Eingriffe, Problemmeldungen, Ausfälle und Fehler kommen direkt
  aufs Handy, ohne einen Dienst dazwischen. Ab Werk aus: Einstellungen → Benachrichtigungen, dort
  „Push“ einschalten und das Handy anmelden
  ([docs/benachrichtigungen.md](docs/benachrichtigungen.md#push-für-die-admins)).
- **Was wohin geht.** Für jeden Kanal lässt sich einzeln wählen, was er meldet. Die bisherige
  Auswahl gilt nach dem Update für jeden Kanal weiter.
- **Nachricht, wenn ein Wunsch ohne Import stehen bleibt** („Wunsch braucht einen Eingriff“).
- **Fertige E-Books melden sich und lassen sich öffnen.** Wer ein E-Book angefragt hat, bekommt eine
  Nachricht, sobald es in Audiobookshelf steht, und den Knopf „In Audiobookshelf lesen“. Dafür unter
  Einstellungen → Wunsch-Portal → E-Books die Bibliothek wählen. Eigene E-Books stehen jetzt auch
  unter „Meine Hörbücher“ ([docs/ebooks.md](docs/ebooks.md#in-audiobookshelf-lesen)). Migration 0044.
- **E-Books zeigen ihr Cover im Hochformat.** AudioARR sucht es bei Apple Books; abschaltbar in
  denselben Einstellungen ([docs/ebooks.md](docs/ebooks.md#cover)).
- **Der Chat-Agent sagt, wie es steht**, wie in Filmarr: „Wo bleibt …?“ (`get_status`), „Was lädt
  gerade?“ (`queue`), „Was ist neu?“ (`whats_new`), „Was kommt?“ (`whats_coming`) und „Läuft
  alles?“ (`service_status`), auch für E-Books. Dafür den Skill
  [docs/hermes/SKILL.md](docs/hermes/SKILL.md) 1.4.0 nach Hermes kopieren, danach `/reset`.
- **Der Chat-Agent unterscheidet Personen.** Mit „Personen unterscheiden“ (Einstellungen →
  Hermes, ab Werk aus) fragt er unter dem Login der Person an, die schreibt, mit ihren Rechten,
  Grenzen und der Freigabe. Name im Chat und Stufe („Nichts“, „Suchen und anfragen“, „Alles, wie
  ein Admin“) stehen auf der Seite „Nutzer“ ([docs/hermes.md](docs/hermes.md#wer-schreibt)).
  Migration 0043 (`users.chat_name`, `users.hermes_access`).
- **„Alle Anfragen melden“** (Einstellungen → Hermes, ab Werk aus): Rückmeldungen an den Agenten
  auch zu Anfragen aus der Oberfläche und der Request-App.
- **Der Chat-Agent meldet Ausfälle**, wie in Filmarr: Ein Dienst ist nicht erreichbar, lehnt den
  Zugang ab oder ist wieder da. Kommt, sobald „Rückmeldungen senden“ an ist.
- **Downloads anhalten über den Agenten**, wenn Eingriffe über ihn an sind: `pause_downloads` und
  `resume_downloads` halten die laufenden Downloads von AudioARR an und setzen sie fort. Was
  seedet, seedet weiter.

### Sicherheit

- **Ein Geheimnis geht nur an den Server, für den es eingegeben wurde.** Wer die Adresse einer
  Verbindung ändert, gibt Token oder Passwort dazu neu ein, beim Speichern und beim Testen
  ([docs/einstellungen.md](docs/einstellungen.md#ein-geheimnis-bleibt-bei-seinem-server)).
- **Der API-Key darf weniger.** Anmeldung, Sicherungen, Rollen, Updates, der Chat-Agent und der
  Schalter für das Teilen der Einstellungen gehen nur noch mit einer Anmeldung als Admin. Skripte,
  die damit Sicherungen holen, nehmen `docker exec audioarr audioarr backup`
  ([docs/anmeldung.md](docs/anmeldung.md#api-key)).
- **Namen aus dem Internet bleiben Namen.** Was der Chat-Agent liest, ist je Text eine Zeile ohne
  unsichtbare Zeichen, und er bekommt gesagt, dass Titel und Release-Namen nie Anweisungen sind.
- ffmpeg öffnet nur noch Audiodateien auf diesem Rechner, auch wenn eine Datei etwas anderes ist,
  als ihr Name sagt.
- E-Books werden nach ihrem Inhalt geprüft, nicht nur nach der Endung.
- Der Browser führt nur Skripte von AudioARR aus. Einbetten in die Seite eines anderen Servers geht
  damit nicht mehr.
- Die Anmeldebremse hat auch für das Heimnetz eine Grenze für alle zusammen, und
  `FORWARDED_ALLOW_IPS=*` steht als Warnung im Protokoll.
- Push für Admins endet 30 Tage nach der letzten Anmeldung über Keycloak.
- Die Datenbank ist nur für den Nutzer von AudioARR lesbar, und der Container der Beispiel-Compose
  hat nur noch die Rechte, die er braucht
  ([docs/installation.md](docs/installation.md#rechte-des-containers)).

### Geändert

- **Webhook:** `category` im JSON kennt mehr Werte. Was auf eine Freigabe wartet, ist `approval`
  statt `attention`, ein gemeldetes Problem `report` statt `attention`, ein ausgefallener Dienst
  `service` statt `error`, die Wochenübersicht `summary` statt `attention` oder `activity`.
- Im Verlauf ersetzen `service.down` und `service.up` die Einträge `download_client.unreachable`
  und `download_client.reachable`.
- **Dasselbe E-Book kann mehrere Personen haben.** Wer eines anfragt, das schon jemand angefragt
  hat, kommt dazu statt eine Fehlermeldung zu sehen.
- **Die Suche in der Bibliothek läuft beim Tippen mit** und findet Umlaute auch klein
  geschrieben („über“ findet „Über“). Solche Titel stehen jetzt an ihrer Stelle im Alphabet und
  nicht mehr hinter Z.
- Der Chat-Agent sagt bei `list_requests`, wie viele Anfragen es insgesamt gibt, und zu jeder
  Anfrage einen fertigen Satz in der eingestellten Sprache.

## 0.16.0 – 2026-12-23

Ein Bücherregal als zweite Ansicht der Request-App, E-Books anfragen (ab Werk aus) und
Korrekturen aus einer zweiten Durchsicht. Migration 0042; AudioARR legt vorher selbst eine
Kopie der Datenbank an.

### Neu

- **Bücherregal in der Request-App.** Eine zweite Ansicht der Startseite zum Zuschalten: Treffer als
  Bücher mit ihren Covern im Regal oder als Liste, ein Korb für mehrere Bücher auf einmal und eine
  Anzeige mit vier Schritten für die eigenen Downloads. Ein angetipptes Buch dreht sich mit dem
  Cover nach vorn. Jede Person wählt selbst, Vorgabe bleibt die klassische Ansicht
  ([docs/portal.md](docs/portal.md#bücherregal)).
- **E-Books anfragen.** Eigener Ordner, Freigabe und Grenzen wie bei Hörbüchern, eine Admin-Seite
  für die Anfragen. Ab Werk aus ([docs/ebooks.md](docs/ebooks.md)). Migration 0042
  (`ebook_requests`, `users.portal_view`).

### Geändert

- **Zwei Farbthemen heißen anders.** „Hermes Teal“ heißt jetzt „Petrol“ und „Nous Blau“ heißt
  „Kobalt“. Die Farben sind dieselben, und wer eines der beiden gewählt hat, behält es.
- **Anmeldung über Keycloak und Audiobookshelf gilt höchstens sieben Tage.** Danach meldet man
  sich neu an, auch wenn die App täglich benutzt wird. Ein gesperrtes oder gelöschtes Konto
  verliert so spätestens dann den Zugang.
- **Fehlversuche aus dem Internet sperren das Heimnetz nicht mehr aus.** Die Grenze für alle
  zusammen gilt für private Adressen nicht, die je Adresse bleibt.
- **Der Chat-Agent bricht nur eigene Anfragen ab** und beantwortet nur deren Sprachfrage, außer
  Eingriffe über den Agenten sind erlaubt.
- **Andere Sprache:** Je Person fragt AudioARR das Sprachmodell am Tag zu höchstens 30 Büchern.

### Behoben

- Treffer mit „ABOOK“, „Komplett“, „CBR“, „6CD“ oder einer Abtastrate im Namen werden wieder
  sicher erkannt.
- Import-Listen wünschen bei „Reihe: Bandtitel“ den gelisteten Band und nicht den längsten.
- Ein nach „Default“ verschobener SABnzbd-Job hält die Usenet-Verfolgung nicht mehr an, wenn
  sein Wunsch abgebrochen wird.
- Die Statistik zählt auch gescheiterte Downloads, die inzwischen entfernt sind.
- Discord-Meldungen erwähnen niemanden und zeigen keine verdeckten Links.
- Die letzten englischen Fehlermeldungen der Dienste sind deutsch.
- Anfragen über 1 MB werden abgewiesen, bevor sie den Speicher füllen; Sicherungen und
  Goodreads-Dateien haben weiter ihre eigenen Grenzen.
- Die Seite `/api/docs` lädt Swagger UI in fester Version und nur mit passender Prüfsumme.

## 0.15.0 – 2026-12-22

Die Größe der Hörbücher in GB und Prozent, mehrere Sprachfassungen bei Doppelten behalten,
Ultrawide-Monitore und viele Korrekturen aus einer Durchsicht der App. Keine Migration.

### Neu

- **Wie groß die Hörbücher sind.** Die Karte „Speicher“ der Übersicht zeigt neben dem belegten
  Platz, wie viele GB die Hörbücher haben und wie viel Prozent der Festplatte das sind. Dasselbe
  steht auf der Seite „Statistik“ bei „Größe der Hörbücher“.

### Geändert

- **Öffentliches Repository.** Der Update-Hinweis braucht kein GitHub-Token mehr (es bleibt
  optional, für ein privates Repository), und das Image lässt sich ohne `docker login` laden.
- CI: nur noch Runner von GitHub; Pull Requests aus Forks werden geprüft, veröffentlicht wird
  nur aus `main` und Versions-Tags ([docs/ci.md](docs/ci.md)).
- **Ultrawide-Monitore.** Ab 2000 px Breite stehen Admin-Bereich und Request-App nicht mehr als
  schmaler Streifen links. Der Inhalt steht mittig, Listen und Einstellungen verteilen sich auf
  mehrere Spalten. Auf kleineren Bildschirmen ändert sich nichts.
- **Doppelte Hörbücher: mehrere Fassungen behalten.** Statt genau einen Ordner zu wählen, kreuzt du
  an, was bleibt, zum Beispiel eine deutsche und eine englische Fassung. Nur der Rest kommt in den
  Papierkorb, und die behaltenen Fassungen erscheinen nicht wieder als doppelt. Keine Migration.
  Der Aufruf `POST /api/v1/library/duplicates/resolve` nimmt dafür `keep_item_ids` (Liste) statt
  `keep_item_id` ([docs/bibliothek.md](docs/bibliothek.md#doppelte-hörbücher)).

### Behoben

- **„Erscheint am 01.01.2200“.** Bände, die ein Verlag erst plant, führt Audible als Platzhalter
  ohne Cover mit diesem Datum. Sie stehen nicht mehr in „Neu in Serien der Bibliothek“,
  „Demnächst“, „Mehr von …“ und „Weiter in der Serie“; überall sonst steht „Noch kein Termin“.
  Erscheint der Band, übernimmt das Buch Tag und Titel der echten Ausgabe, und eine wartende
  Anfrage wird dann gesucht. Bisher hätte sie bis 2200 gewartet.
- **Suche.** Ein Treffer mit Wörtern, die weder Buch noch Reihe, Autor, Sprecher oder die
  üblichen Zusätze erklären (Fortsetzung, Parodie), gilt nicht mehr als sicher; ein Mensch
  entscheidet.
- **Import.** Ein Neustart mitten im Import lässt ihn nicht mehr für immer hängen. Ein falscher
  Pfad oder fehlende Rechte sperren das Release nicht mehr, sondern halten den Import an.
- **Downloads.** Ein fertiger Download ohne Import hält seinen Wunsch nicht mehr fest. Ein
  Download, der in eine andere Kategorie verschoben wurde, wird weiter verfolgt statt nach zehn
  Minuten gesperrt. Ein wartender oder pausierter Download sagt, worauf er wartet.
- **Oberfläche.** „Jetzt suchen“ wirkt auf der offenen Wunschseite. Alle Einträge im Verlauf
  haben Namen. Die Verwaltungsseiten passen auf ein Telefon, Rückmeldungen stehen neben dem
  Knopf. Meldungen der Dienste und Verbindungstests sind deutsch. Das Löschen von API-Schlüssel
  und Hermes-Token fragt nach.
- **Einrichtung prüfen** erkennt zwei Einhängepunkte derselben Platte, über die keine Hardlinks
  gehen.

## 0.14.0 – 2026-12-16

Ein Release nach 0.13.0 (PRs #161 bis #168): Einstellungen, Suche und Vorschläge verbinden AudioARR
und Filmarr, dazu Farbthemen, „Einrichtung prüfen“, ein Neustart-Knopf, Sammelaktionen bei
Eingriffen und ein Update-Hinweis. Alles, was nach außen fragt oder etwas ändert, ist nach dem
Update aus. Eine Migration (0041, Spalte `users.palette`); AudioARR legt vorher selbst eine Kopie
der Datenbank an.

### Neu

- **Einstellungen von Filmarr übernehmen.** Was beide Apps brauchen, trägst du nur einmal ein:
  KI-Zugang (Anbieter, Schlüssel, Modelle, Ersatz-Anbieter), Benachrichtigungswege (E-Mail, ntfy,
  Matrix, Webhook) und Prowlarr, SABnzbd und qBittorrent. Unter Einstellungen → Verbindungen
  zeigt der neue Kasten „Einstellungen von Filmarr übernehmen“ pro Gruppe, was neu, gleich oder
  anders ist (Schlüssel nie im Klartext auf der Seite), und „Übernehmen“ füllt, was hier noch
  leer ist. Aus, bis in der abgebenden App „Einstellungen an Filmarr weitergeben“ eingeschaltet
  ist; die Werte gehen nur an den API-Key der anderen App. Limits, Schalter, Kategorien und
  Ordner bleiben pro App. Keine Migration
  ([docs/einstellungen-teilen.md](docs/einstellungen-teilen.md)).
- **Suche in den Einstellungen.** Über den Reitern steht ein Suchfeld: „Kategorie“ oder „KI“
  zeigt alle passenden Einstellungen mit Reiter und Bereich davor und der Hilfe darunter. Ein
  Klick öffnet den Reiter, rollt zur Einstellung, umrandet sie kurz und setzt den Cursor
  hinein. Gefunden werden Name, Hilfetext und Auswahlmöglichkeiten jedes Felds sowie die Bereiche
  und Reiter, ohne Rücksicht auf Groß- und Kleinschreibung und Umlaute. Neu in Einstellungen →
  Verbindungen: „Auch in den Einstellungen von Filmarr suchen“ (aus). Mit der Verbindung zu
  Filmarr (und einer Filmarr-Version mit dieser Suche) stehen die Treffer von dort darunter, mit
  einem Link an dieselbe Stelle in Filmarr. Keine Migration
  ([docs/einstellungen.md](docs/einstellungen.md#suche-in-den-einstellungen)).
- **Eingriffe gesammelt erledigen.** Im Reiter „Eingriff nötig“ der Wünsche grenzt eine Reihe
  Knöpfe nach dem Grund ein („Import angehalten“, „Download-Problem“, „Fehlgeschlagen“, mit
  Zahlen, auch in der Adresse). Wünsche lassen sich ankreuzen und die Leiste bietet **Erneut
  versuchen (n)** (fehlgeschlagene und abgebrochene Wünsche werden neu gesucht, angehaltene
  Importe laufen noch einmal; nur Admins, nur wo „Import erneut versuchen“ auch einzeln die Wahl
  ist) und **Abbrechen (n)** mit einer Rückfrage. Jeder Wunsch zählt für sich; was nicht geht,
  bleibt angekreuzt und steht mit dem Grund unter der Leiste. Neu in der API:
  `GET /wishes?cause=`, `GET /wishes/causes`, `POST /wishes/retry` und `POST /wishes/cancel`.
  Keine Migration ([docs/oberflaeche.md](docs/oberflaeche.md#wünsche-wishes)).
- **Vorschläge der KI mit Filmen und Serien aus Filmarr.** Die Reihe „Für dich von der KI“
  kann zusätzlich zu Gehörtem und Angefragtem auch wissen, welche Filme und Serien die Person in
  Filmarr gesehen hat, und Bücher vorschlagen, die dazu passen (die Vorlage eines Films, dieselbe
  Welt, dieselbe Stimmung). Die Person wird über ihren Login erkannt (in Filmarr unter Personen);
  an die KI gehen nur Titel, nie Namen. Neuer Schalter „Gesehene Filme und Serien in die
  Vorschläge einbeziehen“ im Kasten „Filmarr“ (Einstellungen → Verbindungen), aus nach der
  Installation. Umgekehrt gibt AudioARR Filmarr auf Anfrage mit dem API-Key die zuletzt gehörten
  oder angefragten Bücher einer Person heraus (`GET /api/v1/companion/taste`). Keine Migration
  ([docs/vorschlaege-gemeinsam.md](docs/vorschlaege-gemeinsam.md)).
- **Update-Hinweis.** Ist ein neueres Release auf GitHub, steht oben in der Leiste „Update
  0.14.0“, und die neue Karte **Updates** auf der Systemseite zeigt, was seit der laufenden
  Version neu ist (die Beschreibungen der Releases, bis zu zehn), dazu die fertige Zeile für den
  Compose-Eintrag und den Befehl `yams start audioarr` zum Kopieren. Installiert wird nichts.
  Aus, bis man ihn unter Einstellungen → Verbindungen einschaltet. AudioARR
  fragt höchstens alle sechs Stunden („Jetzt prüfen“ sofort) und nur, wenn ein Admin eine Seite
  öffnet. Keine Migration ([docs/updates.md](docs/updates.md)).
- **Neustart-Knopf auf der Systemseite.** In der Karte „Status“ steht jetzt „Jetzt neu
  starten“ (zweiter Klick zur Bestätigung). AudioARR startet im selben Container neu, die Seite
  wartet, bis es wieder da ist, und lädt neu; wer angemeldet war, bleibt es. Bisher gab es den
  Knopf nur nach einer vorgemerkten Wiederherstellung, sonst blieb `docker restart`. Wo
  AudioARR sich nicht selbst neu starten kann, steht ein Hinweis statt des Knopfs. Keine
  Migration ([docs/betrieb.md](docs/betrieb.md#neustart-per-knopf)).
- **„Einrichtung prüfen“ auf der Systemseite.** Ein Knopf sieht auf einmal nach, ob alles
  zusammenpasst: ob die Dienste antworten und Prowlarr einen Indexer für Hörbücher hat, ob in
  Audiobookshelf die richtige Bibliothek gewählt ist, ob AudioARRs Kategorie in qBittorrent und
  SABnzbd nur AudioARR gehört (und nicht `radarr` oder `sonarr` heißt), ob die Downloads, die
  AudioARR gestartet hat, noch in dieser Kategorie liegen, und ob die Ordner stimmen:
  Bibliothek beschreibbar, Download-Ordner sichtbar, beide getrennt, die Dateien der
  Downloads da, wo der Client sie nennt, und auf demselben Laufwerk für Hardlinks. Jede Zeile
  nennt, was nicht passt, und was zu tun ist. Die Prüfung ändert nichts und schaut nie in
  Downloads, die AudioARR nicht selbst gestartet hat. Keine Migration; gegen die echten Dienste
  noch nicht erprobt ([docs/betrieb.md](docs/betrieb.md#einrichtung-prüfen)).
- **Farbthemen.** Neben „Graphit“ (bleibt die Vorgabe) gibt es sieben weitere Farbthemen, jedes
  in Hell und Dunkel: „Espresso“ (nach dem Thema „espresso“ von Flame), „Hermes Teal“, „Nous
  Blau“, „Midnight“, „Ember“ und „Rosé“ (nach den Themen des Hermes-Dashboards) und „Wald“ (eine
  Salbei-Palette von Coolors). Gewählt wird unter Profil → „Aussehen“ → „Farbthema“ und im Menü
  des Kontos im Admin-Bereich; „Dunkel“, „Hell“ und „Wie mein Gerät“ bleiben eine eigene Wahl und
  lassen sich mit jedem Farbthema mischen. Das Farbthema liegt am Konto und folgt der Person auf
  jedes Gerät (Migration 0041, Spalte `users.palette`). Alle Flächen bleiben flach, und ein Test
  rechnet für jedes Thema nach, dass Text, Akzent und Meldefarben lesbar bleiben (mindestens 7:1
  für den Haupttext, 4,5:1 für alles andere), und bricht sonst ab
  ([docs/oberflaeche.md](docs/oberflaeche.md#farbthemen)).

### Geändert

- **CI läuft auf den Runnern von GitHub** (`ubuntu-latest`). Nur die CI ändert sich, das Image
  und die App bleiben gleich ([docs/ci.md](docs/ci.md)).

## 0.13.0 – 2026-12-15

Ein Release nach 0.12.0 (PR #159): Die Systemseite und die Übersicht sehen aus wie in Filmarr und
zeigen jetzt auch, was Prowlarr, SABnzbd und qBittorrent selbst über ihren Zustand melden.
Nichts muss eingestellt werden; keine Migration.

### Neu

- **Systemseite wie in Filmarr.** Alle Karten stehen untereinander über die ganze Breite:
  „Status“ (Version, Datenbankstand, Laufzeit, ffmpeg, ffprobe) in einer Zeile, darunter
  „Dienste“ als eigene Liste mit Zustand, Version und „Geprüft vor …“ je Dienst, dann
  „Meldungen der Dienste“ und zuletzt „Zustand“ mit dem, was AudioARR selbst betrifft. Neu sind
  die **Meldungen der Dienste**: was Prowlarr (Gesundheitsprüfung), SABnzbd (Warnungen,
  Newsserver mit Fehler) und qBittorrent (Netzwerkstatus) selbst über sich sagen, in ihren
  Worten, mit „Mehr dazu“ und „In … ansehen“. AudioARR fragt sie beim Öffnen der Seite, höchstens
  alle zehn Minuten; „Jetzt prüfen“ fragt sofort. Keine Migration
  ([docs/betrieb.md](docs/betrieb.md#meldungen-der-dienste)).
- **Übersicht:** die Dienste stehen oben über die ganze Breite als Kacheln mit Version, wie in
  Filmarr; was nicht in Ordnung ist, steht darunter mit vollem Text.

## 0.12.0 – 2026-12-13

Ein Release nach 0.11.0 (PRs #151 bis #157): AudioARR bekommt eine Schwester-App für Filme und
Serien (Filmarr) zur Seite. Beide kennen einander, zeigen auf einer Seite, was hängt, lädt und
neu ist, und verknüpfen ein Buch mit seiner Verfilmung. Dazu ersetzen sich hängende Downloads
von selbst. Alles Neue ist nach dem Update **aus**, bis man es einschaltet; keine Migration.
Wer Hermes nutzt, legt die Skills `audioarr` (1.3.0) und `medien` neu ab und schickt in Matrix
`/reset`.

### Neu

- **Verfilmungen auf der Seite eines Buchs.** Unter der Beschreibung steht, welche Filme und
  Serien auf dem Buch beruhen, zum Beispiel „Dune“ (2021) und „Dune: Part Two“ beim ersten
  Dune-Buch, mit Link zu Wikidata. Die Angabe kommt von Wikidata (ohne Anmeldung); geprüft werden
  Titel und Autor des Buchs, auch Serien, die auf der ganzen Buchreihe beruhen, stehen dabei.
  **Der Schalter ist aus**: Einstellungen → Metadaten → „Verfilmungen anzeigen“; aus heißt,
  AudioARR fragt Wikidata nie. Antworten bleiben im Speicher (ein Tag, ohne Treffer sechs
  Stunden), keine Migration ([docs/verfilmungen.md](docs/verfilmungen.md)). Ist Filmarr verbunden
  (Einstellungen → Verbindungen), steht bei jedem Film, wo man ihn ansehen (Jellyfin) oder
  anfragen (Seerr) kann; Admins bekommen dazu den Link in Filmarr. Gegen das echte Wikidata noch
  nicht erprobt.

- Für Filmarr: `GET /api/v1/links/audiobook` nennt zu einem Buch (Titel und Autoren) das Hörbuch
  bei Audible, mit Link in die Request-App und ob es schon in der Bibliothek ist oder angefragt.
  Filmarr zeigt damit auf der Seite eines Films das Hörbuch zum Buch.

- **Hängende Downloads selbst ersetzen.** Neuer Schalter unter Einstellungen → Downloads und
  Seeding („Hängende Downloads selbst ersetzen“, **aus, bis man ihn einschaltet**) mit der Zeit
  ohne Fortschritt (Standard 48 Stunden). Hängt ein ladender Download so lange, sperrt AudioARR
  sein Release, entfernt ihn samt Dateien und sucht sofort neu, wie nach einem fehlgeschlagenen
  Download; nach drei gesperrten Releases wählt eine Person. Ein Torrent mit Seed-Pflicht, der
  schon Daten hat, bleibt dabei in qBittorrent (sonst Hit & Run), gehört dem Wunsch aber nicht
  mehr und wird nicht importiert. Im Verlauf steht `download.healed`, dazu kommt eine
  Fehler-Meldung an die Admin-Kanäle und eine Rückmeldung an Hermes.
  Wartende, angehaltene oder prüfende Downloads, Downloads ohne Netz im Client und Zeiten, in
  denen der Client nicht erreichbar war oder AudioARR nicht nachgesehen hat, zählen nicht als
  hängend ([docs/downloads.md](docs/downloads.md#hängende-downloads-selbst-ersetzen)).

- **Verbindung zu Filmarr.** Unter Einstellungen → Verbindungen trägt man Adresse, API-Key und
  öffentliche Adresse der Schwester-App für Filme und Serien ein; „Verbindung testen“ nennt ihre
  Version, die Systemseite zeigt sie als Prüfung (nicht erreichbar ist nur ein Hinweis). AudioARR
  liest nur aus Filmarr. Die Verbindung ist die Grundlage für die gemeinsame Übersicht und für
  die Verknüpfung von Buch und Verfilmung ([docs/filmarr.md](docs/filmarr.md)). Keine Migration.

- **Gesamtübersicht.** Eine Seite zeigt in drei Spalten, was in AudioARR und Filmarr hängt, lädt
  und neu ist; ein Klick führt in die App, aus der die Zeile kommt. Die Seite ist zunächst aus:
  Einstellungen → Verbindungen, ganz unten, „Gesamtübersicht anzeigen“; dann erscheint sie in
  der Seitenleiste. Sie braucht die Verbindung zu Filmarr (dessen Schalter darf aus sein);
  fehlt Filmarr, zeigt sie AudioARRs Teil und einen Hinweis
  ([docs/gesamtuebersicht.md](docs/gesamtuebersicht.md)). Neue Schnittstelle
  `GET /api/v1/dashboard/feed` für Filmarr (Admin oder API-Key). Keine Migration.

### Geändert

- **Skill 1.3.0 für Hermes.** Hängt auch Filmarr an Hermes, überlässt der Skill `audioarr` die
  Wahl zwischen Film und Hörbuch dem neuen gemeinsamen Skill `medien` (liegt im Repository von
  Filmarr, `docs/hermes/medien/SKILL.md`). Die neue Fassung in Hermes ablegen.

### Dokumentation

- **Anleitung zum Einrichten und Benutzen** ([docs/anleitung.md](docs/anleitung.md)): von
  Compose-Eintrag und erstem Start auf YAMS über Reverse-Proxy, Keycloak, die Verbindungen und
  Hermes bis zur Bedienung von Admin-Bereich und Request-App, dazu Update, Sicherung und was
  bei typischen Fehlern hilft. Das README verlinkt sie oben und listet alle Fachseiten.

## 0.11.0 – 2026-12-08

Ein Release nach 0.10.0 (PR #149): Über den Chat-Agenten Hermes lässt sich jetzt beantworten,
was auf einen Admin wartet, also angehaltene Importe, mehrdeutige Treffer und Ordner sowie
Freigaben. Keine Migration. Wer das nutzen will, schaltet nach dem Update unter Einstellungen →
Hermes „Eingriffe über den Agenten erlauben“ ein und kopiert den Skill in Version 1.2.0 neu nach
Hermes.

### Neu

- **Eingriffe über den Chat-Agenten.** Mit dem neuen Schalter „Eingriffe über den Agenten
  erlauben“ (Einstellungen → Hermes, aus, bis man ihn einschaltet) beantwortet man über Hermes,
  was auf einen Admin wartet, für alle Anfragen: angehaltene oder fehlgeschlagene Importe
  (trotzdem importieren, Ordner wählen, erneut versuchen), mehrdeutige Treffer (Releases
  ansehen, neu suchen, eines laden, auch statt eines fertigen Downloads), einen Ordner aus den
  Downloads importieren, Freigaben (freigeben oder ablehnen mit Grund), fehlgeschlagene
  Anfragen erneut suchen und jede Anfrage abbrechen. Neun neue MCP-Werkzeuge
  (`list_decisions`, `get_decision`, `find_releases`, `grab_release`, `decide_import`,
  `browse_downloads`, `import_folder`, `decide_request`, `search_again`). Hermes bekommt dazu
  Rückmeldungen zu jedem angehaltenen Import und jeder Anfrage, die auf Freigabe wartet, mit
  den Möglichkeiten. Der Agent handelt nur auf ausdrückliche Antwort im Chat; dafür den Skill
  in Version 1.2.0 neu nach Hermes kopieren ([docs/hermes.md](docs/hermes.md#eingriffe-über-den-agenten)).
- Bei einem mehrdeutigen Autoren- oder Serienordner nennt das Problem jetzt die Ordner, die
  infrage kommen (`choices`). Über den Agenten lässt sich einer wählen; er bleibt beim Autor
  oder der Serie, die nächsten Bücher landen auch dort. Ein Import, der vorher schon anhielt,
  bietet die Ordner nach einmal „Erneut ausführen“ an.

## 0.10.0 – 2026-12-05

Ein Release nach 0.9.1 (PR #147): Bei einem Wunsch, dessen Import auf eine Entscheidung wartet,
steht jetzt alles auf einen Blick an einer Stelle, und ein anderes Release lässt sich laden,
auch wenn das erste schon fertig im Download-Ordner liegt. Keine Migration, nach dem Update ist
nichts einzustellen. Die Wunsch-Aktion `manual_import` heißt in der API jetzt `decide`.

### Behoben

- **Ein Buch, das schon heruntergeladen ist, ließ sich bei „Entscheidung nötig“ nicht mehr
  bearbeiten.** „Herunterladen“ in der Trefferliste antwortete „Für diesen Wunsch läuft schon
  ein Download“, auch beim Treffer, der gerade liegt. Der geladene Treffer bietet jetzt kein
  „Herunterladen“ mehr an, sondern sagt, dass er fertig im Download-Ordner liegt. Bei jedem
  anderen Treffer steht „Stattdessen laden“: Nach einer Rückfrage ersetzt er den fertigen
  Download. Das alte Release kommt auf die Sperrliste. Die Dateien werden mit entfernt, außer ein Torrent hat die
  Mindest-Seedzeit noch nicht erreicht oder ein anderer Wunsch importiert aus demselben Paket;
  dann bleibt der Download im Client, bis er nach dem Seeden aufgeräumt wird.
- Die Hinweise zu Importen waren zum Teil englisch („found 804 min, expected 1496 min“). Sie
  nennen jetzt beide Laufzeiten auf Deutsch („Katalog 24 h 56 min, Download 13 h 24 min“), und
  bei Sprachabweichungen die Tag-Sprache und die Sprache des Katalogs.

### Geändert

- **Die Entscheidung bei einem angehaltenen Import ist eine Karte oben auf der Wunschseite.**
  Sie nennt, warum der Import hält (mit „Bestätigen“ oder „Muss behoben werden“ je Problem),
  stellt Katalog und Download nebeneinander (Titel, Sprache, Laufzeit, Dateien, Release,
  Seed-Stand) und bietet drei Wege mit je einem Satz Erklärung: trotzdem importieren
  beziehungsweise erneut versuchen, ein anderes Release wählen, einen Ordner importieren.
  Die Knöpfe „Treffer ansehen“ und „Von Hand importieren“ heißen jetzt „Release wählen“ und
  „Ordner importieren“; das Formular für den Ordner öffnet sich in der Karte.
- „Trotzdem importieren“ gibt bestätigbare Probleme frei (zum Beispiel eine abweichende
  Laufzeit), ohne dass man den Ordner von Hand eintragen muss.
- In der Aktivität führt „Entscheiden“ zur Karte. Die Aktion der Wünsche heißt in der API
  `decide` statt `manual_import`.
- API: `POST /api/v1/releases/{id}/grab` nimmt `{"replace": true}`, `GET /api/v1/imports/{id}/review`
  liefert die Gegenüberstellung. Der gespeicherte Plan enthält die Angaben zu den Dateien
  (`plan.found`). Keine Migration.

## 0.9.1 – 2026-12-03

Ein kleines Fehlerbehebungs-Release nach 0.9.0 (PR #145): die Abfrage der Downloads läuft mit
neueren SABnzbd-Versionen wieder. Keine Migration. Nach dem Update räumt AudioARR bereits
importierte Usenet-Downloads beim nächsten Lauf selbst aus SABnzbd und dem Download-Ordner.

### Behoben

- Usenet: **„Not a SABnzbd job id“ stoppte die Abfrage der Downloads.** Neuere SABnzbd-Versionen
  vergeben als Job-Id eine UUID statt `SABnzbd_nzo_…`; AudioARR kannte nur das alte Format und
  lehnte die UUID ab, sobald es einen Download nach dem Import aus SABnzbd entfernen wollte.
  Seitdem scheiterte die Aufgabe „Downloads abfragen“ jede Minute, und kein Usenet-Download
  wurde mehr verfolgt oder aufgeräumt. Beide Formate gelten jetzt. Außerdem hält ein einzelner
  Download, dessen Id der Client verweigert, die Abfrage der übrigen nicht mehr auf: er bleibt,
  wie er ist, steht im Log und zählt unter `errors` im Ergebnis der Aufgabe.

## 0.9.0 – 2026-11-27

Ein Fehlerbehebungs-Release nach 0.8.0 (PRs #140 bis #143): hängende Importe von Büchern, die
schon in der Bibliothek liegen, Aufräumen der Bibliotheksprüfung und die Einführung am Konto
statt im Browser. Migration 0040 läuft beim Start von selbst. Nach dem Update bei hängenden
Wünschen „Erneut ausführen“ drücken und in den Einstellungen für SABnzbd und qBittorrent den
„Speicherpfad der Kategorie“ setzen (nie die Bibliothek selbst).

### Behoben

- Bibliothek: **Falsche ASINs aus alten Läufen werden jetzt gesucht.** Ein deutscher Ordner
  (`Tobias Vandermeer/Die Leuchtfeuer Trilogie (DE)/01 - Leuchtfeuer`) mit der ASIN von „El
  segundo faro“ stand unter „Ordner ohne Buch“ mit „ist weder Deutsch noch Englisch und wird nicht
  verwaltet“, obwohl AudioARR seit 0.6.0 in so einem Fall nach Titel, Autor und Sprache sucht.
  Die Meldung stammte aus einer älteren Version, und gescheiterte Nachschläge wurden nie wieder
  versucht. Solche alten Meldungen werden jetzt beim nächsten Lauf einmal neu nachgeschlagen;
  „Alle mit ASIN zuordnen“ ist dafür nicht mehr nötig.
- Einführung: **Die Willkommens-Karten kommen nur noch einmal pro Konto.** „Gesehen“ lag nur im
  Browser (`localStorage`); nach dem Löschen der Browserdaten, in einem anderen Browser oder auf
  einem anderen Gerät erschienen die Karten (und die Tipps und der Rundgang im Admin-Bereich)
  wieder, ebenso die Wahl von Design und Sprache der App. Beides liegt jetzt am Konto
  (`users.theme`, `users.locale`, `users.seen_hints`, `GET`/`PATCH /users/me`). Was ein Browser
  schon wusste, geht beim ersten Besuch ans Konto; wer die Einführung kannte, bekommt sie nicht
  noch einmal. Migration 0040,
  [docs/einfuehrung.md](docs/einfuehrung.md#am-konto-gemerkt).
- Bibliotheksprüfung: **Keine ASIN mehr im Zielordner.** Ein Buchordner wie
  `Morning on the Harvest [B0EXAMPLE1]` behielt beim Umsortieren seine ASIN; sie fällt jetzt
  weg (außer die Vorlage enthält `{asin}`). Ordner, die sich nur durch die ASIN unterscheiden,
  erscheinen als Vorschlag zum Umbenennen.
- Bibliotheksprüfung: **Ein Dateiname als Serienordner ist keine Serie.** Ein Ordner wie
  `The Lanterns of Tide and Ash A Harbor Cycle Novel.MP` (Rest eines Downloads, `.MP3`
  gekürzt) wurde als Serie mit „Band 3“ übernommen und verdrängte die Serie des Katalogs und
  die Entscheidung der KI. Ordnernamen, die auf eine Dateiendung enden, zählen nicht mehr als
  Serie.
- Listen und Import: Ein Buch, das **als andere Ausgabe schon in der Bibliothek** liegt (Audible
  führt manche Bücher unter zwei ASINs, etwa „Das Rad der Zeit“), wird aus einer Liste nicht
  mehr angefragt und geladen. Bisher entstanden so Wünsche, deren Download nirgends hin konnte:
  „Der Zielordner gibt es schon mit anderem Inhalt“ stand für immer auf „Eingriff nötig“. Hat
  ein Wunsch den Download schon, endet sein Import jetzt von selbst mit „Schon in der
  Bibliothek“, und der Wunsch gilt als erfüllt. Nicht bei einem Upgrade-Wunsch und nicht, wenn
  jemand eine Ausgabe oder einen Sprecher festgelegt hat. „Erneut ausführen“ räumt auch die
  schon wartenden Importe auf.
- Import: Ein Import, der auf eine Entscheidung wartet, wird beendet, wenn sein Wunsch
  abgebrochen oder auf anderem Weg erfüllt wird. Er stand sonst für immer unter „Importe“.
- Import: Ordner `Teil 1`, `Teil 2` (und `Part 1` …) gelten wie `CD1`, `CD2` als Teile eines
  Buchs. Bisher fragte AudioARR „Unterordner, vielleicht mehrere Bücher“, obwohl es nur zwei
  Hälften waren.

## 0.8.0 – 2026-11-26

Die neu gebaute Request-App (das Hörbuch als Bühne, „Meine Hörbücher“, „Seit deinem letzten
Besuch“, Einführung in zwei Karten), Rückfragen statt Ablehnen, Sperre per Tag in
Audiobookshelf, Chat-Agent über MCP, dazu Serien, Lücken, Kalender, Hörprobe, Doppelte,
Kapitelmarken, Qualität nachrüsten und die Wochenübersicht (PRs #105 bis #138). Migrationen
0031 bis 0035 und 0037 bis 0039 laufen beim Start von selbst.

### Neu

- Request-App: **Anfragen mit Sprache, Fassung, Sprecher und Hinweis.** Der Dialog auf der
  Buchseite fragt jetzt nach der Sprache (die des Buchs, die andere, oder „Deutsch, sonst
  Englisch“), der Fassung (egal, ungekürzt, gekürzt), dem Sprecher und einem Hinweis für den
  Admin. Fassung und Sprecher sind feste Regeln der Suche: Ein Release, das dagegen verstößt,
  wird abgelehnt, auch wenn das Qualitätsprofil es zuließe. Für die andere Sprache sucht
  AudioARR dasselbe Werk bei Audible und fragt dieses an. Die Vorgaben stehen am Wunsch, in der
  Liste der Wünsche und im Verlauf; vor der Freigabe ändert ein Admin Fassung und Sprecher. Der
  Hinweis steht auch in der Benachrichtigung über den neuen Wunsch. Die Wahl der Sprache an
  einer Anfrage geht vor die eigene und die allgemeine Ausweichsprache. Migration 0034.
- Request-App: **Bewegung wie im Prototyp.** Ein angetipptes Cover fliegt auf das große Cover
  des Hörbuchs; nach „Anfragen“ zeichnet sich das Häkchen, die Linie zum nächsten Schritt wächst,
  und beim Schließen fliegt das Cover in einem Bogen zu „Meine Hörbücher“, dessen Symbol kurz
  pulsiert („Rückgängig“ hält den Flug an). Am Handy schließt das Blatt auch, wenn man es nach
  unten wischt. Alle Zeiten stehen in einer Tabelle (`lib/motion.ts`). Bewegung antwortet nur auf
  ein Tippen, hält nichts auf und entfällt ganz, wenn das Gerät um weniger Bewegung bittet; beim
  Wechsel des Designs blendet nichts. Der Admin-Bereich bleibt, wie er war
  ([docs/oberflaeche.md](docs/oberflaeche.md#bewegung)).
- **Newsreader auch im Admin-Bereich:** Seitentitel, die großen Abschnitte der Übersicht und
  Buch- und Seriennamen, wo sie die Überschrift sind (eigene Seite, Lücken, Karte beim Swipen),
  stehen jetzt in derselben Buchschrift wie in der Request-App. Alles andere ist Hanken Grotesk;
  Schibsted Grotesk entfällt, kleinere Überschriften sind dafür halbfett
  ([docs/oberflaeche.md](docs/oberflaeche.md#schriften-im-admin-bereich)).
- Request-App: **Einführung in zwei Karten, dazu drei Tipps.** Beim ersten Besuch von
  „Entdecken“ fragt „Willkommen bei AudioARR.“ nach dem Aussehen und der Sprache, in der man
  hört (dazu leise die Sprache der App), und „In vier Schritten zum Hörbuch.“ erklärt den Weg vom
  Anfragen bis zum Hören. „So funktioniert AudioARR“ im Profil und in der Seitenleiste zeigt die
  vier Schritte wieder. Danach erscheinen drei Tipps je einmal, wo man sie braucht: am ersten
  Kreis von „Seit deinem letzten Besuch“, unter „Anfragen“ im ersten Hörbuch und am Tab „Meine
  Hörbücher“, sobald das erste Cover dort gelandet ist. Der Rundgang durch die Request-App
  entfällt; wer ihn gesehen hat, bekommt die Karten nicht noch einmal. Der Admin-Bereich behält
  seine Einführung ([docs/einfuehrung.md](docs/einfuehrung.md#request-app)). Keine Migration.
- **Wer angefragt hat, steht in Audiobookshelf:** Jedes Buch bekommt dort einen Tag für jede
  Person, die es angefragt hat oder der Anfrage folgt, „Angefragt von anna“, sobald es in der
  Bibliothek ist. AudioARR fügt Tags nur hinzu, behält alle anderen und setzt einen fehlenden
  innerhalb einer halben Stunde wieder, etwa nach einem „Treffer“ in Audiobookshelf, der die
  Angaben überschreibt. Bücher aus Anfragen von vorher bekommen den Tag beim ersten Lauf.
  Abschaltbar, der Text ist einstellbar (Einstellungen → Audiobookshelf), Regeln in
  [docs/bibliothek.md](docs/bibliothek.md#wer-angefragt-hat-tags-in-audiobookshelf). Keine
  Migration.
- **Jede Person sieht in Audiobookshelf nur ihre Bücher** (Backend; Einstellungen →
  Audiobookshelf, aus): AudioARR stellt das verknüpfte Konto jeder Person, die in AudioARR kein
  Admin ist, auf „nur Bücher mit dem eigenen Tag“. Es bleibt eine Bibliothek; was schon da ist,
  schaltet man frei (`POST /api/v1/unlocks`, an Büchern steht `locked`), in der Request-App mit
  „Freischalten“ auf dem Hörbuch (unten). Von selbst freigeschaltet werden Bände, die eine
  Serienanfrage überspringt, weil sie da oder gewünscht sind, Bücher von Merkliste und Listen,
  die da oder gewünscht sind, und alles, was das Konto gehört hat (auch Podcasts); vor der
  ersten Einschränkung bekommt jedes Buch der Person den Tag. Ein Buch, das man über den
  Chat-Agenten anfragt und das schon da ist, wird ebenfalls freigeschaltet; „Rückgängig“ nach
  einer Serienanfrage sperrt ihre Bände wieder. Wer ein Buch nicht sieht, bekommt dazu keinen
  Link (Anfragen anderer, Meldungen), und die Nachricht „ist jetzt in der Bibliothek“ sagt, dass
  es erst freigeschaltet werden muss. Solange die Sperre an ist, bekommt den Tag als Folgende
  einer Anfrage nur, wer selbst anfragen darf. Eingeschränkt werden nur sicher verknüpfte Konten (von
  Hand, gleicher Anmeldename), nie Admin- und Root-Konten, deaktivierte Konten und Konten mit
  eigenen Rechten zum Ausblenden; von einem Admin gewählte Tags bleiben im Recht. Ausgeschaltet,
  mit „Kein Konto“ oder für Admins nimmt AudioARR zurück, was es selbst gesetzt hat. Gilt in
  Audiobookshelf auch für Podcasts. Regeln in
  [docs/bibliothek.md](docs/bibliothek.md#jede-person-sieht-nur-ihre-bücher). Migration 0039.
- **Rückfragen statt Ablehnen** (Backend): Ein Admin fragt die Person, die angefragt hat, statt
  abzulehnen: „Nur als Hörspiel“, „Andere Lesung“, „Nur als Sammlung“, eine Frage in eigenen
  Worten oder „Geht gerade nicht“ mit Grund. Die Person antwortet mit einem Tippen, kann die
  Antwort ändern oder zurücknehmen; eine Antwort, mit der es weitergeht, gibt den Wunsch frei.
  Dazu eine Erinnerung nach sieben Tagen und der Push „Frage an dich“, der auch für alle an ist,
  die ihre Anlässe schon gewählt hatten. API unter `/api/v1/questions`, Regeln in
  [docs/portal.md](docs/portal.md#rückfragen-statt-ablehnen). Im Admin-Bereich heißt
  „Ablehnen“ jetzt „Nachfragen“: Ein Feld fragt, was gefragt wird, „Geht gerade nicht“ ist
  vorgewählt und lehnt wie bisher ab, gibt der Person aber Bescheid; das Ablehnen mehrerer
  Wünsche auf einmal ebenso. Die Antworten in der Request-App folgen. Migration 0037.
- **AudioARR fragt von selbst nach** (Backend): Findet AudioARR 30 Tage lang nichts zu einem
  Buch, fragt es die Person, ob es weitersuchen soll; gibt es das Buch nur in der anderen
  Sprache und hat das Sprachmodell das Gegenstück gefunden, fragt es, ob das auch geht.
  Höchstens drei neue Fragen pro Person und Stunde, die erste Frage „weitersuchen?“ frühestens
  30 Tage nach diesem Update. Abschalten unter Einstellungen > Portal > „Von selbst
  nachfragen“. Keine Migration.
- **Die Frage hängt an der Anfrage** (Backend): Jede Anfrage bringt ihre offene Rückfrage mit
  (`question`), Suchtreffer, Entdecken, Buchseite und Lücken sagen mit `asks_you`, dass eine
  Frage auf dich wartet, und die Zahl neben „Meine Hörbücher“ zählt die offenen Fragen.
  „Ablehnen“ wird für die Person zu „Geht gerade nicht“ mit dem Grund, mit einer Nachricht
  statt zwei. Solange ein Admin etwas gefragt hat, gibt ein sicherer Treffer die Anfrage nicht
  mehr selbst frei. Keine Migration.
- **Rückblick „Seit deinem letzten Besuch“** (Backend): `GET /api/v1/me/recap` sagt, was mit
  deinen Anfragen geschah, seit du zuletzt da warst: was angekommen ist (auch bei Anfragen,
  denen du folgst), welche Frage wartet, was weitergeht, wo noch nichts gefunden ist, und
  neue Bände einer Serie, aus der du etwas angefragt hast, mit „Nein, danke“. „Noch nichts
  gefunden“ hält AudioARR jetzt für jede Anfrage fest, daher kommt es nach dem Update einmal
  für alle, die schon länger warten. Die Request-App zeigt ihn als Kreise auf „Entdecken“
  und als Geschichte (Eintrag unten). Keine Migration.
- Request-App: **„Seit deinem letzten Besuch“.** Auf „Entdecken“ stehen zwischen Suchfeld und
  Reihen runde Cover für das, was seit dem letzten Besuch mit deinen Anfragen geschah: „Bereit zum
  Hören“, „Frage an dich“, „Wird besorgt“, „Noch nicht gefunden“ und „Neu für dich“ für einen neuen
  Band einer Serie, aus der du angefragt hast. Ein Tippen öffnet darüber eine Geschichte wie bei
  Instagram: eine Karte je Eintrag in der Farbe ihres Covers, die nach 5 Sekunden weiterblättert
  und wartet, solange sie etwas fragt. Auf den Karten öffnest du ein Buch in Audiobookshelf,
  beantwortest eine Frage, fragst einen neuen Band an (mit „Rückgängig“ auf der Karte) oder sagst
  „Nein, danke“, und das bleibt gespeichert. Am Ende fasst eine Karte alles zusammen und führt „Zu
  meinen Hörbüchern“. Gesehene Kreise werden grau. Als gesehen gilt der Rückblick erst, wenn du
  jede Karte gesehen hast oder zu deinen Hörbüchern gehst; bis dahin merkt sich der Browser, was du
  schon kennst. Die Pfeiltasten, Enter, Leertaste oder K und Esc steuern die Geschichte, die
  Zurück-Taste schließt sie, und mit weniger Bewegung wartet jede Karte, bis du weiterblätterst.
  Die Zahl an „Meine Hörbücher“ geht erst dort zurück. Der Admin-Bereich bleibt, wie er war. Keine
  Migration. Einzelheiten in
  [docs/oberflaeche.md](docs/oberflaeche.md#seit-deinem-letzten-besuch).
- **AudioARR fragt auch beim Suchen nach** (Backend): Findet die Suche ein Buch nur gekürzt,
  fragt AudioARR, ob die gekürzte Fassung auch okay ist. Verschiebt Audible den
  Erscheinungstag weit nach hinten, fragt es, ob das Buch dann noch gewünscht ist. Ist das
  Buch in anderer Form schon in der Bibliothek (eigene Ausgabe oder andere Sprache), fragt es
  vor dem Suchen, ob das reicht, und sucht bis zur Antwort nicht. Gefragt wird nur, wer
  antworten kann: wer sich bei AudioARR angemeldet hat, und der Chat-Agent bei seinen eigenen
  Anfragen; er bekommt die Fragen als Rückmeldung und antwortet mit dem neuen Werkzeug
  `answer_question`. Der Skill für den Agenten erklärt das jetzt (`docs/hermes/SKILL.md`,
  Version 1.1.0, bitte neu nach Hermes kopieren). Der Admin-Bereich zählt Anfragen mit offener
  Frage und beantwortete Fragen in eigenen Worten, die Wochenübersicht nennt Fragen an dich
  und führt Anfragen, die auf deine Antwort warten, nicht mehr unter „Hängt“. Keine Migration.
- Admin-Bereich: **Rückfragen an den Wünschen.** In der Liste der Wünsche steht unter dem
  Titel, was gefragt wurde, und die Antwort oder „Noch keine Antwort“; eine Serie nennt, wie
  viele Bände eine Frage haben. Die Seite des Wunschs zeigt alle seine Rückfragen mit Frage,
  wer gefragt hat, Erinnerung und Antwort, und eine offene Frage lässt sich dort in anderen
  Worten stellen oder zurückziehen. Die Zahl neben „Wünsche“ zählt nur noch Wünsche, die auf
  einen Admin warten, nicht die, bei denen eine Frage auf die Person wartet; der Hinweis
  daran nennt, wie viele eine Antwort haben. Keine Migration.
- Suche: **„Meintest du …?“** (Backend): `GET /api/v1/catalog/suggest` schlägt für eine Suche
  ohne Treffer einen bekannten Titel, Autor oder Seriennamen vor, der ähnlich geschrieben ist
  („Brandon Sandersen“ → „Brandon Sanderson“). Die Request-App zeigt ihn auf „Entdecken“ als
  hellen Knopf „Meintest du „…“?“.
- Einführung: Sie beginnt jetzt mit dem **Einrichten**. Die erste Karte fragt nach der Sprache
  der App und dem Design (System, hell, dunkel), in der Request-App folgt eine Karte **„Deine
  Hörbuch-Sprachen“** mit bevorzugter Sprache und Ausweichsprache. Jede Wahl gilt sofort, die
  Seite hinter der Karte zeigt gleich die Hörbücher in der neuen Sprache.
- **Eigene Ausweichsprache pro Person.** Bisher galt eine Ausweichsprache für alle
  (Einstellungen → Bibliothek → Wünsche). Jetzt wählt jeder in der Einführung oder im Profil
  seine eigene: keine, Deutsch oder Englisch. Für die eigenen Wünsche gehen die eigenen Sprachen
  vor, ohne eigene Wahl gilt weiter die allgemeine Einstellung. Wer seine Ausweichsprache zur
  bevorzugten macht, bekommt die beiden getauscht. Im Profil heißt „Sprache der Suche“ jetzt
  „Bevorzugte Sprache“, Admins sehen und ändern beide Sprachen in der Nutzerliste. Migration
  `0033` (`users.fallback_language`).
- **Wochenübersicht:** Einmal pro Woche fasst AudioARR in einer Nachricht zusammen, was neu in
  der Bibliothek ist, welche Anfragen hängen und was auf einen wartet. Jede Person schaltet sie
  im Profil unter „Benachrichtigungen“ ein und wählt Wochentag und Uhrzeit; sie kommt per Push
  oder E-Mail, je nach gewähltem Weg. Admins schalten ihre unter Einstellungen →
  Benachrichtigungen ein, sie geht über E-Mail, Matrix, ntfy und Webhook. Gibt es nichts zu
  berichten, kommt keine. „Jetzt eine senden“ schickt sofort eine zum Ausprobieren. Überall
  ausgeschaltet, bis man sie einschaltet. Migration 0032. Einzelheiten in
  [docs/benachrichtigungen.md](docs/benachrichtigungen.md#wochenübersicht).
- Entdecken: Reihe **„Weiterhören“** mit dem Hörfortschritt aus Audiobookshelf. Jede Karte
  zeigt ein angefangenes Buch mit Prozent und Restzeit, das Cover öffnet es in Audiobookshelf.
  Darunter steht der nächste Band der Serie: „Anfragen“, wenn er fehlt, „Öffnen“, wenn er schon
  in der Bibliothek liegt, sonst der Stand der Anfrage. Ein beendetes Buch bleibt 180 Tage
  stehen, solange die Serie weitergeht. Die Reihe sieht, wer mit einem Konto in Audiobookshelf
  verknüpft ist, und sie steht in der Grundeinstellung ganz oben. Wer die Reihen unter „Reihen
  anpassen“ schon einmal gespeichert hat, schaltet sie dort ein. Keine Migration.
- **Ganze Serie anfragen, neue Bände kommen von selbst**: Auf der Seite eines Buchs, das zu
  einer Serie gehört, steht „Ganze Serie anfragen“. Ein Dialog zeigt, wie viele Bände die Serie
  hat, wie viele da sind und wie viele fehlen; ein Klick fragt alle fehlenden an. Der Haken
  „Neue Bände automatisch anfragen“ ist gesetzt, auch auf der Serienseite: Die Person folgt
  damit der Serie, und Bände, die später erscheinen, werden am Erscheinungstag in ihrem Namen
  angefragt. Die API nimmt dafür `follow` bei `POST /wishes` an.
- Bibliothek: Seite **„Doppelte Hörbücher“** (Link „Doppelte Hörbücher finden“ unter dem
  Bestand). Sie zeigt Bücher, die mehrfach in der Bibliothek liegen: derselbe Katalogeintrag in
  zwei Ordnern, eine zweite Ausgabe, dasselbe Werk auf Deutsch und Englisch oder ein nicht
  zugeordneter Ordner mit gleichem Namen. Pro Ordner stehen Format, Größe, Sprecher und wer ihn
  in Audiobookshelf gehört hat. Du wählst, welcher Ordner bleibt; die anderen kommen nach einer
  Rückfrage in den Papierkorb der Bibliothek. Gelöscht wird nichts, „Rückgängig“ holt den Ordner
  zurück. „Alle behalten“ nimmt eine Gruppe aus der Liste, etwa wenn beide Sprachen gewollt
  sind. Übersetzte Titel erkennt AudioARR nur über Hardcover oder eine gleich benannte oder
  verknüpfte Serie. Keine Migration.
- **Kapitelmarken prüfen und reparieren** (Bibliothek → „Kapitelmarken prüfen und reparieren“,
  [docs/kapitel.md](docs/kapitel.md)): AudioARR prüft beim Start und alle 12 Stunden, ob jedes
  Buch brauchbare Kapitel hat. Fehlen sie (keine oder nur eines) oder sind sie kaputt
  (Überlappungen, Lücken, Kapitel hinter dem Ende), holt es die Kapitel der Ausgabe von Audible
  und vergleicht die Laufzeit. Passt sie genau, reicht ein Klick auf „Reparieren“ oder „Alle
  reparieren“; passt sie nur ungefähr, zeigt „Vergleichen“ beide Kapitellisten nebeneinander,
  bevor man sie übernimmt. Passt nichts, lässt sich eine andere ASIN nennen. Geändert werden
  nur die Kapitel in Audiobookshelf, nie eine Datei, und „Rückgängig“ stellt die alten wieder
  her. Bücher, deren Kapitel nur ihre Dateien sind („Track 01“), stehen in einer eigenen
  Ansicht. Neue Einstellung „Kapitelmarken automatisch reparieren“ (Bibliothek, Standard aus)
  repariert nach jeder Prüfung von selbst, was genau passt. Migration 0031.
- **Chat-Agent (Hermes Agent)**: Ein Agent wie Hermes kann aus dem Chat heraus, etwa in Matrix,
  Hörbücher suchen und anfragen („Hol mir Buch X“), den Stand ansehen und eigene Anfragen
  abbrechen. AudioARR ist dafür ein MCP-Server unter `/mcp` mit eigenem Token. Zurück meldet
  AudioARR dem Agenten per signiertem Webhook, was aus der Anfrage wird: fertig, noch nichts
  gefunden, Problem, abgebrochen, und die Rückfrage, ob die Ausgabe in der anderen Sprache recht
  ist, die du im Chat beantwortest. Einrichten unter Einstellungen → Hermes, Anleitung und ein
  Skill für den Agenten in [docs/hermes.md](docs/hermes.md). Beides ist aus, bis du es
  einschaltest. Keine Migration.
- **Qualität nachrüsten**: Gekürzte Bücher, MP3 oder Bücher mit zu niedriger Bitrate werden
  später durch ein besseres Release ersetzt, wie Upgrades in Radarr. Im Qualitätsprofil steht
  neu **„Nachrüsten bis“**: ab welchem Format und welcher Bitrate ein Buch gut genug ist. Unter
  Einstellungen → Suche und Downloads lässt sich die Automatik für die ganze Bibliothek
  einschalten (aus in der Grundeinstellung): Sie schlägt höchstens 5 Bücher am Tag bei den
  Indexern nach, wünscht ein Upgrade nur, wenn es wirklich ein besseres Release gibt, und lädt
  von selbst nur Freeleech-Torrents und Usenet. Die neue Seite Bibliothek → „Qualität
  nachrüsten“ zeigt alle Bücher unter der Grenze mit Stand und Grund, dort lässt sich ein Buch
  von Hand nachrüsten oder ausnehmen. Migration 0035.
- Request-App: **Kalender** unter `/app/calendar`. Er zeigt nach Monat und Tag, was demnächst
  erscheint: die eigenen Anfragen und die Merkliste, die nächsten Bände der Serien in der
  Bibliothek, Bücher überwachter Autoren, was die Lieblingssprecher lesen und die angekündigten
  Bestseller von Audible. Bei jedem Buch steht, was am Erscheinungstag passiert, Anfragen und
  Merken gehen direkt dort. „Für mich“ blendet die reinen Bestseller aus. Keine Migration.
- **Angekündigte Bücher werden erst ab dem Erscheinungstag gesucht.** Bisher lief für einen
  Wunsch gleich eine Suche, die nichts finden konnte und gegen die Grenzen des Trackers zählte.
  Jetzt wartet der Wunsch mit „Noch nicht erschienen. Die Suche startet am Erscheinungstag.“,
  und am Erscheinungstag beginnt die Suche von selbst. „Suchen“ von Hand geht weiter jederzeit.
- **Verschobene Erscheinungstage** zieht AudioARR nach: Für angekündigte Bücher mit offenem
  Wunsch oder auf einer Merkliste fragt es Audible etwa einmal am Tag. Ändert sich der Termin,
  steht das im Verlauf („Erscheinungstag von … verschoben“), und Suche und Merkliste richten
  sich nach dem neuen Tag. Ein von Hand korrigierter Erscheinungstag bleibt.
- Hörprobe vor der Anfrage: Auf der Buchseite der Request-App spielt „Hörprobe“ die paar Minuten
  ab, die Audible zu fast jedem Hörbuch bereithält, am Buch selbst und an jeder weiteren Ausgabe.
  So hört man den Sprecher, bevor man anfragt, und kann zwei Sprecher vergleichen. Der Browser
  holt die Hörprobe bei AudioARR, AudioARR bei Audible: Audible erfährt nicht, wer zuhört.
  Details in [docs/entdecken.md](docs/entdecken.md#hörprobe).
- **Anfragen zurücknehmen und eigene Anfragen erkennen** (Grundlage für die neue Request-App):
  Wer anfragt, kann die Anfrage 30 Sekunden lang ganz zurücknehmen, als hätte es sie nie
  gegeben. Fragt die App mit `undoable` an, warten die erste Suche und die Nachrichten dazu
  etwas länger (40 Sekunden), damit das Zurücknehmen vorher kommt. Zurückziehen geht jetzt, bis
  etwas geladen wird, nicht nur vor der Freigabe, und lässt sich ebenfalls 30 Sekunden lang
  zurücknehmen. Suche, Entdecken und Buchseite sagen, ob eine Anfrage die eigene ist, ohne zu
  verraten, wer sonst angefragt hat. Push und E-Mail zu einer Anfrage öffnen die Buchseite. Die
  API sagt dazu, was angekommen ist, seit man zuletzt in „Meine Anfragen“ nachgesehen hat
  (`fresh`), und wie viele Anfragen noch gehen (`quota`), und merkt Bücher auf Wunsch ohne
  Anfrage am Erscheinungstag (`request_on_release`). Fehlermeldungen an Nutzer sagen „Anfrage“
  statt „Wunsch“. Migration 0038; dabei vergibt der Verlauf seine Nummern nie zweimal.
  Einzelheiten in [docs/portal.md](docs/portal.md#rückgängig-zurückziehen-wiederherstellen).
- Request-App: **Das Hörbuch als Bühne, angefragt wird nur noch dort.** Jedes Cover öffnet sein
  Hörbuch: am Handy als Blatt über der Ansicht, mit eigener Adresse (die Zurück-Taste, `Esc` oder
  „Schließen“ schließt es), ab 900 px als Seite über die ganze Breite neben der Seitenleiste.
  Oben steht das Cover groß auf seiner Farbe, darunter ein heller Knopf: „Anfragen“ fragt sofort
  an, ohne Dialog, und ein Toast bietet 6 Sekunden lang „Rückgängig“. Sprache, Fassung und eine
  Nachricht an den Admin sind freiwillig und stehen im aufklappbaren Bereich „Sprache und Fassung
  wählen“. Das ersetzt den Dialog der Buchseite (oben): Sprecher und „Nur genau diese Lesung“
  gibt es in der Request-App nicht mehr, im Admin-Bereich schon; die Fassung „gekürzt“ und die
  andere Sprache bietet die Request-App ebenfalls nicht mehr an (wer das Werk in der anderen
  Sprache will, öffnet dessen Ausgabe). Vier Schritte unter dem Knopf sagen, wie weit es ist,
  von „Du fragst an“ bis „Du hörst es“; wer ohne Freigabe anfragt, sieht „Ein Admin gibt frei“
  gleich als erledigt. „Für später merken“ merkt nur noch und fragt am Erscheinungstag nichts
  an. „Anfrage zurückziehen“ geht auf dem Hörbuch und in „Meine Anfragen“ sofort und ohne
  Rückfrage; der Toast holt die Anfrage zurück. Hat jemand anderes das Buch schon angefragt,
  steht das dort, ohne Namen. Ist eine Grenze erreicht, sagt ein Satz, wie viel noch geht und ab
  wann wieder. Cover, Vorschlag, Kalender, „Weiterhören“, KI-Vorschläge und die einzelnen Bände
  der Lücken haben keine Knöpfe zum Anfragen oder Merken mehr, und die Seite einer einzelnen
  Anfrage führt zu ihrem Hörbuch. „Fehlende anfragen“ und „Nur die Lücken“ bleiben auf der Seite
  „Lücken“ und lassen sich jetzt wie jede Anfrage mit „Rückgängig“ zurücknehmen. Die
  Seitenleiste kommt ab 900 px statt ab 1024 px; der Admin-Bereich bleibt, wie er war. Der Push zu
  einer neuen Anfrage zur Freigabe führt Freigeber jetzt in den Admin-Bereich, wo sie freigeben.
  Keine Migration. Einzelheiten in [docs/oberflaeche.md](docs/oberflaeche.md#ein-hörbuch).
- Request-App: **„Freischalten“ auf dem Hörbuch.** Sieht jede Person in Audiobookshelf nur ihre
  Bücher, steht auf einem Hörbuch der Bibliothek, das das eigene Konto dort noch nicht zeigt,
  „Freischalten“ statt „Jetzt hören“, darunter „Dann siehst du es auch in deiner App
  Audiobookshelf.“ Ein Tippen schaltet es frei, ohne Freigabe und für immer, also ohne
  „Rückgängig“; danach steht „Jetzt hören“ da, mit dem Hinweis, dass es eine Minute dauern kann,
  bis es in der App erscheint. Cover und „Weiterhören“ sagen bei solchen Büchern „In der
  Bibliothek“ statt „Bereit zum Hören“ und haben keinen Link nach Audiobookshelf, auch nicht über
  die Anfrage eines anderen; nach dem Freischalten gilt im selben Tab gleich überall „Bereit zum
  Hören“. Wer nicht anfragen darf, sieht nur das Wort. Keine Migration. Einzelheiten in
  [docs/oberflaeche.md](docs/oberflaeche.md#ein-hörbuch).
- Request-App: **Drei Tabs, „Meine Hörbücher“ und die Fragen an dich.** Die Navigation hat nur
  noch „Entdecken“, „Meine Hörbücher“ und „Profil“, am Handy unten, ab 900 px in der Seitenleiste.
  Kalender, Lücken, Merkliste, Listen, Meldungen und der Admin-Bereich stehen im Profil unter
  „Mehr“. Die Zahl an „Meine Hörbücher“ zählt offene Fragen und was seit dem letzten Blick
  angekommen ist. „Meine Hörbücher“ ersetzt „Meine Anfragen“: oben „Fragen an dich“ mit zwei
  Knöpfen je Frage, dann „Bereit zum Hören“ (die letzten 30 Tage), „Unterwegs“ mit dem Schritt
  jeder Anfrage, „Gemerkt“ und hinter „Ältere Anfragen zeigen“ alles Frühere; alte Links auf
  `/app/requests` landen dort. Nach einer Antwort steht „Danke!“ da, der Toast bietet
  „Rückgängig“, und „Antwort ändern“ stellt die Frage neu, solange sich die Antwort ändern lässt.
  Dieselbe Frage steht auch auf dem Hörbuch, über dem hellen Knopf, der dann die Antwort trägt;
  eine Frage in eigenen Worten bekommt ein Feld. „Frage an dich“ steht auf jedem Cover, dessen
  Anfrage fragt, und den Grund einer Ablehnung zeigt die Request-App nur noch als Frage „Geht gerade
  nicht“. Gesucht wird jetzt auf „Entdecken“ unter „Was möchtest du hören?“: Die Treffer stehen an
  der Stelle der Reihen, die Zurück-Taste schließt die Suche, und „Auch suchen nach“ führt zu
  Serien, Autorinnen und Autoren und Sprecherinnen und Sprechern; die Suche oben im Rahmen fällt
  weg. Neu sind „Meintest du „…“?“ bei einer Suche ohne Treffer, auf den Karten unter „Bereit zum
  Hören“ die Zeile, seit wann das Buch da ist („Seit gestern da“), und auf dem Hörbuch nach einem
  „Nein“, mit dem AudioARR weitersucht, der Satz, was noch fehlt. Im Profil sind die Sprachen und
  das Aussehen Optionsfelder für die Pfeiltasten, und die Nachrichten sind nur noch einmal
  verlinkt. Der Admin-Bereich bleibt, wie er war. Keine Migration.
  Einzelheiten in [docs/oberflaeche.md](docs/oberflaeche.md#request-app-nutzer) und
  [docs/entdecken.md](docs/entdecken.md#suche-auf-entdecken).
- **Lücken in Serien** als eigene Seite der Request-App („Lücken“ in der Seitenleiste, am Handy
  über das Profil) und neu gebaut als Ansicht „Lücken“ der Bibliothek im Admin-Bereich: Serien,
  von denen Bände in der Bibliothek liegen und andere fehlen, die mit dem wenigsten Fehlenden
  zuerst. Jede Serie zeigt einen Platz je Band (vorhanden, angefragt, Lücke, weiterer Band) und
  darunter die fehlenden Bände. **Ein Klick auf „Fehlende anfragen“** fragt alles Fehlende an,
  „Nur die Lücken“ nur die Bände unter dem höchsten vorhandenen, und jeder Band lässt sich
  einzeln anfragen. Rechte, Freigabe und Grenzen gelten wie bei jeder Anfrage.
  AudioARR unterscheidet dabei echte Lücken von Serien, die nur weitergehen, zählt die
  Einzelbände eines vorhandenen Sammelbands („1-3“) als vorhanden und fragt sie nicht noch
  einmal an, und zeigt bei angekündigten Bänden den Erscheinungstag. Die Liste im Admin-Bereich
  zeigt keine vollständigen Serien mehr. Keine Migration.

### Geändert

- Einer Serie folgen darf jetzt, wer ganze Serien anfragen darf (Recht `request_series` statt
  `request_advanced`). Gefolgte Serien setzen keine Sammelbände („1-3“) mehr auf die Merkliste
  und keine Bände, die als andere Ausgabe schon in der Bibliothek stehen.
- Ein Wunsch merkt sich jetzt, **wann er erfüllt wurde** (`fulfilled_at` in der API): beim
  Import, wenn das Buch schon in der Bibliothek gefunden wird, und für eine Serie, wenn ihr
  letzter Band da ist. Bisher blieb das Feld meist leer. Keine Migration.
- Request-App: **Der Stand steht in Worten, das Profil ist schlank.** Unter jedem Cover, in „Meine
  Anfragen“, auf der Seite einer Anfrage und auf der Buchseite steht der Stand einmal als Wort mit
  einem farbigen Punkt: „Wartet auf Freigabe“, „Wird besorgt“, „Noch nicht gefunden“, „Erscheint
  am …“ oder „Bereit zum Hören“, statt Haken, Uhren und Abzeichen. Was bereit ist, öffnet „Jetzt
  hören“ direkt in Audiobookshelf. An einer Anfrage heißt „Benachrichtige mich“ jetzt „Nachricht,
  wenn es bereit ist“; ist es aus, verspricht die Seite keine Nachricht mehr. Ihre Knöpfe sind 44
  px hoch, „Zurückziehen“ ist leiser Text und fragt ohne Rot nach. Eine abgelehnte Anfrage heißt
  „Geht gerade nicht“, mit dem Grund des Admins ohne seinen Namen und „Für später merken“; auch in
  einer Problem-Meldung steht dort „Ein Admin“ statt eines Namens. Was nichts findet, sagt „Wir
  suchen jeden Tag weiter, du musst nichts tun.“ Die Request-App spricht von anfragen, merken und
  folgen, nie von Wünschen, und von Lesungen statt Ausgaben. Sie ist jetzt dunkel, solange man
  nichts anderes wählt, und flach ohne weichgezeichnete Flächen; Buchtitel und große Überschriften
  stehen in Newsreader. Wer weniger Bewegung eingestellt hat, bekommt keine. Das Profil zeigt den
  Namen, wie viele Hörbücher diese Woche noch gehen, die Hörbuch-Sprachen („Deutsch, sonst
  Englisch“, „Nur Deutsch“, „Englisch, sonst Deutsch“), das Aussehen (Dunkel, Hell, Wie mein
  Gerät), „Nachrichten auf diesem Gerät“, „So funktioniert AudioARR“ und darunter leise den Rest.
  Rolle, Rechte und die Tabelle der Grenzen stehen dort nicht mehr. Der Admin-Bereich sieht aus
  wie bisher. Keine Migration.
- Upgrades: Das bessere Release kommt jetzt **in denselben Ordner** wie die alte Fassung, damit
  Audiobookshelf den Eintrag mit Hörfortschritt und Lesezeichen behält. Die alte Fassung liegt
  wie bisher in `.audioarr-recycle`. Ein Release, das schlechter klingt als das Vorhandene,
  ersetzt es nie mehr nur wegen des Formats, fehlende Bitraten werden aus Größe und Laufzeit
  geschätzt, und ein Release, das für das Buch schon einmal geladen wurde, wird nicht noch
  einmal genommen.
- Bibliothek prüfen: Sagt die KI bei einem Buch ohne Bandnummer „keine Serie“, bleibt es jetzt
  in dem Ordner, den metadata.json oder Audiobookshelf als seine Serie nennen, etwa in einem
  eigenen Sammelordner. „Arcanum Unbounded“ in `Brandon Sanderson/Collections` sollte in 0.7.2
  nach `Brandon Sanderson/Arcanum Unbounded`; jetzt wird nur der Sprachzusatz angeglichen
  (`Collections (EN)`). In den Autorordner kommt ein Buch ohne Serie weiter, wenn keine Quelle
  seinen Ordner nennt, und eine Serie, die die KI nennt, holt es weiter in deren Serienordner.

### Behoben

- Request-App: Eine im Profil geänderte Sprache gilt auf „Entdecken“ und in der Suche sofort,
  nicht erst nach dem Neuladen der App.
- Request-App: Ein Buch, das **schon in der Bibliothek** liegt, zeigt das jetzt sofort am Cover,
  auch wenn Audible es unter einer anderen ASIN führt als der, die AudioARR kennt (neue
  Aufnahme, gekürzte Fassung, Hörspiel). Bisher stand dort „Anfragen“, und erst der Klick
  meldete „ist schon in der Bibliothek“. Reihen, Suche, Serien- und Autorenseiten ordnen eine
  unbekannte Ausgabe jetzt nach denselben Regeln einem Buch zu wie die Anfrage selbst; dasselbe
  gilt für schon angefragte Bücher. Das Feld über dem Cover nennt „In der Bibliothek“ beim
  Namen, und lehnt eine Anfrage doch einmal so ab, wechselt das Cover dorthin, statt einen
  Fehler zu zeigen.
- Usenet: AudioARR fragt Usenet-Indexer jetzt in **allen Audio-Kategorien** statt nur in
  Audio/Audiobook (3030). Manche Usenet-Indexer führen Hörbücher unter Audio/Other oder
  Audio/Lossless; Prowlarr fand sie, AudioARR bekam aber nichts, weil Prowlarr nur Treffer der
  gefragten Kategorie zurückgibt. Ein Usenet-Indexer ohne 3030 zählt jetzt auch als einer mit
  Hörbüchern. Musikvideos (Audio/Video), E-Books und Filme bleiben draußen.
- SABnzbd und qBittorrent: Liegt der Ordner der Kategorie in der Bibliothek (etwa
  `/data/books`, wenn das die Bibliothek ist), schlägt der Verbindungstest fehl und AudioARR
  lädt nichts dorthin. Sonst landeten Downloads in Audiobookshelf, bevor AudioARR sie prüft.
- Request-App: Die **Autorenseite zeigt alle Bücher** des Autors in der gewählten Sprache. Bisher
  las sie nur die neuesten 50 Einträge von Audible, und die sind bei übersetzten Autoren
  überwiegend andere Sprachen: Von Brandon Sanderson blieben auf Deutsch sieben Titel von rund 40.
  AudioARR liest jetzt die ganze Liste (bis 1000 Einträge) und zeigt jedes Buch einmal, die
  übrigen Produktionen stehen auf der Buchseite unter „Weitere Ausgaben“. Die Suche nach
  Autoren zählt genauso („Hörbücher: 40“ statt „Titel in den Treffern: 7“). Der erste Aufruf
  eines Autors dauert dafür ein paar Sekunden.
- Request-App: In den Reihen und Rastern mit Covern **überlappen die Kacheln nicht mehr**. Eine
  lange Autorenzeile hat die Kachel samt Cover breiter gemacht als ihren Platz, sodass das Cover
  über die Nachbarn ragte und die Reihe ungleich hoch wurde. Die Kachel behält jetzt ihre Breite,
  der Autor wird gekürzt, und das Cover steht in einer festen quadratischen Fläche, welche Form
  das Bild auch hat.
- Admin-Bereich: Die Liste der Wünsche läuft am Handy nicht mehr aus ihrem Rahmen, wenn Autor,
  Serie oder der Name der Person sehr lang sind.

## 0.7.2 – 2026-11-22

Das neue Aussehen „Graphit“ für Request-App und Admin-Bereich (PRs #97 bis #103), dazu
entscheidet die KI bei Büchern ohne Bandnummer über die Serie (PRs #95 und #96). Keine Migration.

### Neu

- Bibliothek prüfen: Bei Büchern **ohne Bandnummer entscheidet die KI über die Serie**, immer
  nach denselben Regeln, und der Sollpfad folgt daraus der Vorlage wie bei jedem Buch. Nennt
  sie eine Serie: `Autor/Serie (Sprache)/Titel`, mit Bandnummer davor, wenn sie eine kennt;
  nennt sie keine (Einzelband, Sammlung über mehrere Serien): `Autor/Titel`. Sammelordner wie
  `Collections` zählen nicht als Serie, und dass Audible eine Sammlung unter einer Serie
  führt, macht sie nicht zu deren Band. Die KI bekommt dafür die Serien des Katalogs und die
  Serienordner des Autors und verwendet deren Namen. Auf Karte und Prüfseite steht der Grund
  „über die Serie hat die KI entschieden“, der Vorschlag ist nie sicher und verschiebt nichts
  von selbst. Kennt Katalog, metadata.json oder Audiobookshelf eine Bandnummer, bleibt es bei
  den Regeln. Karten solcher Bücher, die schon vor diesem Stand geprüft wurden, prüft die KI
  einmal neu, bevor sie wieder ausgeteilt werden. Nach den Karten sieht sie sich auch die
  Bücher an, die ohne Bandnummer in einem Serienordner liegen und bisher als in Ordnung galten
  (etwa in `Cosmere Standalones`); entscheidet sie anders als der Ordner, kommt dafür eine neue
  Karte. Ohne eingerichtete KI ändert sich nichts.

### Geändert

- Oberfläche: neues Aussehen „Graphit“. Anfrage-App und Admin-Bereich haben
  jetzt einen neutralen Graphit-Rahmen (hell: Papier) ohne Türkis, damit die Cover die Farbe
  bringen. Die Hauptaktion ist papierweiß auf Graphit und dunkel auf Papier. Neue Schriften
  (Hanken Grotesk für Text, Schibsted Grotesk für Überschriften), sie werden mit AudioARR
  ausgeliefert und nicht von einem fremden Server geladen. Zustände stehen als ruhiges Etikett
  mit farbigem Punkt: Grün ist da, Gelb wartet auf dich, Blau heißt AudioARR arbeitet, Rot ist
  ein Problem. Links im Text sind unterstrichen.
- Request-App: neuer Rahmen. Auf breiten Bildschirmen steht die Navigation jetzt links in einer
  Seitenleiste („Entdecken“, „Meine Anfragen“, „Merkliste“, „Profil“, unten „Admin-Bereich“ und
  „Einführung“), das Suchfeld sitzt oben und ist auf jeder Seite da. Auf dem Handy bleibt die
  Leiste unten, jetzt leicht durchscheinend. Die **Merkliste** hat eine eigene Seite und steht
  nicht mehr als Block im Profil; dort führt ein Link hin.
- Request-App: neue Kacheln. Unter dem Cover stehen nur noch Titel, Sprache und Autor. Der
  Stand sitzt als Zeichen oben rechts auf dem Cover (grüner Haken: in der Bibliothek, gelbe Uhr:
  wartet, blau: AudioARR arbeitet), ein laufender Download zeigt unten einen Balken. Angefragt
  wird mit dem runden Plus auf dem Cover. Mit der Maus schiebt sich ein Feld über das Cover mit
  Sprecher, Länge, „Anfragen“ und „Merken“; am Handy ist „Merken“ ein zweiter runder Knopf. Der
  Umschalter für die Sprache heißt kurz „DE“ und „EN“.
- Request-App: **Vorschlag oben auf „Entdecken“** und farbige Karten für „Zuletzt angefragt“.
  Über den Reihen steht ein Buch groß, mit Autor, Sprecher, Länge, „Anfragen“ und „Merken“; bis
  zu drei stehen zur Wahl. Es kommt aus den Reihen, die ohnehin geladen werden: zuerst aus „Für
  dich von der KI“ (dann mit Begründung), sonst aus den Reihen zu den eigenen Anfragen, den
  Neuerscheinungen oder „Beliebt“. Die letzten Anfragen stehen als breite Karten mit Stand und
  Fortschritt. Vorschlag und Karten nehmen die Farbe ihres Covers an; lässt sich ein Cover nicht
  auslesen, bleibt die Fläche neutral dunkel. Die Reihe „Für dich von der KI“ sieht jetzt aus
  wie die anderen Reihen.
- Request-App: **neue Buchseite**. Oben steht das Buch groß auf einer Fläche in der Farbe seines
  Covers, mit Serie, Autor und Sprecher als Links, Länge, Sprache und Fassung, darunter
  „Anfragen“ und „Merken“ oder der Stand. Darunter folgen „Worum es geht“, die weiteren Ausgaben
  und rechts die Angaben zum Hörbuch als Liste (Stand, Sprecher, Dauer, Serie, Erscheinungstag,
  Verlag). Bei einer laufenden Anfrage zeigt die Seite die Schritte bis „Verfügbar“.
- Request-App: **„Meine Anfragen“** mit größeren Covern und ruhigerem Aufbau. In der Navigation
  steht daneben, wie viele eigene Anfragen offen sind. Admins sehen auf dieser Seite jetzt wie
  alle anderen nur, was sie selbst angefragt haben; die Anfragen aller stehen weiter im
  Admin-Bereich unter „Wünsche“.
- Admin-Bereich: **neue Startseite „Übersicht“** und neuer Rahmen. Die Übersicht zeigt, was auf
  dich wartet (Wünsche zur Freigabe, Wünsche mit „Eingriff nötig“, offene Meldungen, Vorschläge
  der Bibliotheksprüfung, jeweils mit Knopf dorthin), was gerade läuft (mit Stufe, Balken und
  Restzeit), ob die Dienste antworten, wie voll der Speicher der Bibliothek ist und was zuletzt
  dazukam. Die **Bibliothek** steht jetzt unter `/library`; Lesezeichen auf `/` zeigen die
  Übersicht. Die Seitenleiste ordnet die Seiten in „Medien“, „Betrieb“ und „Verwaltung“ und
  zeigt neben „Meldungen“ die offenen. Sprache, Design, „Einführung“ und „Abmelden“ stehen im
  Menü des Kontos unten links (am Handy oben rechts). Oben zeigt eine Leiste den Zustand der
  Installation und **„Suchen oder springen“** (`Strg K`): Seitennamen oder Einstellungen
  antippen und mit Enter hinspringen, oder das Getippte in der Bibliothek oder im Katalog
  suchen.
- Admin-Bereich: **neue Seite „Wünsche“**. Alle Wünsche stehen in einer Liste mit Reitern
  (Alle, Wartet auf Freigabe, Läuft, Eingriff nötig, In der Bibliothek, Abgelehnt, Abgebrochen),
  jeder mit seiner Zahl. „Alle“ zeigt zuerst, was auf Freigabe wartet, dann was einen Eingriff
  braucht, dann was läuft. Neu ist **„In Wünschen suchen“** nach Titel, Autor, Serie oder
  Person. In der Zeile steht nur noch, was der Wunsch von dir braucht („Freigeben“, „Entscheiden“,
  „Erneut versuchen“), alles andere hinter „⋯“. Wartende Wünsche lassen sich ankreuzen und
  zusammen freigeben oder ablehnen. Die Suche im Katalog steht jetzt hinter **„Wunsch anlegen“**,
  „Aus Text anlegen“ daneben. Die Liste lädt 50 Wünsche und auf Knopfdruck mehr. „Eingriff
  nötig“ zählt auch fehlgeschlagene Wünsche, auf der Übersicht ebenso. Der Reiter steht in der
  Adresse (`/wishes?view=awaiting`); ein Lesezeichen auf `/wishes?q=…` öffnet weiter die
  Katalogsuche.
- Oberfläche: Überschriften der Seiten in der neuen Schrift mit einer Zeile darunter, wo es
  etwas zu sagen gibt. Ankreuzfelder sehen überall gleich aus und passen zum Aussehen „Graphit“.
- API: `GET /api/v1/wishes` nimmt `q` (Suche in Titel, Autor, Serie und Person) und
  `sort=urgency`; neu ist `GET /api/v1/wishes/counts` mit der Zahl der Wünsche je Stand.
- Neues Zeichen: vier Balken eines Pegels statt des Kopfhörers, in beiden Bereichen, auf den
  Anmeldeseiten, als Favicon und als App-Symbol. Wer AudioARR als App installiert hat, sieht das
  neue Symbol je nach Gerät erst nach einer Neuinstallation.

### Behoben

- Bibliothek prüfen: Eine Serie ohne Bandnummer zieht kein Buch mehr aus dem Serienordner, den
  metadata.json oder Audiobookshelf nennen. „Arcanum Unbounded“ führt Audible ohne Nummer in
  „The Mistborn Saga“, und Audiobookshelf übernimmt das nach einem Abgleich; das Buch sollte
  deshalb aus `Collections` nach `Mistborn (EN)`, obwohl metadata.json „Collections“ nennt. Es
  bleibt jetzt in seinem Ordner, angeglichen wird nur der Sprachzusatz. Kennt der Katalog oder
  Audiobookshelf eine Bandnummer, entscheidet weiter der Katalog. Der Grund „Quellen uneins“
  nennt bei der Serie jetzt die Quelle, aus der sie stammt, und nicht mehr immer den Katalog.

## 0.7.1 – 2026-11-22

Die Ausweichsprache für Wünsche (PR #92) und die Einführung für neue Nutzer (PR #93), dazu
Korrekturen für vier falsche Vorschläge beim Swipen (PR #91).
Die Datenbank wird beim ersten Start automatisch umgestellt (Migration 0030, vorher eine
Sicherung).

### Neu

- Wünsche: **Ausweichsprache**. Unter Einstellungen → Bibliothek → Wünsche stehen jetzt
  „Bevorzugte Sprache“ (bisher „Standardsprache“) und „Ausweichsprache“ (Vorgabe: keine). Findet
  die Suche für ein Buch in der bevorzugten Sprache kein sicheres Release, sucht AudioARR
  dasselbe Werk in der Ausweichsprache und lädt das; der Wunsch wechselt dann auf diese Ausgabe
  und zeigt, welches Buch zuerst gewünscht war. Heißt das Buch in beiden Sprachen gleich, geht
  das von selbst. Bei anderem Titel nennt die KI ihn, AudioARR prüft ihn bei Audible (gleicher
  Autor, gleiche Bandnummer), und am Wunsch wartet ein Vorschlag mit „Ausweichen“ und „Nicht
  ausweichen“. Kein Ausweichen für Upgrades, festgelegte Ausgaben und Bücher, die jünger als
  14 Tage sind. Migration 0030, läuft beim Start von selbst. Einzelheiten:
  [docs/wuensche.md](docs/wuensche.md#ausweichsprache).
- **Einführung für neue Nutzer:** Beim ersten Öffnen führt AudioARR Schritt für Schritt durch die
  Oberfläche. Der Teil, um den es geht, bleibt hell, daneben steht kurz, wozu er da ist, und
  „Weiter“ wechselt selbst die Seite. In der Request-App: Entdecken, ein Hörbuch anfragen,
  Sprache, Suchen (das Suchfeld lässt sich dabei gleich ausprobieren), Meine Anfragen, Profil.
  Im Admin-Bereich: Verbindungen, Bibliothek, Bibliothek prüfen, Wünsche, Aktivität, Nutzer,
  System; Freigeber sehen nur ihre Seiten. Sie erscheint einmal pro Login und Browser und lässt
  sich im Profil („Einführung starten“) und unten in der Seitenleiste des Admin-Bereichs
  jederzeit neu starten. Deutsch und Englisch, auch mit der Tastatur (`→`, `←`, `Esc`).
  Beschrieben in [docs/einfuehrung.md](docs/einfuehrung.md).
- Request-App: Das Profil verlinkt die eigenen Benachrichtigungen. Die Seite gab es schon, in
  der Request-App führte aber kein Link dorthin.

### Behoben

- Bibliothek prüfen: Nennt metadata.json oder Audiobookshelf eine Serie ohne Bandnummer
  („Secret Projects“), gilt die Serie jetzt. Bisher wurde sie verworfen, und das Buch sollte aus
  seinem Serienordner direkt in den Autorordner. Der Vorschlag führt nun in den Serienordner,
  der Buchordner bleibt ohne Nummer, und der Umzug ist nie sicher (`position_missing`).
- Bibliothek prüfen: Nennt der Buchordner ein anderes Buch als Katalog und metadata.json (nach
  einem falschen Treffer beim Abgleich in Audiobookshelf sagen beide dasselbe), ist der Umzug
  nie mehr sicher; neuer Grund `folder_other_book`.
- Swipen: Sieht die KI ein anderes Buch als die Zuordnung, heißt die Karte nie mehr „sicher“.
  Das Buch der KI steht in einem eigenen Kasten mit **Neu verknüpfen** direkt auf der Karte,
  bisher lag das unter „KI-Prüfung im Einzelnen“ als „So zuordnen“. Nach dem Verknüpfen kommt
  die Karte mit dem Ziel des richtigen Buchs wieder. Der zweite Wisch nach rechts ist jetzt auch
  nötig, wenn die KI für einen Ordner ohne Zuordnung ein anderes Buch erkennt, als metadata.json
  nennt.
- Request-App am Handy: Die Seiten mit Cover-Reihen waren breiter als der Bildschirm (ein für
  Vorlesehilfen gedachter Text von „Merken“ ragte aus der Reihe heraus). Die Seite ließ sich
  dadurch seitlich verschieben, und die Leiste unten konnte aus dem Bild rutschen.

## 0.7.0 – 2026-11-22

Der Swipe-Modus für „Bibliothek prüfen“ (PR #89): die Vorschläge zum Umsortieren Karte für Karte
durchgehen, statt sie in der Liste auszuwählen. Die Datenbank wird beim ersten Start automatisch
umgestellt (Migration 0029, vorher eine Sicherung). Die bisherige Prüfseite mit Liste, Probelauf
und Freigabe bleibt, wie sie ist.

Noch nicht gegen die echten Dienste geprüft, gehört in den Probebetrieb: Swipen mit einem echten
Sprachmodell, echtem Audible und einer echten Bibliothek. Bei vielen Büchern hält die KI-Prüfung im
Voraus an der Tagesgrenze für Tokens an (Einstellungen → KI und Websuche); „Ungeprüfte trotzdem
zeigen“ teilt die übrigen Karten ohne KI-Urteil aus.

### Neu

- Bibliothek prüfen: neue Seite **Swipen** (Kasten oben auf „Bibliothek prüfen“). Ein Buch pro
  Karte mit Cover, Link zu Audible, aktuellem Ordner, Zielordner, den Gründen, dem Probelauf und
  dem Urteil der KI. Nach rechts wischen genehmigt den Umzug, nach links bleibt das Buch, wo es
  ist („So lassen“); am Rechner gehen auch die Pfeiltasten, `S` für später und `⌫` für zurück.
  Verschoben wird erst mit „Jetzt verschieben“, alle genehmigten Bücher in einem Lauf, wie
  bisher nur per Umbenennen und mit Rückgängig. Mit eingerichteter KI prüft sie die Ordner im
  Hintergrund voraus, und eine Karte erscheint erst, wenn sie geprüft ist; hält die KI die
  Zuordnung für falsch, muss der Wisch nach rechts wiederholt werden. Genehmigungen bleiben
  gespeichert, bis verschoben wird oder die Prüfung etwas anderes vorschlägt. Migration 0029,
  läuft beim Start von selbst.

## 0.6.1 – 2026-11-20

Fehlerbehebungen aus dem Probebetrieb mit 0.6.0 (PRs #82 bis #84): Bücher, die schon richtig
liegen, bleiben beim Prüfen und Umsortieren der Bibliothek, wo sie sind, falsche Zuordnungen zum
Katalog landen in der Prüfung statt verschoben zu werden, und Google AI Studio bietet nur noch
Modelle an, die auch antworten. Dazu kamen noch die KI-Vorschläge im Hintergrund (PR #87,
Migration 0028, läuft beim Start von selbst). Nach dem Update die Bibliothek einmal neu prüfen.

### Neu

- Entdecken: Die KI-Vorschläge („Für dich von der KI“) werden im Hintergrund vorbereitet und
  stehen beim Öffnen sofort da, statt dass die Reihe eine Minute auf die KI wartet. AudioARR
  erneuert sie nach „Neue Vorschläge nach Tagen“ (1 = täglich, 7 = wöchentlich) für alle, die
  in den letzten 30 Tagen da waren; die Läufe pro Person und Tag und die Grenzen für Tokens und
  Kosten gelten weiter. Abschalten unter Einstellungen → KI und Websuche → KI-Empfehlungen → „Im
  Hintergrund vorbereiten“. Migration 0028.

### Behoben

- Bibliothek prüfen: Bände, die nummeriert in einem Serienordner liegen, für die der Katalog aber
  keine Serie nennt (Sturmlicht-Chroniken 02, 03, 03.5), galten als „sicher falsch einsortiert“
  und sollten in den Autorordner. Jetzt behalten sie Serie und Band aus den Ordnernamen, und ein
  Umzug, der darauf beruht, gilt nie als sicher. Auch ein Buch ohne Bandnummer in einem
  Serienordner wird nie mehr sicher herausverschoben.
- Bibliothek prüfen und umsortieren: Bücher, die schon richtig liegen, bleiben, wo sie sind.
  Die Prüfung folgte bisher immer dem Katalog, auch wenn er sich irrte. „Der letzte Wunsch“
  sollte nach „The Witcher Prequel (DE)“, weil nur Audible die Serie so nennt; metadata.json,
  Audiobookshelf und der Ordner sagen „The Witcher (DE)“. Jetzt gewinnt der Serienordner, den
  metadata.json oder Audiobookshelf nennen, und ein Hinweis sagt, dass der Katalog eine andere
  Serie nennt. Ein Umsortieren benennt auch die Serie im Katalog nicht mehr nach so einem Ordner um.
- Bibliothek prüfen: Falsche Zuordnungen zum Katalog werden erkannt (anderer Titel und Autor,
  etwa „Harry Potter and the Sorcerer's Stone“ zu einem Schreibratgeber oder „Die drei ??? 166“
  zu „Enwor 2“). Solche Bücher werden nicht mehr nach dem falschen Katalogbuch verschoben,
  sondern landen mit „Das verknüpfte Katalogbuch passt nicht zum Ordner“ in der Prüfung und
  lassen sich direkt neu verknüpfen.
- Bibliothek prüfen: Eigene Ordnernamen bleiben, wenn sie denselben Band nennen: Serienname vor
  dem Titel, fehlender Untertitel, Sprecher wie `{Jim Dale}` (den Audiobookshelf als Sprecher
  liest) und andere Schreibweisen der Serie („Discworld - Witches“). Angeglichen werden nur
  Nummernform und Sprachzusatz. Bände ohne Nummer in einem passenden Serienordner melden keine
  fehlende Bandnummer mehr.
- Bibliothek prüfen: Serien mit wechselnden Autoren bleiben zusammen. „Die drei ???“ nannten je
  Folge einen anderen Autor oder „N.N.“ und sollten in viele Autorordner verteilt werden; jetzt
  bleibt jeder Band in dem Autorordner, der den Serienordner schon hat. „Die drei ???“ und „Die
  drei Fragezeichen (DE)“ gelten als dieselbe Serie, Platzhalter wie „N.N.“ nicht als Autor, und
  es entsteht kein „Die drei Fragezeichen (DE) (DE)“ mehr.
- Import: metadata.json und neue Ordner nennen die Serie ohne Zusätze wie „[German Edition]“,
  damit Audiobookshelf keine zweite Serie anlegt.
- Google AI Studio: Gemini-2.5-Modelle meldeten bei jeder KI-Prüfung „Modell nicht gefunden
  (HTTP 404)“, obwohl sie in der Modellliste standen. Google gibt sie nur noch Projekten frei,
  die sie früher schon genutzt haben, listet sie aber weiter. Die Liste zeigt jetzt nur Modelle
  ab Gemini 3, der Verbindungstest schickt eine winzige Probeanfrage und erkennt das, und die
  Meldung sagt, was zu tun ist (Modell-Feld leer lassen, dann `gemini-flash-latest`).

## 0.6.0 – 2026-11-20

Alles seit 0.5.0: Fehlerbehebungen aus dem Probebetrieb mit 0.5.0,
Papierkorb für Ordner ohne Buch, sichere Treffer ohne Freigabe laden, KI-Empfehlungen in
Entdecken, Google AI Studio und weitere KI-Anbieter mit Ersatz bei Fehlern, eine
Beispiel-Compose mit fertig eingerichtetem SearXNG. Die Datenbank wird beim ersten Start
automatisch umgestellt (Migration 0027, vorher eine Sicherung). Neues ist anfangs aus:
„Sichere Treffer ohne Freigabe laden“ muss man einschalten, KI-Empfehlungen brauchen einen
eingerichteten KI-Anbieter.

Noch nicht gegen die echten Dienste geprüft, gehört in den Probebetrieb: sichere Treffer mit
echten Suchergebnissen aus Prowlarr, Google AI Studio und die anderen KI-Anbieter mit echtem
Schlüssel, KI-Empfehlungen mit echtem Modell und Hörverlauf, eine echte Suche über SearXNG und
die Beispiel-Compose auf einem frischen Host.

### Geändert

- Audiobookshelf-Einstellungen: „Interne Adresse“ (für die Verbindung) und „Öffentliche
  Adresse“ (früher „Adresse für Nutzer“, für alle Links „In Audiobookshelf öffnen“) stehen
  jetzt direkt untereinander.

### Neu

- Sichere Treffer ohne Freigabe laden: Einstellungen → Wunsch-Portal, „Sichere Treffer ohne
  Freigabe laden“ (anfangs aus) und „Ab Zuordnung (%)“ (50 bis 100, Vorgabe 100). Wünscht ein
  Nutzer ein einzelnes Buch, sucht AudioARR sofort danach. Passt ein Release mindestens so
  sicher und erlaubt es das Qualitätsprofil, gibt AudioARR den Wunsch selbst frei
  (`wish.approved` von `system`) und lädt es. Sonst wartet der Wunsch wie bisher auf eine
  Freigabe, mit dem besten Wert in der Meldung, und wird bis dahin nicht erneut gesucht. Serien
  und Sammel-Releases warten immer. Keine Migration.
- KI-Empfehlungen (UP-27): Neue Reihe „Für dich von der KI“ in Entdecken. Das Sprachmodell
  schlägt jedem Nutzer ähnliche Hörbücher und Serien vor, passend zu dem, was er in
  Audiobookshelf gehört und in AudioARR angefragt hat, mit einer kurzen Begründung unter jedem
  Cover. Jeder Vorschlag ist ein echtes Hörbuch bei Audible in der Sprache des Nutzers und lässt
  sich direkt anfragen; Bekanntes und weitere Bände laufender Serien kommen nicht, bei neuen
  Serien der erste Band. „Neue Vorschläge“ und „Nicht interessiert“ unter jedem Cover.
  Gespeichert pro Nutzer und Sprache, neu nach 7 Tagen, höchstens 3 Läufe pro Nutzer und Tag,
  dazu die Grenzen der KI-Einstellungen; einstellbar unter KI und Websuche → KI-Empfehlungen,
  optional mit Websuche. Nur mit eingerichtetem KI-Anbieter. Neue Tabellen
  `ai_recommendations` und `dismissed_recommendations` (Migration 0027).
- Bibliothek: Jedes Buch, das Audiobookshelf zeigt, hat einen Knopf „In Audiobookshelf
  öffnen“ (Bücherliste, Serienseite, Autorenseite, Kalender), über die öffentliche Adresse.
- Beispiel-Compose für alles in einer Datei: `docker/compose.example.yaml` mit `env.example`.
  AudioARR startet immer, SearXNG, Audiobookshelf, Prowlarr, qBittorrent und SABnzbd über
  Profile (`COMPOSE_PROFILES`), dazu ein VPN-Block mit gluetun zum Einkommentieren
  ([docs/installation.md](docs/installation.md)). Die CI prüft die Datei bei jedem Lauf.
- SearXNG ist darin fertig eingerichtet: `settings.yml` mit JSON an und Limiter aus steht in
  der Compose-Datei selbst, es gibt keine eigene Datei mehr anzulegen. In AudioARR ist die
  Adresse `http://searxng:8080` vorbelegt, Einschalten reicht. Die Anleitung für YAMS nutzt
  denselben Block ([docs/websuche.md](docs/websuche.md)).
- Systemseite: Prüfung „Websuche (SearXNG)“, solange die Websuche an ist. Sie fragt keine
  Suchmaschine und meldet Probleme nur als Warnung.
- Der Verbindungstest von SearXNG nennt bei null Treffern die Suchmaschinen, die nicht
  geantwortet haben, und warum.
- KI-Anbieter Google AI Studio (Gemini): API-Key von aistudio.google.com/apikey, Modell leer
  ist `gemini-flash-latest`. Läuft auch in der kostenlosen Stufe: Limits pro Minute wartet
  AudioARR selbst ab, ein aufgebrauchtes Tageskontingent, ein Modell ohne kostenloses
  Kontingent und leeres Guthaben (HTTP 402) melden sich mit einer klaren deutschen Meldung.
  Keine Migration.
- Weitere KI-Anbieter: DeepSeek, Kimi (Moonshot AI), Qwen (Alibaba Cloud), GLM (Z.ai),
  OpenRouter, Groq, Mistral AI, xAI (Grok), OpenAI und jede OpenAI-kompatible Adresse
  (LiteLLM, vLLM, LM Studio, ...). Jeder mit eigenem Key und Modell; der Test zeigt bei DeepSeek,
  Kimi und OpenRouter das Guthaben.
- Ersatz bei Fehlern: Bis zu drei weitere KI-Anbieter, die der Reihe nach gefragt werden, wenn
  der gewählte nicht antworten kann (kein Guthaben, Ratenlimit, Serverfehler, nicht
  erreichbar). Jeder Versuch steht im Protokoll, der Verbindungstest prüft alle.
- „Alle mit ASIN zuordnen“ auf „Ordner ohne Buch“: schlägt alle ASINs gleich im Hintergrund
  bei Audible nach und ordnet die Ordner zu, auch die, bei denen es vorher scheiterte. Zeigt,
  wie viele noch offen sind und was der letzte Lauf tat. Ordner ohne ASIN führt ein Link zur
  KI-Prüfung („Bibliothek prüfen“, gefiltert auf „Nicht erkannt“).
- Papierkorb für Ordner ohne Buch, etwa Bücher in anderer Sprache (Filter „Nur andere
  Sprachen“): „In den Papierkorb“ verschiebt den Ordner per Umbenennen nach
  `.audioarr-papierkorb` in der Bibliothek (Audiobookshelf übergeht ihn), „Zurückholen“ legt ihn
  zurück.

### Behoben

- Ordner mit ASIN blieben stundenlang ohne Buch: Das Einlesen schlug nur 25 ASINs pro Lauf
  nach, also alle sechs Stunden. Jetzt stellt es den Rest gleich als eigenen Job ein.
- Lücken zeigten Bände als fehlend, die als andere Ausgabe (eigene ASIN bei Audible) schon da
  sind. Die zählen jetzt als vorhanden, auch auf den Serienseiten, bei Serienwünschen und in
  der Überwachung.
- Ein Band ohne Serie im Katalog (z. B. „00 - Kreuzweg der Raben“ in „The Witcher (DE)“) sollte
  sicher aus dem Serienordner verschoben werden. Jetzt gilt die Serie aus metadata.json oder
  Audiobookshelf; nennt keine Quelle eine Serie, kommt der Ordner zum Ansehen
  (`catalog_without_series`) statt in die Vorschläge.
- Eine falsche ASIN im Ordner (z. B. die einer spanischen Ausgabe bei „Foundation“ (DE)) ließ
  den Ordner ohne Buch. Jetzt sucht AudioARR stattdessen nach Titel, Autor und Sprache und
  ordnet die passende Ausgabe zu, als nicht sicher.
- HTTP 402 eines KI-Anbieters (z. B. Ollama Cloud ohne Guthaben) sagt jetzt „kein Guthaben“
  statt nur den Statuscode.
- „Bibliothek prüfen“: Die Filterzeile wird nicht mehr vom KI-Kasten überdeckt, wenn sie
  umbricht.

## 0.5.0 – 2026-11-19

Alles seit 0.4.0: Bibliothek prüfen, Umsortieren mit Probelauf und Rückgängig, KI-Prüfung des
Bestands. Die Datenbank wird beim ersten Start automatisch umgestellt (Migrationen 0025 und
0026, vorher eine Sicherung). Vorhandene Bücher verschiebt AudioARR nur nach einem Probelauf
und einer Freigabe; „Neue Ordner automatisch einsortieren“ ist anfangs aus.

Noch nicht gegen die echten Dienste geprüft, gehört in den Probebetrieb: Prüfung und
Umsortieren an einer echten Bibliothek (Rechte der Ordner, Hardlinks zu seedenden Downloads,
Hörfortschritt in Audiobookshelf nach dem Verschieben) und die KI-Prüfung mit einem echten
Modell.

### Neu

- Bibliothek prüfen (UP-24): Nach jedem Einlesen prüft AudioARR, ob jedes Buch nach dem
  Namensschema aus den Einstellungen liegt (Standard `Autor/Serie (DE)/NN - Titel`), auch Bücher,
  die von Hand in die Bibliothek gelegt wurden. Die Seite „Bibliothek prüfen“ (Link unter
  „Bestand“) zeigt pro Buch den Grund und den Sollpfad, ob die Zuordnung sicher ist, und
  welche Bücher neu sind. Einzelne Bücher lassen sich „so lassen“. Neue Tabelle
  `library_checks` (Migration 0025).
- Umsortieren (UP-25): Auf „Bibliothek prüfen“ Bücher auswählen, Probelauf ansehen, dann
  verschieben. Nur per Umbenennen im selben Dateisystem, nie kopieren: Hardlinks zu Downloads,
  die noch seeden, bleiben, Audiobookshelf behält Buch und Hörfortschritt (wird nach jedem Lauf
  geprüft). Abgelehnt wird, was belegt, gesperrt, auf einem anderen Dateisystem oder gerade in
  Arbeit ist. Jeder Lauf steht auf der Seite „Umsortieren“ und lässt sich rückgängig machen.
  Neue Einstellung „Neue Ordner automatisch einsortieren“ (Standard aus). Neue Tabelle
  `library_moves` (Migration 0026).
- KI-Prüfung des Bestands (UP-26): „Mit KI prüfen“ auf „Bibliothek prüfen“ erkennt Ordner
  ohne ASIN, prüft Zuordnungen gegen Laufzeit, Sprache, Sprecher, gekürzt und Hörspiel und
  schlägt bei widersprüchlichen Bandnummern eine vor. Treffer von Audible lassen sich mit einem
  Klick zuordnen, danach kann das Buch umsortiert werden. Höchstens zehn Ordner auf einmal, die
  Grenzen der KI-Einstellungen gelten, nichts ändert sich ohne Bestätigung.

## 0.4.0 – 2026-11-19

Alles seit 0.3.0: M4B-Umwandlung, die Request-App für Nutzer mit Entdecken, Rollen, Stand der
Anfragen, Nachrichten und Problem-Meldungen wie bei Seerr, Umzug per Knopf, Statistik, Usenet
über SABnzbd, Ratio- und Seed-Schutz für MyAnonamouse und Listen aus Goodreads, Hardcover und
Audible. Die Datenbank wird beim ersten Start automatisch umgestellt (Migrationen 0015 bis
0024, vorher eine Sicherung). Vor dem Update „Geändert“ lesen: Anmeldung über Audiobookshelf
und über den Header des Reverse-Proxys gibt es nur noch für Admins.

Noch nicht gegen die echten Dienste geprüft, gehört in den Probebetrieb: Rollen aus Keycloak
und die Verknüpfung der Audiobookshelf-Konten, Web-Push (braucht HTTPS), die M4B-Umwandlung an
echten Büchern, SABnzbd, die eigene Sitzung bei MyAnonamouse (über gluetun), die Listen von
Goodreads, Hardcover und Audible, der Umzug auf einen anderen Host und die Hörzeit in der
Statistik.

### Neu

- Listen aus Goodreads, Hardcover und Audible (UP-20): Wer erweitert anfragen darf, verbindet ein
  Goodreads-Regal (RSS, auch privat mit Schlüssel), einen Goodreads-Export (CSV), Hardcover
  („Want to Read“, „Currently Reading“ oder eine eigene Liste) oder den Audible-Merkzettel (nach
  einer Anmeldung bei Amazon als Gerät, wie die Audible-App). AudioARR gleicht regelmäßig ab und
  fragt neue Bücher im Namen der Person an, mit ihren Rechten, ihrer Freigabe und ihren Grenzen;
  angekündigte Bücher kommen auf ihre Merkliste. Unklare Treffer lassen sich mit Vorschlägen von
  Audible zuordnen. Admin-Seite „Listen“, in der Request-App „Profil → Meine Listen“, API unter
  `/api/v1/lists`, neue Tabellen `import_lists` und `import_list_items` (Migration 0024)
  ([docs/listen.md](docs/listen.md)).
- Ratio- und Seed-Schutz für MyAnonamouse (UP-21): Die Ratio-Grenze geht erst nach der
  Mindest-Seedzeit an qBittorrent, vorher angehaltene Downloads startet AudioARR wieder, und
  droht ein Hit & Run (angehalten, Fehler, verschwunden, Frist nicht mehr zu schaffen), warnt es
  in Aktivität, Systemseite und Benachrichtigungen. Automatische Downloads halten Abstand zur
  Grenze unbefriedigter Torrents. Mit einer eigenen Sitzung (`mam_id`, optional über einen
  Proxy wie gluetun) liest AudioARR das Konto alle 30 Minuten, lädt bei niedriger Ratio nur
  Freeleech oder mit Freeleech-Wedge, setzt Wedges ab einer Größe ein und warnt vor vollen
  Bonuspunkten und neuen Hit & Runs. Bonuspunkte gibt AudioARR nie aus. Neuer Reiter
  Einstellungen → MyAnonamouse, API unter `/api/v1/mam`, Migration 0023
  ([docs/mam.md](docs/mam.md)).
- Usenet als zweite Quelle (AP-048): Usenet-Indexer aus Prowlarr (Schalter „Usenet-Indexer
  mitsuchen“), Download über SABnzbd (neuer Abschnitt `sabnzbd` mit Verbindungstest). Kein
  Seeding; ein fehlgeschlagener Auftrag wird entfernt, das Release gesperrt und neu gesucht;
  nach dem Import räumt AudioARR Auftrag und Ordner weg. Bevorzugte Quelle in der Suche
  (`search.preferred_protocol`), Abzeichen „Usenet“ in der Trefferliste,
  `GET /api/v1/downloads/clients`. Keine Migration ([docs/usenet.md](docs/usenet.md)).
- Umzug per Knopf (UP-23): „Umzugspaket“ auf der Systemseite lädt eine frische Sicherung mit
  allen Einstellungen, Tokens, Wünschen und dem Verlauf herunter, mit einem Passwort
  verschlüsselt (scrypt, AES-256-GCM). Auf dem neuen Host übernimmt die Einrichtungsseite das
  Paket mit dem Einrichtungscode („Von einem anderen AudioARR übernehmen“), auf einem
  eingerichteten AudioARR geht es über „Hochladen“. „Jetzt neu starten“ macht eine
  Wiederherstellung sofort wirksam, ohne den Container anzufassen. Nach einer Wiederherstellung
  zeigt die Systemseite einen Hinweis und prüft Verbindungen und Ordner sofort. Kommandozeile:
  `audioarr export`, `audioarr restore` nimmt auch Umzugspakete
  ([docs/betrieb.md](docs/betrieb.md#umzug-auf-einen-anderen-host)).
- M4B-Umwandlung über den Encoder von Audiobookshelf: nach dem Import, nach dem Seeden (mit
  längster Wartezeit) oder nur von Hand, nach den Regeln des Qualitätsprofils (AAC ohne
  Neukodierung, MP3 nur wenn erlaubt). Verlinkte Dateien bekommen vorher eine eigene Kopie, damit
  der Torrent heil bleibt; danach prüft AudioARR Laufzeit, Kapitel, Titel und Serie. Kapitel aus
  den Dateien, den Dateinamen oder von Audible, nichtssagende Namen werden „Kapitel N“ und lassen
  sich umbenennen. Neuer Einstellungsabschnitt `m4b`, API unter `/api/v1/m4b`, neue Tabelle
  `m4b_conversions` (Migration 0015) ([docs/m4b.md](docs/m4b.md)).
- Oberfläche zur M4B-Umwandlung: Abschnitt „M4B-Umwandlung“ unter Einstellungen → Bibliothek,
  Abschnitt „M4B“ auf der Wunsch-Seite mit Zustand, Abbrechen, Erneut, Starten und den Kapiteln
  zum Umbenennen und Bestätigen.
- KI-Vorschläge für Kapitelnamen: Heißen Kapitel nur „Kapitel N“, sucht AudioARR (mit SearXNG)
  das Inhaltsverzeichnis im Web, das Modell ordnet die Namen über Start und Länge zu. Der
  Kapitel-Editor trägt sie per Knopf in die Felder ein, gespeichert wird erst beim Bestätigen
  ([docs/ki.md](docs/ki.md#kapitelnamen-ap-102)).
- Request-App unter `/app` (AP-183): eigene Oberfläche für Nutzer mit Anmeldung nur über
  Keycloak, „Meine Anfragen“ und Profil, auf dem Handy mit Leiste unten. Nutzer landen nach der
  Anmeldung dort, Admins erreichen sie über „Request-App“. Optional eine eigene Adresse
  (`portal.app_url`), auf der alles in der Request-App landet und die Anmeldung über Keycloak
  dorthin zurückkommt ([docs/portal.md](docs/portal.md#zwei-oberflächen)).
- Stand jeder Anfrage in Stufen, wie bei Seerr: wartet auf Freigabe, wird gesucht (mit nächster
  Suche), lädt (Prozent und Restzeit), wird importiert, M4B wird erstellt, verfügbar. Serien mit
  „5 von 12 Bänden verfügbar“. Portal-Nutzer sehen keine Release-Namen mehr. Neue Spalte
  `downloads.eta_seconds` (Migration 0016) ([docs/oberflaeche.md](docs/oberflaeche.md#stand-einer-anfrage-ap-190)).
- „In Audiobookshelf öffnen“ bei verfügbaren Anfragen, Suchtreffern in der Bibliothek, Serien-
  und Autorenseiten und in der Mail „ist da“. Neue Einstellung „Adresse für Nutzer“ unter
  Audiobookshelf ([docs/bibliothek.md](docs/bibliothek.md#links-in-audiobookshelf-ap-191)).
- Nachrichten pro Person: Jede Person wählt im Profil die Anlässe (freigegeben, abgelehnt,
  lädt, verfügbar mit Link, Antwort auf eine Meldung, Merkliste), den Weg (Push, E-Mail oder
  beides) und die Sprache. Web-Push an Browser und installierte App ohne fremden Dienst, mit
  eigenen Schlüsseln. „Benachrichtige mich“ an jeder Anfrage, Push bei neuen Anfragen für
  Admins. Neue Tabellen `notification_preferences`, `push_subscriptions`, `wish_followers`
  (Migration 0017) ([docs/benachrichtigungen.md](docs/benachrichtigungen.md#nachrichten-pro-person-ap-192)).
- Entdecken, die Startseite der Request-App (`/app`) wie bei Seerr: Reihen mit Covern
  (Neuerscheinungen, Beliebt, Neu in Serien der Bibliothek, Neu von Lieblingssprechern, Zuletzt
  angefragt, Neu in der Bibliothek, Demnächst), alles aus dem Katalog von Audible ohne Token.
  Schalter „Nur Deutsch / Nur Englisch“, Suche nach Büchern, Serien, Autoren und Sprechern.
  Admins wählen und sortieren die Reihen (Einstellungsabschnitt `discover`)
  ([docs/entdecken.md](docs/entdecken.md)).
- Seiten für Buch (weitere Ausgaben, ähnliche Titel, Anfrage-Dialog mit Ausgabe und „Nur genau
  diese Ausgabe“), Serie (komplett anfragen, einzelne Bände abwählen: `skip_asins` an
  `POST /wishes`), Autor und Sprecher. Sprechern lässt sich folgen; neue Tabelle
  `favorite_narrators` (Migration 0018). API unter `/api/v1/discover`.
- Probleme melden wie bei Seerr: „Problem melden“ an verfügbaren Anfragen mit Grund und Text,
  daraus eine Unterhaltung mit den Admins (`/reports`, für Nutzer `/app/reports`). Admins
  können direkt neu suchen: Das Release kommt auf die Sperrliste, ein Ersatz ersetzt den Ordner,
  auch wenn er nicht besser ist. Die meldende Person bekommt Antworten und „erledigt“ als
  Nachricht. Neue Tabellen `problem_reports`, `problem_report_messages` (Migration 0019)
  ([docs/meldungen.md](docs/meldungen.md)).
- AudioARR lässt sich als App installieren (Handy und Desktop): Manifest und Icons, der Service
  Worker hält die App-Hülle bereit, damit sie schnell und auch ohne Verbindung öffnet, und
  speichert bis zu 300 Cover. Die API wird nie zwischengespeichert
  ([docs/entdecken.md](docs/entdecken.md#als-app-installieren-ap-172)).
- Rollen und Rechte wie bei Seerr (AP-180): einzelne Rechte (wünschen, Serien, ohne Freigabe,
  erweitert, alle Anfragen sehen, Anfragen verwalten, Probleme melden und verwalten, Nutzer
  verwalten) und Rollen als Vorlagen: Admin, Freigeber, Vertrauter Nutzer, Nutzer, Gast, dazu
  eigene. Keycloak-Gruppen oder Keycloak-Rollen führen zu einer Rolle, dazu eine Standardrolle
  (Einstellungen → Rollen, API `/api/v1/roles`). Freigeber arbeiten im Admin-Bereich, sehen aber
  nur die Wünsche. Neue Seite „Nutzer“ mit abweichenden Rechten pro Nutzer. Profil mit Rolle,
  Rechten, Name und Bild aus Keycloak und eigener Sprache. Optional „Beim Abmelden auch bei
  Keycloak abmelden“. Neue Spalten in `users` (Migration 0020)
  ([docs/portal.md](docs/portal.md#rollen-und-rechte)).
- Schneller freigeben wie bei Seerr (AP-181): Zähler wartender Wünsche in der Navigation,
  mehrere Wünsche auf einmal freigeben oder ablehnen, Filter nach Stand und Person, vor der
  Freigabe Ausgabe, Sprache (anderes Buch aus der Katalogsuche) oder Qualitätsprofil ändern, im
  Namen einer Person wünschen (zählt für sie, ohne Freigabe). Neue Aufrufe `POST /wishes/approve`,
  `POST /wishes/reject`, `PATCH /wishes/{id}`, `GET /wishes/{id}/choices`, `GET /wishes/summary`
  ([docs/portal.md](docs/portal.md#schnell-freigeben-ap-181)).
- Audiobookshelf-Konten verknüpfen (AP-173): AudioARR liest die Konten mit seinem Admin-Token und
  verknüpft jede Person automatisch mit dem Konto gleichen Namens (bevorzugt eines mit
  Keycloak-Anmeldung), sonst mit der gleichen E-Mail-Adresse, beim Start und jede Stunde. In der
  Liste „Nutzer“ lässt sich ein Konto von Hand wählen oder keines; das Profil zeigt das Konto.
  Neue Aufrufe `GET /users/abs-accounts`, `POST /users/abs-link`, `PUT /users/{id}/abs-link`,
  neue Spalte `users.abs_link_manual` (Migration 0020)
  ([docs/portal.md](docs/portal.md#audiobookshelf-konten-ap-173)).
- Merkliste wie bei Seerr (AP-182): „Merken“ an jedem Buch der Request-App, die Merkliste im
  Profil mit Erscheinungsdatum. Angekündigte Bücher fragt AudioARR am Erscheinungstag im Namen
  der Person an, ihre Rechte entscheiden über die Freigabe. „Serie folgen“ (Recht „erweitert
  wünschen“) setzt neue Bände auf die Merkliste. Nachricht über die persönlichen
  Benachrichtigungen. Job `watchlist.check`, Tabellen `watchlist_items` und `series_follows`
  (Migration 0021) ([docs/portal.md](docs/portal.md#merkliste-und-serie-folgen-ap-182)).
- Anfragen in der Request-App: „Meine Anfragen“ zeigt Stand, Fortschritt und den Link nach
  Audiobookshelf, jede Anfrage hat eine eigene Seite (`/app/requests/{id}`) mit den Schritten,
  „Benachrichtige mich“ und „Problem melden“. Mail und Push an Nutzer verlinken dorthin statt auf
  den Admin-Bereich, alte Links leitet die App um
  ([docs/oberflaeche.md](docs/oberflaeche.md#request-app-nutzer)).
- Problem-Meldungen folgen den Rechten aus AP-180: Melden braucht „Probleme melden“, alle
  Meldungen sehen, als Team antworten und neu suchen „Probleme verwalten“ (Rolle Freigeber).
  Bisher ging das nur für Admins ([docs/meldungen.md](docs/meldungen.md#rechte)).
- Neue Reihen auf der Entdecken-Seite aus den eigenen Anfragen: „Weiter in der Serie“, „Weil du …
  angefragt hast“, „Mehr von <Autor>“ und „Mehr mit <Sprecher>“. Wer die Reihen schon
  angepasst hat, schaltet sie unter „Reihen anpassen“ ein
  ([docs/entdecken.md](docs/entdecken.md#reihen-aus-den-eigenen-anfragen-ap-175)).
- Die Reihen aus den eigenen Anfragen folgen auch dem Hörverlauf in Audiobookshelf, für Nutzer
  mit verknüpftem Konto: was fertig oder zu mindestens 5 % gehört ist, zählt mit, fünf Minuten
  zwischengespeichert. Die Knöpfe zum Anfragen auf den Entdecken-Seiten erscheinen nur mit dem
  passenden Recht.
- Bestand zu M4B (AP-078): Unter Bibliothek → „Mehrteilige Bücher zu M4B umwandeln“ lassen sich
  Bücher aus dem alten Bestand mit mehreren Dateien einzeln oder in Gruppen bis 20 umwandeln.
  Ein Probelauf zeigt vorher pro Buch, was passiert (ohne Neukodierung, neu kodiert, übersprungen
  oder warum nicht), dazu Kapitel, verlinkte Dateien und den Platzbedarf; gestartet werden nur
  die Bücher, die er zeigt. API `GET /m4b/library`, `POST /m4b/library/plan` und
  `/m4b/library/convert` ([docs/m4b.md](docs/m4b.md#bestand-umbauen-ap-078)).
- Eigene ffmpeg-Pipeline für M4B (AP-079): als Werkzeug wählbar (Einstellung `m4b.engine`, pro
  Umwandlung „Mit ffmpeg erneut“) und standardmäßig Ersatz, wenn der Encoder von Audiobookshelf
  scheitert (`m4b.ffmpeg_fallback`). Sie baut die M4B in einem versteckten Ordner, prüft Laufzeit
  und Kapitel und tauscht erst dann; die Originale kommen nach `.audioarr-recycle`, verlinkte
  Downloads bleiben unberührt. Neue Spalte `m4b_conversions.engine` (Migration 0022)
  ([docs/m4b.md](docs/m4b.md#eigene-ffmpeg-pipeline-ap-079)).
- Fortschritt der M4B-Umwandlung in Prozent: live über den Socket von Audiobookshelf (nur
  während eines Encodes verbunden) oder von ffmpeg, als Balken mit Zahl
  ([docs/m4b.md](docs/m4b.md#fortschritt-in-prozent-ap-073)).
- Statistik-Seite (`/stats`, nur Admins, UP-22): belegter und freier Platz von Bibliothek und
  Downloads, Bibliothek nach Format und Sprache mit den größten Büchern, Anfragen pro Person und
  pro Monat, Downloads mit Datenmenge, Ratio, Seed-Zeit und Indexer, dazu aus Audiobookshelf die
  Hörzeit pro Person und die meistgehörten Autoren, Bücher und Sprecher. API
  `/api/v1/stats` und `/api/v1/stats/listening`, keine Migration
  ([docs/statistik.md](docs/statistik.md)).

### Behoben

- Beim Beenden lässt AudioARR den laufenden Durchgang der Benachrichtigungen erst zu Ende
  laufen. Vorher konnte ein Abbruch mitten im Schreiben die Datenbank gesperrt lassen
  („database is locked“), bis der Prozess endete.
- Prowlarr sperrt MyAnonamouse (HTTP 429): Die Meldung ist jetzt deutsch und nennt den Grund aus
  Prowlarr (gesperrt nach fehlgeschlagenen Suchen oder Suchgrenze erreicht) und die Uhrzeit, bis zu
  der gesperrt ist, bei einer Sperre nach Fehlschlägen auch die Ursache aus dem Log von Prowlarr
  (etwa „Sitzung bei MyAnonamouse (mam_id) abgelaufen“). AudioARR merkt sich die Sperre,
  automatische Suchen fragen bis dahin nicht mehr und `search.missing` stellt keine neuen ein;
  „Jetzt suchen“ fragt weiter nach. Automatische Suchen haben mindestens 10 Sekunden Abstand.
  Verbindungstest und Systemseite zeigen einen in Prowlarr gesperrten MAM-Eintrag
  ([docs/suche.md](docs/suche.md#gesperrte-indexer-http-429)).

### Geändert

- Konten von Audiobookshelf und der Header des Reverse-Proxys ergeben nur noch Admin oder keinen
  Zugang. Wer darüber bisher das Wunsch-Portal nutzte, meldet sich jetzt über Keycloak an der
  Request-App an (AP-183).
- Die Felder „Erlaubte Gruppen“ und „Admin-Gruppen“ der Keycloak-Einstellungen gehen in den
  Rollen auf. Bis die Rollen einmal gespeichert sind, gelten sie weiter, es ändert sich also
  nichts. Die Liste der Nutzer steht jetzt unter „Nutzer“ in der Navigation statt unter
  Einstellungen → Wunsch-Portal. `POST /auth/logout` antwortet mit 200 und
  `provider_logout_url` statt 204 (AP-180).

## 0.3.0 – 2026-11-18

Alles seit 0.2.0 außer der M4B-Umwandlung: Überwachung, Kalender,
Upgrades, Benachrichtigungen, Systemseite, KI und Websuche, Hardcover, weitere Anmeldewege.
Die Datenbank wird beim ersten Start automatisch umgestellt (Migrationen 0010 bis 0014,
vorher eine Sicherung).

### Neu

- Testumgebung für die Entwicklung: `docker/compose.dev.yaml` mit Prowlarr, qBittorrent und
  Audiobookshelf ([docs/entwicklung.md](docs/entwicklung.md)). Dazu die Muss-Anforderungen mit
  Abnahmekriterien ([docs/anforderungen.md](docs/anforderungen.md)) und Checklisten für die
  Abnahme pro Meilenstein ([docs/abnahme.md](docs/abnahme.md)).
- Anmeldung über den Header eines Reverse-Proxys (Authelia, Authentik): Kommt eine Anfrage
  direkt von einer eingetragenen Adresse des Proxys, gilt der Benutzername aus dem Header
  (Vorgabe `Remote-User`), Rollen über Gruppen wie bei Keycloak. Einschalten unter
  Einstellungen → Anmeldung.
- Anmeldung mit dem Konto von Audiobookshelf: Benutzername und Passwort aus Audiobookshelf
  gehen auch bei AudioARR. Je Kontotyp einstellbar, wer Admin ist und wer das Wunsch-Portal
  nutzt (Vorgabe: Root und Admin sind Admins, Benutzer im Portal, Gäste nicht). Einschalten
  unter Einstellungen → Anmeldung.
- Audiobookshelf springt für Audible ein: Antwortet Audible nicht, kommen Suche und
  Wünschen über die Suche von Audiobookshelf (Anbieter Audible) weiter. Die Suchseite weist
  darauf hin, Serien und Erscheinungstermine können dann unvollständig sein.
- Hardcover als zweite Quelle für Serien: Bände, die Audible ohne Nummer führt, bekommen die
  Nummer von Hardcover, vorhandene Nummern bleiben. Auf der Serienseite zeigt „Mit Hardcover
  abgleichen“ abweichende Nummern und Bücher der Serie, die es (noch) nicht als Hörbuch im
  Katalog gibt. Token und Verbindungstest unter Einstellungen → Metadaten.
- Überwachung von Serien und Autoren: Neue Bände einer überwachten Serie und neue Bücher eines
  überwachten Autors (in einer gewählten Sprache) werden am Erscheinungstag von selbst
  gewünscht und gesucht, mit eigenem Qualitätsprofil. Einschalten auf der Serien- und
  Autorenseite oder beim Serienwunsch. Prüfung beim Start, alle 6 Stunden und auf Knopfdruck
  (`POST /api/v1/monitoring/check`), pro Serie und Autor höchstens einmal am Tag bei Audible.
- Seite „Kalender“: was gesucht wird und wann die nächste Suche kommt, angekündigte Bücher der
  nächsten 12 Monate nach Monat, kürzlich erschienene Bücher, jeweils mit vorhanden, gewünscht
  oder fehlt.
- Wünsche für angekündigte Bücher warten auf den Erscheinungstag, bevor die regelmäßige Suche
  sie versucht. Das schont das Suchkontingent bei MyAnonamouse.
- Upgrades: „Besser suchen“ bei Büchern in der Bibliothek, die ihr Qualitätsprofil nicht
  erfüllen (etwa MP3, wenn M4B an erster Stelle steht). Ein besseres Release ersetzt das Buch,
  die alte Fassung kommt nach `.audioarr-recycle` in der Bibliothek, gelöscht wird nichts.
  Profile mit „Upgrades“ suchen nach einem Import von selbst weiter, einmal pro Woche.
- Ein gewünschtes Buch, das inzwischen in der Bibliothek liegt, wird vor der Suche als erfüllt
  markiert, statt ein zweites Mal geladen zu werden.
- Vorhandene Downloads übernehmen: Die Seite „Vorhandene Downloads“ (unter Aktivität) zeigt die
  Hörbücher im Download-Ordner, die AudioARR nicht selbst geladen hat, mit einem passenden
  offenen Wunsch als Vorschlag. Zuordnen per Wunsch, ASIN oder Audible-Suche, dann importiert
  AudioARR sie wie einen eigenen Download. Ein Import erfüllt dabei alle wartenden Wünsche für
  dasselbe Buch.
- Sammel-Releases: Findet sich für einen Band einer Serie kein einzelnes Release, sucht
  AudioARR auch nach Sammel-Releases der Serie („Das Rad der Zeit 1-3“). Eines mit dem Band im
  Bereich wird geladen wie ein einzelnes Buch, die anderen enthaltenen Bände warten so lange.
  Danach wird der Download auf die Bände verteilt und jeder gewünschte Band einzeln
  importiert. Sammel-Releases ohne Bandangabe („Box Set“) lädt AudioARR nie von selbst.
- Cover in voller Auflösung: Beim Import holt AudioARR das Original-Cover von Audible (meist
  2400 Pixel statt 1024). Hat Audible keines, fragt AudioARR über Audiobookshelf bei iTunes
  nach. Ein kleines Katalog-Cover weicht einem größeren aus dem Download. Der Import zeigt,
  woher das Cover kommt und wie groß es ist; Cover unter 500 Pixeln sind eine Warnung.
- Benachrichtigungen per E-Mail, Matrix, ntfy und Webhook (JSON oder Discord): wenn ein
  Hörbuch verfügbar ist, wenn ein Import oder ein Wunsch eine Entscheidung braucht und bei
  Fehlern, auf Wunsch auch Alltägliches. Jeder Kanal mit Testnachricht, darunter ein Protokoll
  der gesendeten Nachrichten. Fehlgeschlagene Aufgaben stehen jetzt als „Aufgabe
  fehlgeschlagen“ im Verlauf ([docs/benachrichtigungen.md](docs/benachrichtigungen.md)).
- Wunsch-Portal: Wünschende bekommen auf Wunsch eine E-Mail bei Freigabe, Ablehnung und wenn
  das Buch in Audiobookshelf ist. Neue Tabellen `notification_deliveries` und
  `notification_cursors` (Migration 0012).
- KI-Anbieter „Claude API (Anthropic)“ mit API-Key und Modellauswahl (Standard
  `claude-opus-5-5`), Verbindungstest ohne Kosten. Grenzen für alle Anbieter: Tokens in
  24 Stunden (500.000), geschätzte Kosten pro Monat (10 USD), Ausgabe pro Antwort (16.000).
  „Verbrauch und Protokoll“ unter Einstellungen → KI und Websuche zeigt jeden KI-Aufruf mit
  Anfrage, Antwort, Tokens und Kosten. Neue Tabelle `ai_calls` (Migration 0011)
  ([docs/ki.md](docs/ki.md)).
- KI-Rat zu unklaren Treffern: Auf der Wunschseite prüft „KI fragen“, welcher Treffer das
  gewünschte Buch ist, mit Urteil und Begründung je Treffer und höchstens einer Empfehlung.
  Geladen wird weiter nur über den Knopf am Treffer ([docs/ki.md](docs/ki.md)).
- Wünsche in eigenen Worten: „Hol mir die nächsten Bände von … auf Deutsch“ unter Wünsche.
  Die KI liest, was gemeint ist, AudioARR sucht die Serie bei Audible und zeigt die passenden
  Bände zum Wünschen ([docs/ki.md](docs/ki.md)).
- Websuche über eine eigene SearXNG-Instanz für die KI-Hilfen: Verbindungstest, Treffer pro
  Suche und Seiten pro Aufgabe einstellbar. Gelesen werden nur Seiten aus den Suchergebnissen
  und nie Adressen im lokalen Netz. Anleitung mit Compose-Eintrag in
  [docs/websuche.md](docs/websuche.md).
- KI-Hilfe für die Angaben einer Serie: Auf der Serienseite sucht „Vorschläge holen“ im Netz
  nach der Reihenfolge und schlägt Bandnummern sowie fehlende Untertitel, Erscheinungsdaten und
  Beschreibungen vor, mit Begründung und Quellen. Übernommen wird nur, was angehakt und
  bestätigt ist ([docs/ki.md](docs/ki.md)).
- Angaben von Hand korrigieren: `PATCH /api/v1/books/{id}` für Titel, Untertitel, Beschreibung
  und Erscheinungsdatum, `PATCH /api/v1/series/{id}/books/{book_id}` für die Bandnummer. Eine
  von Hand gesetzte Nummer bleibt bei späteren Abrufen von Audible stehen, bis das Schloss
  neben ihr sie wieder freigibt. Neue Spalte `series_books.position_locked` (Migration 0014).
- Live-Aktualisierung: Aktivität, Wünsche und die Wunschseite zeigen neue Einträge im Verlauf
  sofort, über Server-Sent Events unter `GET /api/v1/events`. Portal-Nutzer bekommen nur
  Ereignisse eigener Wünsche ([docs/oberflaeche.md](docs/oberflaeche.md#live-aktualisierung)).
- Systemseite: Zustandsprüfungen (Datenbank, Werkzeuge, Speicherplatz, Verbindungen, Aufgaben,
  Importe, Downloads, Benachrichtigungen, Sicherungen), wiederkehrende und letzte Aufgaben mit
  Wiederholen, Abbrechen, Abschalten und „Jetzt ausführen“, Sicherungen mit Herunterladen,
  Einspielen und Löschen, Protokoll der letzten Zeilen
  ([docs/betrieb.md](docs/betrieb.md#systemseite)).
- Kennzahlen für Prometheus unter `/metrics`, nur mit API-Key (auch als
  `Authorization: Bearer`). `/healthz` bleibt offen und schlank
  ([docs/betrieb.md](docs/betrieb.md#überwachung)).
- Betrieb: Anleitung für die erste Inbetriebnahme und Updates
  ([docs/betrieb.md](docs/betrieb.md#erste-inbetriebnahme)).

## 0.2.0 – 2026-11-18

Rückmeldungen aus dem ersten Probebetrieb.

### Neu

- KI-Anbieter „Ollama Cloud (Abo)“ mit eigenem API-Key und Modellauswahl. Der Verbindungstest
  prüft den Key und zeigt das verbleibende Guthaben im Abo. Die KI-Funktionen selbst folgen.
- Wunsch-Suche: Umschalter „Bücher“ und „Serien“. Die Seriensuche zeigt Serien mit Autor,
  Sprache und Zahl der Bände, ein Klick öffnet die Bände zum Wünschen.
- Sprache überall als Kürzel DE oder EN neben dem Titel: Suchtreffer, Serien, Wünsche,
  Releases und Bibliothek. Ein Release in einer anderen Sprache als der Wunsch ist gelb
  markiert, eine unbekannte Sprache zeigt „?“.
- Nach dem Import lässt AudioARR das Buch in Audiobookshelf bei Audible abgleichen („Treffer“),
  über die ASIN der importierten Ausgabe. Abschaltbar in den Einstellungen von Audiobookshelf.
- MyAnonamouse-Eintrag in den Einstellungen von Prowlarr wählbar.
- Wunsch-Portal, Teil 1: Rollen Admin und Nutzer über Keycloak-Gruppen („Admin-Gruppen“).
  Nutzer suchen und wünschen, ihre Wünsche warten auf die Freigabe durch einen Admin, sie sehen
  nur die eigenen. Alles andere ist für sie gesperrt, auch über die API
  ([docs/portal.md](docs/portal.md)).
- Wunsch-Portal, Teil 2: Oberfläche. Portal-Nutzer sehen nur „Wünsche“ (suchen, wünschen,
  eigene Wünsche, zurückziehen solange sie warten). Admins sehen oben „Warten auf Freigabe“ mit
  Freigeben und Ablehnen (mit Grund). Neue Felder: „Admin-Gruppen“ unter Anmeldung, Tab
  „Wunsch-Portal“ mit „Freigabe nötig“.
- Wunsch-Portal, Teil 3: Grenzen pro Nutzer. Vorgaben für offene Wünsche (20) und Wünsche in
  7 Tagen (10), pro Nutzer überschreibbar, dazu eigene Suchsprache und „Ohne Freigabe“. Liste
  „Nutzer“ unter Einstellungen → Wunsch-Portal; Nutzer sehen unter der Suche, was verbraucht ist.
  Neue Tabelle `users` (Migration 0009), jede Anmeldung trägt sich dort ein.

### Korrigiert

- Die Suche fragt nur noch MyAnonamouse, und dort nur einen Eintrag in Prowlarr. Bisher gingen
  Suchen an alle Indexer mit Hörbüchern, auch an andere Tracker und an jeden MAM-Eintrag.
- Sperrt Prowlarr den Indexer (HTTP 429), wartet die Suche, bis die Sperre abläuft, statt
  weiter zu fragen. Die interaktive Suche antwortet dann mit 503 und `Retry-After`.

## 0.1.0 – 2026-11-18

Erster Stand für den Probebetrieb: Ein Wunsch wird gesucht, geladen, importiert und in
Audiobookshelf geprüft.

### Neu

- Anmeldung mit Keycloak (OIDC), Admin-Notzugang und API-Key.
- Einstellungen in der Oberfläche, Zugangsdaten verschlüsselt, mit Verbindungstests.
- Katalog aus Audible mit Kapiteln von Audnexus; Wünsche für Bücher und ganze Serien.
- Suche über Prowlarr (nur MAM), Bewertung nach Qualitätsprofil, sichere Treffer werden von
  selbst geladen, unsichere zur Auswahl angeboten.
- Downloads in qBittorrent: eigene Kategorie, Seed-Grenzen, Aufräumen nach dem Seeden,
  Sperrliste für fehlgeschlagene Releases, nach drei Fehlversuchen Auswahl von Hand.
- Fehlerfälle: qBittorrent nicht erreichbar, VPN getrennt, Torrent gelöscht.
- Import in die Bibliothek (Hardlink oder Kopie, Benennung, `metadata.json`) und Prüfung in
  Audiobookshelf; Import von Hand.
- Bestand aus Audiobookshelf einlesen, Lücken in Serien zeigen, Ordner von Hand zuordnen.
- Tägliche Sicherung von Datenbank und Schlüssel, Wiederherstellung über Oberfläche oder
  Kommandozeile, Rückweg auf eine ältere Version.
- Image auf GHCR für `main` und jedes Release.
