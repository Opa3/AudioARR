# 0003 – Anmeldung

Datum: 15.11.2026 · Stand: angenommen

## Entscheidung

- **Keycloak per OIDC** ist der Hauptweg, wie bei Audiobookshelf. Authentik wird nicht mehr
  genutzt.
- Ein **lokaler Admin-Zugang** bleibt als Notzugang, falls Keycloak nicht erreichbar ist.
- Ein **API-Key** schützt die API für Skripte und andere Dienste, wie bei den anderen
  \*arr-Anwendungen.
- API und Oberfläche sind ab dem ersten Start geschützt (AP-090). Es gibt keinen Betrieb ohne
  Anmeldung.
- Ein Login mit Audiobookshelf-Konto ist nur eine kleine Zusatzoption. Er hilft ausschließlich
  Konten, die in Audiobookshelf ein eigenes Passwort haben.

## Folgen

Umgesetzt am 18.11.2026, Beschreibung in [anmeldung.md](../anmeldung.md).
Ergänzt bei der Umsetzung: Der erste Admin-Zugang braucht einen Einrichtungscode aus dem Log,
damit niemand anderes ihn zuerst anlegt. Ohne eigene Tabellen: Hashes und Sitzungsschlüssel
liegen verschlüsselt in den Einstellungen, Sitzungen sind signierte Cookies.
