# Abnahme pro Meilenstein

Checklisten für den Probebetrieb, bevor ein Meilenstein als erreicht gilt (AP-133). Die Punkte prüfen das Ergebnis aus Sicht der Nutzung, nicht den Code; was die Tests
schon abdecken, steht bei den Anforderungen in [anforderungen.md](anforderungen.md) (Nummern
W-, O-, S-).

So geht es:

- Probebetrieb mit YAMS gegen eine **Test-Bibliothek in einem eigenen Ordner**, nicht gegen
  `/srv/media/books` (Einstellungen → Bibliothek, siehe [betrieb.md](betrieb.md)). Erst wenn
  M3 dort durch ist, kommt die echte Bibliothek.
- Pro Punkt: erfüllt, nicht erfüllt (mit kurzer Beschreibung) oder nicht geprüft. Was nicht
  erfüllt ist, wird ein Issue.
- Das Ergebnis eines Durchgangs mit Version von AudioARR und Datum festhalten. Keine
  Zugangsdaten, Tokens oder internen Adressen hineinschreiben.

## M0 – Grundlagen

Ergebnis laut Plan: Ein leerer Build läuft in der CI.

- [ ] Ein Pull Request löst die Prüfung auf einem GitHub-Runner aus, sie wird grün.
- [ ] Im Repository stehen keine Zugangsdaten.

## M1 – Fundament

Ergebnis laut Plan: Container läuft im LXC und zeigt die vorhandene Bibliothek mit
Serienlücken an.

- [ ] Das Image startet mit dem Compose-Eintrag aus [betrieb.md](betrieb.md), `/healthz`
      antwortet, der Container läuft nicht als root.
- [ ] Ohne Anmeldung zeigt AudioARR nur die Anmeldeseite; der Einrichtungscode steht im Log.
- [ ] Nach dem Eintragen von Audiobookshelf und Bibliothek zeigt die Bibliothek ungefähr so
      viele Bücher wie Audiobookshelf. Abweichungen erklärt die Seite „Nicht zugeordnet“.
- [ ] Drei bekannte Serien stichprobenartig: Bände, Reihenfolge und fehlende Bände stimmen.
- [ ] Die Bibliothek bleibt unverändert: Nach dem Einlesen sind keine Dateien neuer als vorher
      (zum Beispiel `find <Bibliothek> -newer <Zeitstempel-Datei>` ist leer).
- [ ] Tokens sind nach dem Speichern nicht mehr lesbar, weder in der Oberfläche noch im Log.

## M2 – Suchen & Laden

Ergebnis laut Plan: Ein Hörbuch lässt sich wünschen, suchen und herunterladen.

- [ ] Verbindungstest für Prowlarr und qBittorrent ist grün.
- [ ] Ein Buch wünschen (W-1). Die Sprache ist bei Treffern, Wünschen und Releases als DE/EN
      zu sehen.
- [ ] Gezielt nach einer Serie suchen und sie öffnen; fehlende Bände sind erkennbar.
- [ ] Die Release-Suche zeigt Treffer mit Punktzahl und Begründung; ein Treffer lässt sich von
      Hand wählen.
- [ ] Der Download landet in qBittorrent in der eigenen Kategorie und im eigenen Unterordner
      unter `downloads/torrents`.
- [ ] Downloads anderer Programme (Sonarr, Radarr) bleiben unberührt.

## M3 – Wunsch bis Audiobookshelf (erste nutzbare Version)

Ergebnis laut Plan: Ein Wunsch landet ohne Handgriffe richtig einsortiert in Audiobookshelf.
Hier zählt die Kernanforderung, deshalb mit mehreren Büchern.

- [ ] Ein Buch einer neuen Serie: kommt ohne Klick an (W-2), Ordner wie O-1, Audiobookshelf
      zeigt Serie und Band.
- [ ] Ein weiterer Band einer Serie, die schon in der Test-Bibliothek liegt (ohne Sprachzusatz,
      Autor anders geschrieben): landet in den vorhandenen Ordnern (O-2).
