# Anmeldung

AudioARR ist ab dem ersten Start geschützt. Es gibt fünf Wege hinein:

| Weg | Für wen | Wie |
| --- | --- | --- |
| Keycloak (OpenID Connect) | der normale Weg im Browser | Knopf „Mit Keycloak anmelden“ |
| Konto von Audiobookshelf | wer schon ein Konto in Audiobookshelf hat, wenn eingeschaltet | Benutzername und Passwort |
| Header vom Reverse-Proxy | Authelia, Authentik und andere Proxys mit Forward-Auth, wenn eingeschaltet | der Proxy meldet an |
| Lokaler Admin-Zugang | Notzugang, falls Keycloak nicht erreichbar ist | Benutzername und Passwort |
| API-Key | Skripte und andere Dienste | Header `X-Api-Key` |

Alles unter `/api/` braucht eine Anmeldung, auch `/api/docs`. Offen bleiben nur `/healthz`, die
Dateien der Oberfläche (sie enthalten keine Daten) und die Routen, die die Anmeldeseite selbst
braucht (`PUBLIC_API_PATHS` in `backend/src/audioarr/api/security.py`).

## Erster Start

1. Den Einrichtungscode aus dem Log holen:
   `docker logs audioarr 2>&1 | grep "setup code"`
2. AudioARR im Browser öffnen. Die Anmeldeseite fragt nach dem Code, einem Benutzernamen und
   einem Passwort (mindestens 10 Zeichen).

Der Code wird bei jedem Start neu erzeugt, solange kein Admin-Zugang existiert. So kann niemand,
der AudioARR zufällig vor dir im Netz findet, den Zugang anlegen.

