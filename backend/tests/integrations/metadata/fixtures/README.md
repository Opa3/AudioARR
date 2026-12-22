# Testdaten für den Audible/Audnexus-Anbieter

Die Dateien bilden echte Antworten der Audible-Katalog-API und von Audnexus nach, abgerufen am
15.11.2026. Sie sind gekürzt und bereinigt:

- Aufbau, Feldnamen und die fachlich wichtigen Werte (ASIN, Titel, Serien, Bandnummern,
  `format_type`, `content_type`, `content_delivery_type`, Sprache, Laufzeit, Kapitelzeiten)
  stammen aus den echten Antworten.
- Beschreibungstexte und Bild-Adressen sind durch Platzhalter ersetzt. Namen mit „Beispiel“ oder
  „Example“ und die ASIN `B0TESTPOD1` sind erfunden. Bei Einträgen mit solchen Namen sind auch
  Laufzeit und Datum Platzhalter.
- Felder, die der Anbieter nicht liest, fehlen größtenteils. Listen sind gekürzt: die Serie
  „Die drei ???“ hat in Wirklichkeit 252 Bände, das Kapitelverzeichnis 33 Einträge.
- `audible_de_search.json` ist aus mehreren echten Suchen zusammengestellt, damit eine Datei
  alle Fälle enthält (gekürzt, Hörspiel, Podcast, englischer Titel im deutschen Katalog).
- `audnexus_not_found.json` und `audnexus_health.json` folgen der Dokumentation von Audnexus.

`sample_url` (Antwortgruppe `sample`) kam am 22.11.2026 dazu: Die Adresse bei „The Way of
Kings“ ist die echte, die bei „Der Name des Windes“ ein Platzhalter im echten Aufbau.

Die APIs brauchen keine Anmeldung, die Dateien enthalten deshalb keine Zugangsdaten.