- [ ] Ein Hörbuch aus vielen Dateien oder mit CD-Ordnern: Reihenfolge stimmt in Audiobookshelf
      (O-5).
- [ ] Eine Serie wünschen, von der Bände schon da sind: nur die fehlenden kommen (W-4).
- [ ] Ein deutsches Buch einer Serie, die es auch auf Englisch gibt: landet in der deutschen
      Serie (S-1).
- [ ] Ein zweifelhafter Fall (falsche Sprache, Band schon belegt): AudioARR fragt nach, statt
      einzusortieren (S-3), und die Frage lässt sich in der Oberfläche beantworten.
- [ ] qBittorrent während eines Downloads kurz stoppen: der Wunsch wartet und läuft danach
      weiter (W-5).
- [ ] Die Originale im Download-Ordner seeden weiter und sind unverändert (O-4).
- [ ] Anmeldung über Keycloak funktioniert; der lokale Admin-Zugang geht weiterhin.
- [ ] „Jetzt sichern“ legt eine Sicherung an; ein Neustart des Containers verliert keine
      Wünsche oder Aufgaben.

## M4 – M4B & Automatik

Ergebnis laut Plan: Neue Bände kommen automatisch und als M4B an.

- [ ] Ein Hörbuch aus mehreren Dateien wird über Audiobookshelf zur M4B: eine Datei, Laufzeit
      stimmt, Kapitel vorhanden, Serie und Band in der Datei.
- [ ] Dateien, die noch per Hardlink geseedet werden, ändern sich dabei nicht.
- [ ] MP3 wird nur umgewandelt, wenn das Profil es erlaubt.
- [ ] Eine Serie überwachen: ein neu erschienener Band wird von selbst gewünscht.
- [ ] Ein schlechteres Release (zum Beispiel MP3 statt M4B) lässt sich durch ein besseres
      ersetzen; die alte Fassung liegt in `.audioarr-recycle`.
- [ ] Benachrichtigung kommt an, wenn ein Wunsch verfügbar ist und wenn eine Entscheidung
      nötig ist.
- [ ] Die Kennzahlen unter `/metrics` lassen sich mit dem API-Key abrufen.

## M5 – KI & Websuche

Ergebnis laut Plan: Vorschläge für Zuordnung, Kapitel und Serien.

- [ ] Verbindungstest für den KI-Anbieter (Ollama Cloud) und SearXNG ist grün.
- [ ] Bei einem unklaren Treffer kommt ein Vorschlag mit Begründung; übernommen wird nur nach
      Bestätigung.
- [ ] Ein Wunsch in eigenen Worten („die nächsten Bände von … auf Deutsch“) ergibt die
      richtigen Bände.
- [ ] Jeder KI-Aufruf steht im Protokoll; die Grenze für Tokens oder Kosten greift.
- [ ] Ohne KI und Websuche funktioniert alles aus M0 bis M4 weiter.

## M6 – Optionales

Nach Bedarf, je nachdem, was davon gebaut ist:

- [ ] Wunsch-Portal: Ein Konto ohne Admin-Rechte sieht nur Suche und eigene Wünsche; seine
      Wünsche warten auf Freigabe; Grenzen pro Nutzer greifen.
- [ ] Anmeldung mit einem Audiobookshelf-Konto (Benutzer-Typ landet im Portal, Gast kommt
      nicht hinein).
- [ ] Anmeldung über den Header des Reverse-Proxys, nur von der eingetragenen Adresse.
- [ ] Vorhandene Mehrdatei-Bücher zu M4B umbauen, erst als Probelauf.
- [ ] Listen (UP-20): Ein Goodreads-Regal (öffentlich und privat mit RSS-Schlüssel) und eine
      Hardcover-Liste verbinden; „Prüfen“ zeigt die Einträge, der Abgleich fragt die Bücher im
      Namen der Person an, unklare Einträge lassen sich zuordnen. Ein Goodreads-Export lässt sich
      hochladen. Ein Audible-Merkzettel lässt sich über die Anmeldung bei Amazon verbinden, das
      Gerät erscheint im Amazon-Konto und verschwindet beim Trennen ([listen.md](listen.md)).