Zieht AudioARR von einem anderen Host um, legt man keinen neuen Zugang an, sondern wählt „Von
einem anderen AudioARR übernehmen“: Code, Umzugspaket und dessen Passwort. Danach gelten die
Zugänge des alten Hosts ([betrieb.md](betrieb.md#umzug-auf-einen-anderen-host)).

## Passwort vergessen

- **Mit Keycloak angemeldet:** Einstellungen → Anmeldung → neues Passwort setzen. Das bisherige
  Passwort wird dabei nicht verlangt.
- **Sonst:** `docker exec audioarr touch /config/reset-login` und den Container neu starten.
  AudioARR löscht dann das Admin-Passwort, meldet alle Sitzungen ab, löscht die Datei und
  schreibt einen neuen Einrichtungscode ins Log. API-Key und Keycloak-Einstellungen bleiben.

## Keycloak einrichten

In Keycloak (Realm deiner Wahl):

1. *Clients → Create client*: Typ „OpenID Connect“, Client ID zum Beispiel `audioarr`.
2. *Client authentication* einschalten (vertraulicher Client). Das Secret steht danach unter
   *Credentials*. Ein öffentlicher Client ohne Secret geht auch, PKCE wird immer verwendet.
3. *Authentication flow*: nur „Standard flow“.
4. *Valid redirect URIs*: die Redirect-URI, die AudioARR unter Einstellungen → Anmeldung anzeigt,
   zum Beispiel `https://audioarr.example.com/api/v1/auth/oidc/callback`. Hat die Request-App
   eine eigene Adresse ([portal.md](portal.md#zwei-oberflächen)), auch deren Redirect-URI.
5. Für Rollen nach Gruppen ([portal.md](portal.md#rollen-und-rechte)): *Client scopes →
   audioarr-dedicated → Add mapper → By configuration → Group Membership*, Token Claim Name
   `groups`, „Add to ID token“ an. Für Rollen nach Keycloak-Rollen: beim Mapper „realm roles“
   bzw. „client roles“ (Client scope `roles`) „Add to ID token“ einschalten.
6. Optional für „Beim Abmelden auch bei Keycloak abmelden“: *Valid post logout redirect URIs*
   mit den Anmeldeseiten von AudioARR, zum Beispiel `https://audioarr.example.com/login` und
   `https://audioarr.example.com/app/login` (Einstellungen → Anmeldung zeigt sie).

In AudioARR unter Einstellungen → Anmeldung:

- **Aussteller**: `https://<keycloak>/realms/<realm>`
- **Client-ID** und **Client-Secret** aus Keycloak
- Speichern, „Verbindung testen“, dann „Anmeldung über OpenID Connect einschalten“ und noch einmal
  speichern.
- Wer hereindarf und wer Admin ist, steht unter Einstellungen → **Rollen**
  ([portal.md](portal.md#rollen-und-rechte)). Die früheren Felder „Erlaubte Gruppen“ und
  „Admin-Gruppen“ gelten nur, bis die Rollen einmal gespeichert sind (API `PATCH /auth/oidc`
  nimmt sie weiter an).
- **Claim für den Benutzernamen**: Standard `preferred_username`. Fehlt er, nimmt AudioARR die
  E-Mail-Adresse und zuletzt die Keycloak-ID (`sub`).
- **Anmeldeseite direkt zu Keycloak weiterleiten**: die Anmeldeseite springt sofort zu Keycloak.
  `/login?local` zeigt trotzdem das Formular für den Notzugang.
- **Beim Abmelden auch bei Keycloak abmelden** (`logout_at_provider`, aus): „Abmelden“ führt
  danach über die Abmeldeseite von Keycloak (RP-initiated Logout mit `client_id` und
  `post_logout_redirect_uri`) zurück zur Anmeldeseite. Braucht Schritt 6 oben.
- Aus dem ID-Token merkt sich AudioARR außerdem `name` und `picture` (nur `https://`) für das
  Profil.

Was AudioARR bei jeder Anmeldung prüft: Signatur des ID-Tokens gegen die Schlüssel des Realms
(nur asymmetrische Verfahren wie RS256, nie `none` oder das Client-Secret), Aussteller, Audience
und `azp`, Ablaufzeit (60 Sekunden Toleranz), Nonce, `state` aus einem Cookie, das 10 Minuten
gilt, und PKCE (S256).

„Abmelden“ in AudioARR beendet ohne „Beim Abmelden auch bei Keycloak abmelden“ nur die Sitzung
in AudioARR. Bei Keycloak bleibt man dann angemeldet, der nächste Klick auf „Mit Keycloak
anmelden“ geht also ohne Passwort durch.

## Mit dem Konto von Audiobookshelf

Wer schon ein Konto in Audiobookshelf hat, kann sich mit demselben Benutzernamen und Passwort
bei AudioARR anmelden (AP-092). Eingeschaltet wird das unter Einstellungen → Anmeldung →
„Audiobookshelf-Konten“. Die Adresse ist die aus Einstellungen → Verbindungen → Audiobookshelf.

- **Wer was darf:** je Kontotyp von Audiobookshelf „Admin in AudioARR“ oder „Nicht anmelden“.
  Vorgabe: Root und Admin sind Admins, Benutzer und Gäste dürfen nicht hinein. Nutzer der
  Request-App melden sich nur über Keycloak an ([portal.md](portal.md#zwei-oberflächen)); bis
  AP-183 konnten Konten vom Typ Benutzer das Wunsch-Portal nutzen. Das alte Feld `user_types`
  wird noch angenommen, aber nicht mehr ausgewertet.
- **Ablauf:** Das Formular prüft zuerst den lokalen Admin-Zugang. Passt der nicht, fragt
  AudioARR Audiobookshelf mit `POST /login` und beendet die Sitzung, die Audiobookshelf dafür
  anlegt, gleich wieder (`POST /logout`). AudioARR speichert weder Passwort noch Token von
  Audiobookshelf. In der Sitzung von AudioARR stehen nur Benutzername und Kontotyp.
- **Rolle bei jeder Anfrage neu:** Wie bei Keycloak rechnet AudioARR die Rolle mit den
  aktuellen Einstellungen aus. Wird der Kontotyp auf „Nicht anmelden“ gestellt oder die
  Anmeldung ausgeschaltet, enden diese Sitzungen sofort. Ein Konto, das in Audiobookshelf
  gelöscht oder gesperrt wird, bleibt höchstens bis zum Ende seiner Sitzung angemeldet, also
  sieben Tage nach der Anmeldung; „Überall abmelden“ beendet es sofort.
- **Nur Konten mit eigenem Passwort:** Wer sich in Audiobookshelf über Keycloak anmeldet, hat
  dort kein Passwort und nimmt bei AudioARR den Knopf „Mit Keycloak anmelden“.
- **Gleicher Name:** Ein Konto heißt in AudioARR so wie in Audiobookshelf. Gibt es denselben
  Namen auch in Keycloak, ist es für Wünsche und Grenzen derselbe Nutzer (eine Zeile in
  `users`). Der lokale Admin-Zugang geht immer vor: Wer das Passwort des lokalen Admins
  eingibt, ist dieser, egal welches Konto in Audiobookshelf so heißt.
- **Fehlversuche:** Ein falsches Passwort zählt für die Begrenzung von AudioARR, auch wenn
  Audiobookshelf gerade nicht erreichbar ist. Audiobookshelf begrenzt Anmeldungen zusätzlich
  je Adresse, und alle Anmeldungen kommen von AudioARR. Sperrt Audiobookshelf deshalb (429),
  meldet die Anmeldeseite „zu viele Fehlversuche“; der lokale Admin-Zugang geht weiter.
- **Fehlermeldungen:** `abs_forbidden` (403): Kontotyp darf nicht hinein. `abs_unavailable`
  (503): Audiobookshelf nicht erreichbar oder unerwartete Antwort.

## Über den Header des Reverse-Proxys

Steht ein Proxy mit Forward-Auth vor AudioARR (Authelia, Authentik, oauth2-proxy), meldet der
Proxy an und schickt den Benutzernamen in einem Header mit (AP-095). Einstellungen →
Anmeldung → „Header vom Reverse-Proxy“:

- **Adressen des Proxys** (`proxy_auth.trusted_proxies`): IP-Adressen oder Netze (CIDR). Nur
  Anfragen, deren Verbindung direkt von dort kommt, dürfen den Header schicken. Die Seite zeigt,
  von welcher Adresse sie selbst gerade kam; hinter dem Proxy ist das der Proxy.
  `X-Forwarded-For` ändert daran nichts: AudioARR merkt sich die Adresse der Verbindung, bevor
  es diesen Header auswertet.
- **Header:** Vorgabe wie bei Authelia `Remote-User`, `Remote-Groups`, `Remote-Email`. Für
  Authentik `X-authentik-username`, `X-authentik-groups`, `X-authentik-email`. Gruppen durch
  Komma oder `|` getrennt. Groß- und Kleinschreibung der Header-Namen spielt keine Rolle.
- **Rollen:** Über den Header kommen nur Admins herein
  ([portal.md](portal.md#rollen-und-rechte)). Mit Admin-Gruppen nur deren Mitglieder; ohne
  Admin-Gruppen jeder, den die erlaubten Gruppen zulassen (leer: jeder). Nutzer der
  Request-App melden sich über Keycloak an.

Wie es abläuft: Die erste Anfrage eines Browsers mit dem Header öffnet eine Sitzung wie eine
Anmeldung und legt den Nutzer in `users` an. Diese erste Anfrage darf nur lesen, damit eine
fremde Seite über den Proxy nichts auslösen kann; die Oberfläche fragt ohnehin zuerst den
Anmeldestatus ab. Danach gilt die CSRF-Regel wie bei jeder Sitzung. Nennt der Proxy einen
anderen Namen oder andere Gruppen, wechselt die Sitzung. Eine Anmeldung mit dem Formular oder
über Keycloak bleibt bestehen, auch wenn der Proxy jemand anderen nennt. Ausschalten beendet
die Sitzungen aus dem Header sofort.

Wichtig:

- **Nur den Proxy selbst eintragen.** Wer von einer eingetragenen Adresse kommt, kann sich als
  jeder anmelden. Ein ganzes Docker-Netz, in dem auch andere Dienste laufen, ist deshalb zu
  viel; besser die feste Adresse des Proxy-Containers.
- **Der Proxy muss den Header selbst setzen**, auch wenn der Browser schon einen mitschickt
  (Traefik `authResponseHeaders` und Nginx `auth_request_set` überschreiben ihn).
- „Abmelden“ in AudioARR hilft hier wenig: Die nächste Anfrage bringt den Header wieder mit.
  Abmelden geht beim Proxy.
- Ein API-Key geht vor; mit `X-Api-Key` wertet AudioARR den Header nicht aus.

## Hinter einem Reverse-Proxy

Die Redirect-URI wird aus der Anfrage gebildet. Damit AudioARR hinter einem Proxy mit HTTPS die
richtige Adresse und die echte Adresse des Browsers sieht, die Umgebungsvariable
`FORWARDED_ALLOW_IPS` auf die Adresse des Proxys setzen (zum Beispiel `172.18.0.5`, Vorgabe
`127.0.0.1`). Ein ganzes Docker-Netz (`172.18.0.0/16`) geht auch, wenn der Proxy keine feste
Adresse hat; dann kann sich aber jeder Container darin als eine beliebige Adresse ausgeben. `*`
erlaubt das jedem, der AudioARR erreicht, und gehört nicht hinein: AudioARR warnt davor beim
Start. Mit der Variable wertet AudioARR `X-Forwarded-Proto` und
`X-Forwarded-For` aus. Das macht AudioARR selbst, nicht der Server davor (uvicorn läuft mit
`proxy_headers=False`), damit die Anmeldung über den Header die Adresse der Verbindung kennt. Der
Proxy muss den `Host`-Header weitergeben (Traefik und Nginx Proxy Manager tun das).

Ohne diese Variable:

- zeigt die Seite eine Redirect-URI mit `http://`. Abhilfe: „Adresse von AudioARR“ in den
  Einstellungen eintragen.
- bekommen die Cookies kein `Secure`.
- zählt die Login-Begrenzung alle Fehlversuche unter der Adresse des Proxys.

## Sitzungen

- Cookie `audioarr_session`: verschlüsselt und signiert (Fernet), `HttpOnly`, `SameSite=Lax`,
  `Secure` bei HTTPS. Gilt 30 Tage ab der letzten Nutzung und wird einmal am Tag erneuert.
- **Keycloak und Audiobookshelf:** Eine solche Anmeldung endet spätestens sieben Tage nach der
  Anmeldung, auch wenn die App täglich benutzt wird. AudioARR fragt nur bei der Anmeldung nach
  dem Konto: Wer in Keycloak gesperrt, gelöscht oder aus einer Gruppe genommen wird, verliert
  Zugang oder Rolle also erst dann. Sofort geht es mit „Überall abmelden“.
- Der Schlüssel dafür steht verschlüsselt im Einstellungsabschnitt `auth`. Ein neues Passwort
  oder „Überall abmelden“ erzeugt einen neuen Schlüssel. Alle anderen Sitzungen enden damit
  sofort, die eigene bekommt ein neues Cookie.
- **CSRF:** Ändernde Anfragen (POST, PUT, PATCH, DELETE) mit Sitzungs-Cookie brauchen den Header
  `X-CSRF-Token` mit dem Wert des lesbaren Cookies `audioarr_csrf`. Eine fremde Seite kann dieses
  Cookie nicht lesen. Anfragen mit `Sec-Fetch-Site: cross-site` werden immer abgelehnt.

## API-Key

- Einstellungen → Anmeldung → „API-Key erzeugen“. Der Key wird genau einmal angezeigt, AudioARR
  speichert nur seinen SHA-256-Hash. Ein neuer Key ersetzt den alten sofort.
- Verwendung: Header `X-Api-Key: <key>`. Als Query-Parameter wird er bewusst nicht angenommen,
  weil URLs in Logs landen. CSRF-Token sind mit API-Key nicht nötig.
- In `/api/docs` über „Authorize“ eintragen.
- Ein falscher Key wird abgelehnt (401), auch wenn der Browser zusätzlich ein gültiges
  Sitzungs-Cookie hat.
- Der Key ist für andere Programme gedacht und darf nicht alles, was ein angemeldeter Admin darf.
  Diese Wege antworten ihm mit 403, sie gehen nur mit einer Anmeldung:
  - die Anmeldung selbst: Passwort, Keycloak, Audiobookshelf, Header des Proxys, „Überall
    abmelden“ und der Key
  - Sicherungen und Wiederherstellen (eine vollständige Sicherung enthält alle Tokens)
  - Rollen ändern, eine neue Version installieren, der Chat-Agent samt seinem Token
  - den Schalter für das [Teilen der Einstellungen](einstellungen-teilen.md) einschalten
- Verbindungen einrichten und ändern darf er. Eine neue Adresse nimmt AudioARR aber nur zusammen
  mit dem Geheimnis an ([einstellungen.md](einstellungen.md#ein-geheimnis-bleibt-bei-seinem-server)).

## Was der Browser darf

AudioARR schickt mit jeder Antwort Regeln für den Browser (`api/headers.py`): Skripte laufen nur
von AudioARR selbst, fremde Seiten zeigen es nicht in einem Rahmen, Antworten der API bleiben in
keinem Zwischenspeicher. Wer AudioARR in einem Dashboard einbetten will, braucht dafür dieselbe
Adresse (Schema, Name und Port); ein Link geht immer.

## Schutz vor Raten

- Login, Einrichtung und Passwortänderung: höchstens 5 Fehlversuche je Adresse und 50 insgesamt
  in 15 Minuten. Danach antwortet AudioARR mit 429 und `Retry-After`, auch bei richtigem
  Passwort. Die Zählung liegt im Speicher, ein Neustart setzt sie zurück.
- Das Heimnetz (private Adressen) hat eine eigene Grenze für alle zusammen, 200 Fehlversuche in
  15 Minuten: Wer aus dem Internet rät, sperrt den Zugang von zu Hause nicht. Hinter einem
  Reverse-Proxy braucht es dafür `FORWARDED_ALLOW_IPS`, sonst zählt alles unter der Adresse des
  Proxys.
- Passwörter werden mit scrypt gehasht (N = 2¹⁵, r = 8, p = 1, etwa 32 MiB und 100 ms je
  Prüfung). Prüfungen laufen nacheinander, damit viele gleichzeitige Versuche weder den Speicher
  füllen noch die Zählung umgehen.
- Ein falscher Benutzername dauert so lange wie ein falsches Passwort.

## Für Entwickler

- **Wer fragt:** `CurrentUserDep` aus `api/deps.py` liefert `Principal(name, method, role)`.
  `method` ist `local`, `oidc`, `audiobookshelf`, `proxy` oder `api_key`, bei API-Key-Zugriffen
  ist `name` immer `api`.
  `role` ist `admin` oder `user` (Wunsch-Portal, [portal.md](portal.md)).
- **Rollen:** Jede Route unter `/api/v1` ist nur für Admins, außer sie ist mit `@for_users` aus
  `api/roles.py` markiert. Eine solche Route muss selbst darauf achten, Nutzern nur Eigenes zu
  zeigen.
- **Neue Router** sind ohne weiteres Zutun geschützt (`AuthMiddleware` in `api/security.py`).
  `PUBLIC_API_PATHS` nur erweitern, wenn die Anmeldeseite selbst eine Route braucht.
- **Nur mit Anmeldung:** Was der API-Key nicht öffnen darf, steht in `SIGN_IN_ONLY`
  (`api/security.py`). Eine neue Route, die Zugänge herausgibt oder ändert, gehört dazu.
- **Tests:** Die Fixture `client` ist mit einem API-Key angemeldet, `signed_in` als Admin im
  Browser, `anonymous_client` ist ohne Anmeldung. Ein simuliertes Keycloak liegt in
  `backend/tests/auth/keycloak.py`. Wer `CurrentUserDep` ohne App testen will:
  `app.dependency_overrides[current_user] = lambda: Principal("test", AuthMethod.LOCAL)`.
- **Oberfläche:** `apiRequest` in `frontend/src/lib/api/client.ts` setzt den CSRF-Header selbst.
  Eine 401 lädt das Layout neu, das zur Anmeldeseite weiterleitet. Wo eine 401 „falsches
  Passwort“ heißt, `handleUnauthorized: false` mitgeben.
- **Aufbau:** Fachlogik in `core/auth/` (ohne FastAPI), OpenID Connect als Adapter in
  `integrations/identity/`, gebaut über `build_identity_provider` in `connections.py`. Die
  Prüfung bei Audiobookshelf ist `check_abs_account` in `integrations/identity/audiobookshelf.py`;
  in Tests `AuthService.abs_authenticator` ersetzen (Beispiel in
  `backend/tests/auth/test_api_abs_login.py`). Einstellungen im Abschnitt `abs_login`, nur über
  `PATCH /api/v1/auth/audiobookshelf`. Die Anmeldung über den Header steckt in
  `AuthMiddleware` (`api/security.py`) und `AuthService.proxy_login`, Einstellungen im Abschnitt
  `proxy_auth` über `PATCH /api/v1/auth/proxy`. Tests geben dem Browser eine eigene Adresse mit
  `httpx.ASGITransport(app=app, client=("10.0.0.2", 51000))`
  (`backend/tests/auth/test_api_proxy_login.py`).
