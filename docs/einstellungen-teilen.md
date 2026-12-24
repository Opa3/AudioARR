# Einstellungen von Filmarr übernehmen

AudioARR und Filmarr brauchen vieles doppelt: dasselbe Sprachmodell mit demselben Schlüssel,
dieselben Benachrichtigungswege, dasselbe Prowlarr, SABnzbd und qBittorrent. Damit du das nur
einmal eintippst, kann jede App die Zugangsdaten der anderen abholen. Es geht in beide
Richtungen und ist **aus**, bis du es einschaltest.

## Was übernommen wird

| Gruppe                 | Was                                                                                                                                                                | Was **nicht**                                                                                    |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| **KI**                 | Anbieter, Schlüssel, Modelle, Adressen (Ollama, eigener OpenAI-kompatibler Server), Ersatz-Anbieter                                                                | die Limits (Tokens pro Tag, Kosten im Monat, Länge der Antwort): jede App hat ihr eigenes Budget |
| **Benachrichtigungen** | E-Mail (Server, Port, Verschlüsselung, Login, Absender, Admin-Adressen), ntfy (Adresse, Thema, Token), Matrix (Homeserver, Raum, Token), Webhook (Adresse, Format) | ob ein Weg an ist und was er meldet (je App eigen), Push und seine angemeldeten Geräte           |
| **Download-Dienste**   | Adresse und Zugang von Prowlarr, SABnzbd, qBittorrent                                                                                                              | Kategorie, Ordner, Pfad-Zuordnungen, die Auswahl des Indexers: das gehört zur App                |

Nicht geteilt wird, was in beiden Apps nicht dasselbe bedeutet: der Hermes-Webhook (jede App hat
eine eigene Route und ein eigenes Geheimnis), der Keycloak-Client, Rollen, Sprache und Design.

## Einrichten

1. In **beiden** Apps die Verbindung zur anderen eintragen (Einstellungen → Verbindungen,
   Kasten „Filmarr“ hier, „AudioARR“ dort, mit dem API-Key der anderen App).
2. In der App, **aus der** abgeholt wird, die Erlaubnis geben: im Kasten der anderen App
   (in AudioARR „Filmarr“) **„Einstellungen an Filmarr weitergeben“** einschalten und speichern.
   Ohne sie gibt die App nichts heraus.
3. In der App, die abholt, darunter bei **„Einstellungen von Filmarr übernehmen“** pro Gruppe
   sehen, was die andere App hat und wie es mit dem Eigenen zusammenpasst: **neu** (hier noch
   leer), **gleich** oder **anders**. Schlüssel und Passwörter erscheinen nie, nur ihr Zustand.
4. **Übernehmen** schreibt, was hier noch leer ist. Was hier schon anders eingetragen ist, bleibt,
   es sei denn, du setzt das Häkchen „Auch die anderen Werte überschreiben“.

Übernommen wird nur das Eingetragene: ein Feld, das drüben leer ist oder noch den Standardwert
hat, wird nicht angeboten und leert hier nichts. Schalter wie „Verwenden“ bleiben, wie sie sind;
ein übernommener Weg ist also erst an, wenn du ihn einschaltest.

Eine Kopie ist es, keine Verknüpfung: ändert sich der Schlüssel später, trägst du ihn in beiden
Apps ein oder holst ihn noch einmal ab.

## Sicherheit

- Die Werte verlassen die App **im Klartext**, aber nur über eine Route, die nur der **API-Key**
  der anderen App aufruft (`GET /api/v1/companion/settings/{group}`), nie ein Browser, auch kein
  angemeldeter Admin. Nutze für die Adresse zwischen den Apps das Docker-Netz (`http://filmarr:8586`)
  oder HTTPS.
- Solange der Schalter aus ist, antwortet die Route mit 409 und gibt nichts heraus. Jedes
  Herausgeben steht im Log (die Gruppe, nie die Werte).
- Wer den API-Key von AudioARR hat, kann bei eingeschaltetem Schalter diese drei Gruppen lesen,
  mehr nicht. Einschalten kann er ihn nicht: Das geht nur mit einer Anmeldung als Admin.
- Kommt eine Adresse von der anderen App, gilt das alte Geheimnis hier nicht weiter. Es wird
  mitgenommen, wenn die andere App eines hat, sonst entfernt
  ([einstellungen.md](einstellungen.md#ein-geheimnis-bleibt-bei-seinem-server)).

## Für andere Bereiche

Der Vertrag ist in beiden Apps derselbe:

- `GET /api/v1/companion/settings/{group}` mit `group` = `ai`, `channels` oder `downloads`.
  Nur mit dem API-Key (sonst 403), 409 solange der Schalter aus ist. Antwort
  `{"app", "version", "group", "sections": {"<abschnitt>": {"<feld>": wert}}}`, Geheimnisse im
  Klartext, Listen als Listen, Aufzählungen als ihr Wert. Felder ohne eigenen Wert fehlen.
- `GET /api/v1/companion/transfer/{group}` (Admin): fragt die andere App und antwortet mit
  `state` (`ok`, `off`, `not_set_up`, `unreachable`, `refused`, `outdated`, `invalid`),
  `version` und `rows` (`section`, `field`, `secret`, `status`, `own`, `other`; bei Geheimnissen
  sind `own` und `other` leer). Wirft nie: Fehler sind ein `state`.
- `POST /api/v1/companion/transfer/{group}` (Admin) mit `{"overwrite": false}`: schreibt die
  Felder mit Status `new`, mit `overwrite` auch `different`, und antwortet mit `result`
  (`applied`, `errors` je Abschnitt, ohne Werte) und der neuen Vorschau. 409, solange die andere
  App nichts herausgibt.

Die Gruppen und ihre Felder stehen in `core/companion/transfer.py` (`layout`). Ein Feld, das die
andere App in einer neueren Version zusätzlich hat, wird ignoriert; ein Wert, den diese Version
nicht annimmt (ein Anbieter, den sie nicht kennt), lässt nur seinen Abschnitt aus und steht dann
unter `errors`.
