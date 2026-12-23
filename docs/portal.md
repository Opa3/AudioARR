# Request-App und Wunsch-Portal für weitere Nutzer

Familie und Freunde melden sich an, entdecken, suchen und wünschen Bücher und Serien. Ihre
Wünsche warten, bis ein Admin sie freigibt. Erst dann sucht AudioARR danach. Einstellungen,
Aktivität, Importe und die Verwaltung der Bibliothek bleiben ihnen verborgen, auch über die API.

Arbeitspakete: AP-093 (Rollen), AP-145 (Wünsche mehrerer Nutzer), AP-150 (Portal),
AP-151 (Anmeldung für Portal-Nutzer), AP-153 (Grenzen pro Nutzer), AP-180 (Rollen und Rechte),
AP-183 (zwei Oberflächen).

## Zwei Oberflächen

Ein Container, zwei Oberflächen (AP-183):

- **Admin-Bereich** unter `/`: Bibliothek, Wünsche mit dem Reiter „Wartet auf Freigabe“, Kalender,
  Aktivität, Einstellungen, System. Anmeldung mit allen Wegen aus [anmeldung.md](anmeldung.md).
- **Request-App** unter `/app`: drei Tabs, Entdecken (mit der Suche), Meine Hörbücher und Profil.
  Nutzer sehen nur sie und melden sich **nur über Keycloak** an (`/app/login`). Admins erreichen
  sie über „Request-App“ in der Navigation und sehen dort, was Nutzer sehen.

**Eigene Adresse** (optional): Einstellungen → Wunsch-Portal → „Adresse der Request-App“
(`portal.app_url`), zum Beispiel `https://hoerbuecher.example.org`. Der Reverse-Proxy leitet
sie auf denselben Container wie die Adresse von AudioARR. Dann gilt:

- Jede Seite außerhalb von `/app` auf dieser Adresse leitet auf `/app` um, auch `/` und
  `/login`. Dateien der Oberfläche und die API gehen wie gewohnt.
- Eine Anmeldung über Keycloak, die dort beginnt, kommt dorthin zurück. In Keycloak deshalb
  beide Redirect-URIs eintragen; Einstellungen → Anmeldung zeigt die zweite unter der ersten.
- Sitzungen gelten je Adresse: Wer zwischen beiden wechselt, meldet sich einmal je Adresse an.
- Der Link „Admin-Bereich“ in der Request-App braucht dafür die „Adresse von AudioARR“ in den
  Keycloak-Einstellungen.

## Rollen und Rechte

Rechte wie bei Seerr (AP-180, `core/permissions.py`). Eine Rolle ist ein Name für eine Menge
von Rechten:

| Recht | Darf |
| --- | --- |
| `request` | einzelne Bücher wünschen |
| `request_series` | ganze Serien wünschen (alle fehlenden Bände) und Serien folgen (neue Bände werden am Erscheinungstag angefragt) |
| `auto_approve` | eigene Wünsche starten ohne Freigabe |
| `request_advanced` | Qualitätsprofil wählen, Serien überwachen |
| `view_requests` | die Wünsche aller sehen |
| `manage_requests` | Wünsche aller freigeben, ablehnen, abbrechen, erneut versuchen (im Admin-Bereich) |
| `report_issues` | Probleme mit einem Buch melden (UP-19) |
| `manage_issues` | gemeldete Probleme bearbeiten (UP-19) |
| `manage_users` | Nutzer sehen, ihre Grenzen und Rechte setzen |
| `admin` | alles, auch Einstellungen, Bibliothek, Aktivität und System |

Eingebaute Rollen (lassen sich anpassen, aber nicht löschen; `admin` hat immer alles):

| Rolle | Rechte | Oberfläche |
| --- | --- | --- |
| Admin (`admin`) | alles | Admin-Bereich |
| Freigeber (`approver`) | wünschen, Serien, ohne Freigabe, erweitert, alle sehen, Wünsche und Probleme verwalten, Probleme melden | Admin-Bereich, nur „Wünsche“ |
| Vertrauter Nutzer (`trusted`) | wünschen, Serien, ohne Freigabe, Probleme melden | Request-App |
| Nutzer (`user`) | wünschen, Serien, Probleme melden | Request-App |
| Gast (`guest`) | nur stöbern | Request-App |

Wer `manage_requests`, `manage_issues` oder `manage_users` hat, arbeitet im Admin-Bereich
(`area: admin`), sieht dort aber nur die Seiten dazu. Die Ausgabe (zum Beispiel das Hörspiel)
darf über die API jeder festlegen, der wünschen darf (`pin_edition`); die Request-App bietet das
nicht mehr an, nur der Admin-Bereich. Erweitert heißt Qualitätsprofil und Überwachung.

**Woher die Rolle kommt.** Nur Keycloak-Konten bekommen eine Rolle aus diesen Einstellungen.
Lokaler Admin-Zugang, API-Key, Audiobookshelf-Konten der Admin-Typen und Proxy-Konten in einer
Admin-Gruppe sind Admin; ein Proxy-Konto außerhalb der Admin-Gruppen und ein
Audiobookshelf-Konto, dessen Typ nicht Admin ist, werden abgewiesen (seit AP-183; vorher wurden
sie Portal-Nutzer, siehe [anmeldung.md](anmeldung.md#mit-dem-konto-von-audiobookshelf) und
[anmeldung.md](anmeldung.md#über-den-header-des-reverse-proxys)). Unter Einstellungen →
**Rollen** (`/settings/roles`, API `/api/v1/roles`, Einstellungsabschnitt `roles`):

- **Zuordnung aus Keycloak**: Zeilen „Gruppe oder Keycloak-Rolle → Rolle“. Die erste passende
  Zeile gilt. Gruppen kommen aus dem Claim `groups` (ohne führenden `/`), Keycloak-Rollen aus
  `realm_access.roles` und `resource_access.<client>.roles`.
- **Standardrolle**: für Konten, auf die keine Zeile passt. „Kein Zugang“ weist sie ab.
- Eigene Rollen mit eigenem Namen und eigenen Rechten.

Keycloak muss Gruppen bzw. Rollen im ID-Token mitschicken (Mapper mit „Add to ID token“, siehe
[anmeldung.md](anmeldung.md#keycloak-einrichten)).

**Übergang.** Bis die Rollen einmal gespeichert sind, ergibt sich die Zuordnung aus den älteren
Feldern der Keycloak-Einstellungen, so dass sich mit dem Update für niemanden etwas ändert:
Admin-Gruppen (`oidc.admin_groups`) → Admin, erlaubte Gruppen (`oidc.allowed_groups`) → Nutzer
(ohne Admin-Gruppen → Admin), Standardrolle Nutzer (ohne Admin-Gruppen Admin), mit erlaubten
Gruppen „Kein Zugang“. Die Seite „Rollen“ zeigt das so an; erst das Speichern stellt um, danach
zählen die alten Felder nicht mehr.

**Rechte pro Nutzer.** In der Liste „Nutzer“ (`/users`) lassen sich einzelne Rechte für ein
Konto abweichend von der Rolle erlauben oder verbieten (`users.permission_overrides`), außer
`admin`. Das frühere „Ohne Freigabe“ (`users.skip_approval`) ist dasselbe wie `auto_approve`
erlaubt und wird mitgeführt.

**Bei jeder Anfrage neu.** Gruppen und Keycloak-Rollen stehen in der Sitzung. AudioARR rechnet
Rolle und Rechte bei jeder Anfrage mit den aktuellen Einstellungen neu aus, die Rechte pro
Nutzer liest es aus der Datenbank: Wer seine Zeile verliert, verliert die Rechte sofort; passt
gar nichts mehr und gibt es keine Standardrolle, ist die Sitzung zu Ende. Neue Gruppen in
Keycloak zählen erst nach der nächsten Anmeldung. Sitzungen von AudioARR 0.2 und älter kennen
ihre Gruppen nicht: Sie bleiben Admin, solange keine Admin-Gruppe eingetragen ist, sonst gelten
sie als Nutzer, bis die Rollen gespeichert sind; danach melden sie sich neu an.

Für Code ohne Sitzung (zum Beispiel Nachrichten an alle Freigeber) gibt es
`core.users.user_can(user, Permission.X, settings)`: Rolle der letzten Anmeldung unter den
aktuellen Rollen, mit den Rechten pro Nutzer.

## Ablauf eines Wunschs

1. Ein Nutzer wünscht ein Buch oder eine Serie. Der Wunsch steht auf `awaiting_approval`
   („Wartet auf Freigabe“), es wird nichts gesucht (außer mit
   [sicheren Treffern ohne Freigabe](#sichere-treffer-ohne-freigabe)). Bei einer Serie warten
   alle fehlenden Bände.
2. Ein Admin sieht ihn in der Liste der Wünsche (Filter `awaiting_approval`) und
   - **gibt ihn frei**: Status `pending`, die Suche startet, bei einer Serie für jeden Band.
   - **lehnt ab**, auf Wunsch mit Grund: Status `rejected`, der Grund steht in der Meldung des
     Wunschs. Die Person sieht dazu die Frage „Geht gerade nicht“ mit dem Grund
     ([Rückfragen statt Ablehnen](#rückfragen-statt-ablehnen)). Ein abgelehnter Wunsch ist
     abgeschlossen, das Buch kann neu gewünscht werden.
3. Der Nutzer sieht den Stand seiner Anfragen in Worten, von „Wartet auf Freigabe“ bis „Bereit
   zum Hören“, mit Prozent und Restzeit beim Laden und „Jetzt hören“, das Audiobookshelf öffnet
   ([oberflaeche.md](oberflaeche.md#stand-in-worten)). Eine abgelehnte Anfrage heißt dort „Geht
   gerade nicht“, mit dem Grund des Admins (nie seinem Namen); das Hörbuch bietet danach wieder
   „Anfragen“ und „Für später merken“ an.

- Freigabe und Ablehnung gelten immer für den ganzen Wunsch. Bände eines Serienwunschs lassen
  sich nicht einzeln freigeben.
- Zurückziehen kann der Nutzer seine Anfrage, solange noch nichts geladen wird; gleich nach dem
  Anfragen lässt sie sich ganz zurücknehmen
  ([Rückgängig, Zurückziehen, Wiederherstellen](#rückgängig-zurückziehen-wiederherstellen)).
  Danach bricht sie nur ein Admin ab.
- Ohne `request_advanced` wählt ein Nutzer kein Qualitätsprofil, es gilt das Standardprofil.
  Die Ausgabe (zum Beispiel das Hörspiel) darf er über die API festlegen; die Request-App fragt
  nur nach Sprache, Fassung und einer Nachricht an den Admin
  ([In der Request-App](#in-der-request-app)).
- Ist ein Buch schon gewünscht, auch von jemand anderem, antwortet AudioARR mit 409, ohne zu
  verraten, von wem. Suchtreffer und Buchseite sagen mit `wish.mine` nur, ob es die eigene
  Anfrage ist.
- Fehlermeldungen an Nutzer ohne `manage_requests` sprechen von Anfragen, nicht von Wünschen,
  zum Beispiel „Du darfst keine Hörbücher anfragen“ oder „‚Die Jagd beginnt‘ ist schon
  angefragt“. Der Admin-Bereich bleibt bei „Wunsch“.
- Wünsche von Admins, über den API-Key und von Konten mit `auto_approve` starten sofort.
- **Ohne Freigabe:** Einstellungen → Wunsch-Portal, „Freigabe nötig“
  (`portal.require_approval`) ausschalten. Dann starten auch Wünsche von Nutzern sofort.
- Im Verlauf stehen `wish.approved` und `wish.rejected` mit dem Admin als Urheber.

## Rückfragen statt Ablehnen

Statt einen Wunsch abzulehnen, fragt ein Admin die Person, die ihn angefragt hat, und AudioARR
fragt selbst, wenn es beim Suchen auf etwas stößt. Die Person antwortet in der Request-App mit
einem von zwei Knöpfen. Code: `core/questions.py`, Wörter für Push und Mail in
`core/question_words.py`, für die App in `lib/i18n/messages/questions.*.ts`.

Eine Frage liegt über dem Stand des Wunschs, sie ist kein eigener Stand: Eine Frage eines
Admins lässt den Wunsch auf Freigabe warten, eine von AudioARR lässt ihn weiter gesucht.
Nur „Geht gerade nicht“ lehnt den Wunsch darunter ab. Zu einem Wunsch ist höchstens eine Frage
offen: Fragt ein Admin neu oder lehnt mit „Geht gerade nicht“ ab, wird die offene Frage
gegenstandslos (`obsolete`); AudioARR selbst fragt nicht über eine Frage, die noch ihren Grund
hat. Gefragt wird nur, wer angefragt hat (`requested_by`), Admins eingeschlossen.

| Grund | Wer fragt | Erster Knopf („Ja“) | Zweiter Knopf |
| --- | --- | --- | --- |
| `abridged_only` Nur gekürzt | AudioARR | Fassung `any`: gekürzt geht auch, ungekürzt gewinnt weiter; neue Suche | Fassung `unabridged`, weiter warten |
| `other_language` Nur in der anderen Sprache | AudioARR, nur bei einem vorgeschlagenen Gegenstück (`fallback_state` `suggested`) | Ausweichen angenommen, neue Suche | abgelehnt, weiter warten |
| `not_released` Erscheint später | AudioARR | nichts, am Erscheinungstag wird gesucht | Anfrage beendet |
| `in_library` Schon in Audiobookshelf (`params.same_language`) | AudioARR; die Suche ruht, solange die Frage offen ist | der Wunsch zeigt auf das Buch in der Bibliothek und ist erfüllt | weiter suchen |
| `long_not_found` Lange nicht gefunden | AudioARR, nach 30 Tagen | weitersuchen, frühestens nach 90 Tagen wieder fragen | Anfrage beendet |
| `audio_drama_only` Nur als Hörspiel | Admin, mit der Hörspiel-Ausgabe | Ausgabe festgelegt und freigegeben | Anfrage beendet |
| `other_narrator` Andere Lesung | Admin, optional mit einer Ausgabe | ohne Sprecher-Vorgabe (mit der Ausgabe) freigegeben | mit der Vorgabe freigegeben |
| `collection_only` Nur als Sammlung | Admin, mit dem Buch der Sammlung | Wunsch auf die Sammlung geändert und freigegeben | so freigegeben |
| `own_question` Rückfrage in eigenen Worten | Admin | „Antworten“ mit Text | „Ist mir egal“; beides bleibt zur Freigabe beim Admin |
| `not_possible` Geht gerade nicht, mit Grund | Admin; lehnt ab | „Für später merken“: Buch auf die Merkliste, nur gemerkt (der Erscheinungstag fragt es nicht wieder an), bei einer Serie folgen | „Okay“ |

- Admins fragen nur, solange der Wunsch auf Freigabe wartet (zuerst so gebaut). Eine Antwort,
  mit der es weitergeht, gibt den Wunsch im Namen des fragenden Admins frei (`wish.approved`
  mit `data.by_answer`). Gibt ein Admin trotzdem frei oder ab, wird die Frage gegenstandslos.
- Eine Frage, deren Grund wegfällt, zeigt die App sofort als `obsolete` („Hat sich erledigt“),
  der Job `questions.check` (beim Start und jede Stunde) schreibt es fest. Er erledigt auch
  Fragen, deren angebotene Sammlung oder Hörspiel-Ausgabe inzwischen jemand anders gewünscht
  hat oder die in der Bibliothek ist. Und er erinnert einmal, wenn sieben Tage niemand
  geantwortet hat (`wish.question_reminded`, nicht für „Geht gerade nicht“).
- Von selbst fragt AudioARR, solange `portal.ask_automatically` an ist (Vorgabe an,
  „Von selbst nachfragen“ unter Einstellungen > Portal), ebenfalls im Job `questions.check`:
  - `other_language`, sobald die Suche nur ein vom Sprachmodell vorgeschlagenes Gegenstück hat,
    zu demselben Gegenstück einmal (wieder nur, wenn sich die Frage unbeantwortet erledigt hat,
    siehe unten). Nicht, wenn die Suche es nach einem „Ja“ gar nicht
    nehmen würde: Das gewünschte Buch hat Treffer, die ein Admin zuerst beurteilt, oder kommt
    mit einem Sammel-Release eines anderen Wunschs, die Ausweichsprache ist inzwischen aus oder
    eine andere, oder das Gegenstück ist in der Bibliothek oder von jemand anders gewünscht.
  - `long_not_found`, wenn ein Wunsch 30 Tage lang nichts gefunden hat. Die 30 Tage zählen ab
    dem spätesten von: angefragt, zuletzt freigegeben, neu versucht oder ein Release
    heruntergeladen (`wish.approved`, `wish.retried`, `release.grabbed`), und Erscheinungstag;
    so viele Tage nennt die Frage. Gefragt wird frühestens 30 Tage nach dem 25.11.2026
    (`ASKING_SINCE`), damit das Update nicht zu jedem alten Wunsch auf einmal fragt, und
    frühestens 30 Tage nach der letzten Antwort auf eine Frage zum Wunsch; ein Ausweichen, das
    ein Admin oder der Chat-Agent angenommen oder abgelehnt hat, zählt wie eine Antwort. Nicht
    gefragt wird, solange die Suche ein nicht abgelehntes Release des Buchs oder des
    angenommenen Gegenstücks kennt, das sie nehmen würde (mögliche Treffer zum Auswählen,
    automatisches Laden aus, Download-Client nicht erreichbar), das Buch mit einem
    Sammel-Release eines anderen Wunschs kommt oder die Suche selbst fehlschlägt.
  - Findet die Suche nach der Frage etwas zum Beurteilen oder Laden, kommt das Buch mit einem
    Sammel-Release oder würde sie (`other_language`) das Gegenstück nicht mehr nehmen, erledigt
    sich die Frage; ein Fehlschlag der Suche erledigt sie nicht. Eine unbeantwortet erledigte
    Frage kommt frühestens 30 Tage nach dem Erledigen wieder; hat jemand das Ausweichen
    entschieden, ist es kein Vorschlag mehr und wird nicht gefragt. Nach „Ja“ auf „weitersuchen?“ kommt die Frage
    erst nach 90 Tagen wieder.
  - Gefragt wird nur zu Wünschen einzelner Bücher mit einer Person dahinter, nicht zu Bänden
    eines Serienwunschs und nicht zu Upgrades; höchstens drei neue Fragen pro Person und Lauf,
    der Rest eine Stunde später. Der Job schreibt Erledigtes und Erinnerungen fest, bevor er
    nach neuen Fragen sucht, damit das Lesen vieler alter Wünsche die Datenbank nicht für andere
    sperrt. Antwortet der Chat-Agent über Hermes zum Ausweichen einer eigenen Anfrage, beantwortet
    er damit die Frage; bei der Anfrage einer anderen Person, der er folgt, gilt die erste
    Antwort, die andere Frage erledigt sich.
  - `abridged_only`, wenn die Suche das Buch nur gekürzt gefunden hat: ein Treffer, der
    sicher das Buch ist und nur wegen der Kürzung abgelehnt wurde, während weder die Anfrage
    (keine Fassung gewählt) noch das Qualitätsprofil eine gekürzte Fassung erlaubt. Die Suche
    merkt sich das am Treffer (`abridged_would_do`). Einmal je Anfrage, nur bei „nichts
    gefunden“, nicht bei einer auf eine Ausgabe festgelegten Anfrage und nicht, solange es
    Treffer zum Beurteilen gibt oder das Buch mit einem Sammel-Release kommt. Kennt der Katalog
    eine gekürzte Ausgabe, nennt die Frage ihre Länge (`params.runtime_minutes`). Findet die
    Suche danach eine ungekürzte Fassung, erledigt sich die Frage.
  - `not_released`, wenn Audible den Erscheinungstag eines angefragten Buchs nach hinten
    verschiebt (`book.release_moved`) und der neue Tag mehr als 14 Tage voraus liegt, für
    Anfragen, die auf den Tag warten (`pending`). Später heißt: später als der Tag, den die
    Anfrage kannte (der Tag vor der ersten Verschiebung, seit sie ihr Buch hat: seit dem
    Anfragen oder seit ein Admin oder eine Antwort sie auf ein anderes Buch umgestellt hat, das
    dann mit seinem Tag gewählt wurde; kehrt sie zu einem Buch zurück, das sie schon hatte,
    etwa weil eine Antwort zurückgenommen oder geändert wurde, zählt das erste Mal), und später
    als jeder Tag, nach dem schon gefragt wurde. Verschiebungen vor dem 25.11.2026 gelten als
    bekannt. AudioARR entscheidet das bei jedem Lauf aus dem Stand: Wartet gerade eine andere
    Frage, kommt diese nach deren Antwort, und ein Tag, der zwischen zwei Läufen nach hinten
    und wieder zurück geht, fragt nichts. Verschiebt sich der Tag wieder, erledigt sich die
    offene Frage; liegt der neue Tag noch weiter hinten, kommt eine neue, geht er nach vorn,
    keine.
  - `in_library` stellt die Suche selbst, bevor sie sucht, auch gleich nach einer Freigabe
    durch einen sicheren Treffer, und noch einmal, wenn sie gerade das Gegenstück in der
    anderen Sprache gefunden hat: Ist das Buch in anderer Form in der Bibliothek, als eigenes
    Buch derselben Sprache (Audible führt die Ausgabe getrennt) oder als das Gegenstück, das
    die Suche kennt (nicht, wenn die Person zu ihm schon Nein gesagt hat), fragt AudioARR, ob
    das reicht. Solange die Frage offen ist, ruht die Suche („Wartet auf eine Antwort: das Buch
    ist schon in der Bibliothek“), und die wiederkehrende Suche lässt die Anfrage aus, damit
    sie die anderen nicht aufhält. Endet die Frage ohne Antwort (das Buch verlässt die
    Bibliothek, ein Admin zieht sie zurück, niemand kann sie mehr beantworten), ist die Anfrage
    gleich wieder dran. „Ja“ erfüllt die Anfrage mit dem Buch aus der Bibliothek, „Nein“ sucht
    weiter. Jedes Buch wird einmal angeboten. Ist der Schalter aus, fragt AudioARR nicht, eine
    offene Frage hält die Suche aber an. Verlässt das Buch die Bibliothek, erledigt sich die
    Frage.
  - Gefragt wird nur, wer antworten kann: wer sich schon einmal angemeldet hat und die Frage
    in der Request-App sieht, und der Chat-Agent bei Anfragen unter seinem Login, wenn Hermes
    und die Rückmeldungen an sind ([hermes.md](hermes.md#was-der-agent-zurückgemeldet-bekommt)).
    Anfragen mit dem API-Key (`api`) fragt AudioARR nicht, Anfragen unter dem Login des
    Agenten, mit dem sich niemand angemeldet hat (Vorgabe `hermes`), nur, wenn Hermes und die
    Rückmeldungen an sind, auch bei `long_not_found` und `other_language`. Eine Frage, die
    niemand mehr beantworten kann, hält die Suche nicht an und zählt nicht als wartend.
- Der Admin-Bereich zählt mit (`GET /wishes/summary`): `asked` sind Anfragen, zu denen eine
  Frage auf die Person wartet (ohne „Geht gerade nicht“), `answered` Anfragen, die auf
  Freigabe warten und deren Frage in eigenen Worten die Person beantwortet hat: Jetzt
  entscheidet ein Admin. `to_decide` sind die Anfragen, die auf Freigabe warten, ohne die aus
  `asked`; diese Zahl steht in der Navigation neben „Wünsche“. Die Liste der Wünsche zeigt an
  jedem Wunsch seine Frage mit der Antwort, die Seite des Wunschs alle seine Fragen, wo
  „Worte ändern“ und „Zurückziehen“ eine offene ändern
  ([oberflaeche.md](oberflaeche.md#ein-wunsch-wishesid)). Die Wochenübersicht nennt Fragen
  zu den eigenen Anfragen unter „Wartet auf dich“ und führt eine Anfrage, die auf eine
  Antwort wartet, nicht unter „Hängt“
  ([benachrichtigungen.md](benachrichtigungen.md#wochenübersicht)).
- Jede Antwort merkt sich die Felder des Wunschs davor und danach. Ändern oder zurücknehmen
  geht, solange der Wunsch noch da steht, wo die Antwort ihn hingestellt hat: Eine Suche darf
  gelaufen sein, ein Download nicht, und was die Antwort geändert hat (Buch, Ausgabe, Fassung,
  Sprecher, Ausweichen), hat seitdem niemand anders geändert. Zurückgesetzt wird nur, was die
  Antwort geändert hat; was ein Admin danach an anderen Feldern ändert, bleibt. Hat erst die
  Suche nach der Antwort den Stand verschoben (etwa von „nicht gefunden“ auf „Wartet: …“),
  kommt auch der Stand von vor der Antwort zurück. Während eine
  Suche gerade läuft, wartet das Ändern (409), denn die Suche arbeitet noch mit der Antwort.
  Hätte der Wunsch danach wieder ein Buch, für das inzwischen jemand anders einen Wunsch offen
  hat, oder ist zum Wunsch inzwischen eine neue Frage offen, geht es auch nicht. Geht es
  zurück auf das Buch von vorher, kommt auch das Ausweichen von vorher mit (was die Suche für
  die Sammlung fand, gilt nicht für den Band). `can_change` sagt der App, ob es gerade geht;
  `undo_until` (30 Sekunden nach der Antwort), wie lange sie „Rückgängig“ gleich nach der
  Antwort zeigt.
- Zurückziehen (nur offene Fragen) lässt einen Wunsch unter „Geht gerade nicht“ wieder auf
  Freigabe warten, außer das Buch oder die Serie ist inzwischen wieder gewünscht oder in der
  Bibliothek (409). Bände eines Serienwunschs, für die das gilt, bleiben abgelehnt.
- „Ablehnen“ (`POST /wishes/{id}/reject` und `POST /wishes/reject`, auch aus älteren
  Oberflächen und Skripten) stellt bei einem Wunsch, hinter dem eine Person steht, die Frage
  „Geht gerade nicht“ mit dem Grund als Text. Der Wunsch ist abgelehnt wie bisher („Abgelehnt:
  …“), die Person sieht die Frage statt eines bloßen „Abgelehnt“ und bekommt eine Nachricht,
  nicht zwei.
- Die Anfrage trägt ihre Frage: `question` an einem Wunsch (in den Antworten von `/wishes` und
  auf eine Antwort) ist die offene Frage, sonst die zuletzt beantwortete, solange sich die
  Antwort ändern lässt, auch während einer Suche, damit sie nicht mit jeder Suche verschwindet.
  Bände tragen ihre eigene. Suchtreffer, Entdecken, Buchseite und Lücken sagen mit
  `wish.asks_you`, dass zur eigenen Anfrage eine Frage wartet: zu ihr, zu einem ihrer Bände
  oder zu ihrer Serie; bei fremden Anfragen steht immer `false`.
- Solange eine Frage eines Admins offen ist, gibt die Vorabsuche
  ([Sichere Treffer ohne Freigabe](#sichere-treffer-ohne-freigabe)) den Wunsch nicht selbst
  frei, es entscheidet die Antwort.
- Verlauf: `wish.asked`, `wish.answered`, `wish.answer_undone`, `wish.question_changed`,
  `wish.question_withdrawn`, `wish.question_reminded`. Der Push „Frage an dich“ hört auf
  `wish.asked` und die Erinnerung ([benachrichtigungen.md](benachrichtigungen.md#nachrichten-pro-person-ap-192)).

Festgelegte Regeln (Vorschlag vom 24.11.2026):
Frage als Schicht über dem Stand, Admin-Fragen nur vor der Freigabe, Freigabe im Namen des
fragenden Admins, „Ja, gekürzt“ als Fassung `any`, `other_language` nur für vorgeschlagene
Gegenstücke, 30 und 90 Tage bei `long_not_found`, die Frage-Nachricht für alle an, der
frühestmögliche Tag 30 Tage nach dem 25.11.2026, die 30 Tage Ruhe nach einer Antwort,
höchstens drei neue Fragen pro Person und Lauf und keine Fragen zu Bänden eines
Serienwunschs; „Ablehnen“ als „Geht gerade nicht“, die beantwortete Frage an der Anfrage,
solange sich die Antwort ändern lässt, `asks_you` auch über Serie und Bände und keine
Selbstfreigabe bei offener Frage eines Admins; `abridged_only` nur nach „nichts gefunden“ und
einmal je Anfrage, `not_released` nur für Tage mehr als 14 Tage voraus, die später sind als
der Tag, den die Anfrage kannte (seit sie ihr Buch hat), und als jeder schon gefragte Tag,
`in_library` vor der Suche mit Pause, ohne dass die wartende Anfrage die wiederkehrende Suche
aufhält, jedes Buch einmal angeboten und kein Gegenstück, zu dem die Person Nein gesagt hat,
gefragt nur, wer antworten kann (auch für die Fragen
von vorher), und die Zahlen für Admin-Bereich und Wochenübersicht, die Zahl neben „Wünsche“
ohne Anfragen, deren Frage auf die Person wartet. Die Texte der App stehen so auf der Ideenseite; für „Nur als Sammlung“ nennt die App den Titel der
Sammlung statt der Bände, die Dankestexte sind neu geschrieben.

### Antworten in der Request-App

Die Person sieht ihre Fragen an drei Stellen und beantwortet sie an zweien, immer über denselben
Ablauf (`lib/mine/answering.svelte.ts`), damit eine Karte und ein Hörbuch nie verschiedene
Antworten zeigen. Wie das aussieht: [oberflaeche.md](oberflaeche.md#eine-frage-beantworten).

- **„Frage an dich“** (gelber Punkt) steht auf Covern, in Zeilen und auf der Seite einer Anfrage,
  sobald `asks_you` oder die offene `question` der Anfrage oder eines Bands es sagt.
- **„Fragen an dich“** oben in „Meine Hörbücher“: eine Karte je offener eigener Frage
  (`GET /questions?state=open&mine=true`), mit Cover, Grund, Titel, Frage und den zwei Antworten.
- **Auf dem Hörbuch** der Grund, die Frage und die zwei Antworten statt „Anfragen“ oder
  „Angefragt“. Für „Geht gerade nicht“, dessen Anfrage abgelehnt ist, holt das Hörbuch die Frage
  aus den offenen Fragen (`questionFor`). Eine Serie und ein Buch ohne ASIN zeigen auf der Seite
  der Anfrage nur das Wort; geantwortet wird dann in „Meine Hörbücher“.
- **Antworten** ruft `POST /questions/{id}/answer` (bei `own_question` mit dem Text); danach
  folgen das Abzeichen, der Rest der Grenzen (`GET /users/me`) und das Wort auf jedem Cover, und
  nach „Für später merken“ das Gemerkte. Der Toast „Antwort gespeichert“ bietet „Rückgängig“.
- **„Antwort ändern“** (auf der Dankeskarte und dem Hörbuch, solange `can_change`) und
  **„Rückgängig“** im Toast rufen beide `DELETE /questions/{id}/answer`: Die Frage ist wieder
  offen, und die Person antwortet neu. `PUT /questions/{id}/answer` nutzt die Request-App nicht.
- **Fehler** in den Worten der App: ohne Verbindung der Satz dazu, 409 beim Antworten „Die Frage
  hat sich inzwischen erledigt.“ (die Fragen laden neu). 409 beim Zurücknehmen: Die App holt die
  Frage (`GET /questions/{id}`) und die Anfrage. Sucht AudioARR gerade danach (`searching`, der
  Server sagt „gleich geht es wieder“), bleibt „Antwort ändern“ mit „AudioARR sucht gerade danach.
  Versuch es gleich noch einmal.“; ist die Frage inzwischen wieder offen, gilt sie als
  zurückgenommen; sonst „Die Antwort lässt sich nicht mehr ändern.“, mit `can_change` so, wie der
  Server es jetzt sagt (meist ohne „Antwort ändern“). Eine leere eigene Antwort: „Schreib zuerst
  deine Antwort.“ (geschickt wird dann nichts), sonst „Das hat nicht geklappt. Versuch es gleich
  noch einmal.“
- Die App zeigt nie, wer gefragt hat (`asked_by_login`), auch Admins nicht.

Vorgegeben sind Fragen statt Ablehnen mit zehn Gründen. Für die Request-App dazu gewählt:

- „Antwort ändern“ und „Rückgängig“ nehmen die Antwort zurück und zeigen die Frage wieder, statt
  sie mit `PUT` direkt umzustellen: So sieht die Person die Frage noch einmal, wie im Prototyp.
  Der Server hält das offen, solange `can_change` gilt; der Toast steht 6 Sekunden wie jeder Toast,
  „Antwort ändern“ bleibt so lange, wie es geht.
- Nach einem „Nein“, mit dem AudioARR weitersucht, sagt das Hörbuch, was noch fehlt („Die
  ungekürzte Fassung gibt es noch nicht.“), an der Stelle von „Noch nicht gefunden.“; solange sich
  die Antwort ändern lässt, steht dort der Dank. Nach dieser Zeit fragt das Hörbuch dafür einmal je
  Öffnen nach den beantworteten Fragen der eigenen Anfrage. Die Zeilen unter „Unterwegs“ zeigen den
  Satz nicht, weil jede Zeile dafür eine eigene Abfrage bräuchte. Nach einem „Nein“, das die
  Anfrage beendet, zeigt das Hörbuch, was der Stand sagt.
- Eine Frage in eigenen Worten schickt mit „Antwort schicken“ (dem Text der Fragen), nicht mit
  „Senden“; die Texte `questions.*` gehören zu den Fragen und werden nicht doppelt geführt.
- Wartet die Anfrage noch auf Freigabe, während eine Frage offen ist, behält der zweite Schritt
  seinen Ring, `aria-current` und „jetzt“ trägt aber nur der dritte: So steht vor dem jetzigen
  Schritt keiner, der noch nicht erreicht wäre, und es gibt nur einen jetzigen.
- Während AudioARR mit einer Antwort sucht, lässt der Server sie nicht zurücknehmen
  („gleich geht es wieder“). „Antwort ändern“ bleibt dann stehen, mit der Bitte, es gleich noch
  einmal zu versuchen, statt zu verschwinden, als ginge es nie mehr.
- „Geht gerade nicht“ zeigt auf dem Hörbuch keine vier Schritte, denn „dann geht es weiter“
  stimmte nicht.
- Solange eine Frage offen ist, zeigen nur die kleinen Angaben, was sie anbietet; die Liste der
  Angaben ab 900 px bleibt die des Buchs.
- Eine Antwort, deren Karte mit der Frage verschwindet (409), meldet der Toast; auf dem Hörbuch
  steht der Satz an der Stelle des Hinweises.
- Dankeskarten bleiben, bis die Person einen anderen Tab öffnet, auch über ein Hörbuch und
  zurück; nach einer anderen Anmeldung im selben Tab ist alles vergessen.

## Rückgängig, Zurückziehen, Wiederherstellen

Nur die Person, die angefragt hat, und nur für ihre eigene Anfrage (`core/undo.py`). Die
30 Sekunden zählt die Uhr des Servers. Geht es nicht mehr, antwortet AudioARR mit 409 und
`message`, zum Beispiel „Das lässt sich nicht mehr rückgängig machen“.

- **Rückgängig** (`POST /wishes/{id}/undo`, 204): Bis 30 Sekunden nach dem Anfragen
  (`UNDO_WINDOW`) verschwindet die Anfrage, als hätte es sie nie gegeben, solange sie und jeder
  ihrer Bände noch wartet (`awaiting_approval`, `pending`) und kein Release geladen wurde. Mit
  ihr gehen ihre Bände, ihr Verlauf und ihre eingeplanten Suchen; hat die Anfrage das Folgen
  der Serie begonnen, endet es wieder (ein Folgen von vorher bleibt), und Bände, die sie für die
  Person freigeschaltet hat, sind wieder gesperrt
  ([Jede Person sieht nur ihre Bücher](bibliothek.md#jede-person-sieht-nur-ihre-bücher)). Für
  die Grenzen zählt sie nicht mehr. Läuft die Suche schon, ist es zu spät. Eine Anfrage, die jemand im Namen der
  Person gestellt hat, nimmt sie nicht zurück, sie zieht sie zurück.
- Damit bis dahin nichts geschehen ist, soll die Request-App ihre Anfragen mit
  `undoable: true` schicken: Die erste Suche (auch die vor der Freigabe), der Tag für
  freigeschaltete Bände und die Nachrichten zu `wish.created` warten dann 40 Sekunden
  (`UNDO_GRACE`), etwas länger als „Rückgängig“ geht.
  Wird die Anfrage zurückgenommen, finden die wartenden Nachrichten nichts mehr. Ohne das Feld
  geht „Rückgängig“ ebenso, aber die Suche beginnt sofort, und läuft sie, ist es zu spät.
  `undoable` gilt nur für eigene Anfragen angemeldeter Personen, nicht im Namen anderer und
  nicht über den API-Key.
- **Zurückziehen** (`DELETE /wishes/{id}`): solange die Anfrage und jeder ihrer Bände auf die
  Freigabe oder die Suche wartet, gesucht wird oder nicht gefunden wurde (`awaiting_approval`,
  `pending`, `searching`, `not_found`); sonst 409 „Diese Anfrage lässt sich nicht mehr
  zurückziehen“. Ein Band geht nur mit seiner Serie. `actions` enthält `cancel` genau dann,
  wenn es geht. `wish.cancelled` merkt sich in `data.from`, wo die Anfrage stand (bei Serien
  dazu `data.volumes_from` pro Band). Mit `manage_requests` bricht man jede Anfrage ab wie
  bisher.
- **Wiederherstellen** (`POST /wishes/{id}/restore`, Antwort: die Anfrage): bis 30 Sekunden
  nach dem eigenen Zurückziehen, nicht nach einem Abbruch durch einen Admin, und nur, wenn beim
  Zurückziehen noch nichts geladen wurde (wer Anfragen verwaltet und die eigene später abbricht,
  holt sie so nicht zurück). Was auf die Freigabe wartete, wartet wieder; alles andere steht auf
  `pending` und wird neu gesucht. Die Grenzen gelten wie für eine neue Anfrage: Hat inzwischen
  eine andere Anfrage den frei gewordenen Platz belegt, antwortet AudioARR mit 409 und
  `limit_reached: true`. Ist das Buch inzwischen in der Bibliothek oder wieder angefragt, ebenso
  409. Im Verlauf steht `wish.restored`.
- Eine Suche, die für eine zurückgezogene oder zurückgenommene Anfrage noch läuft, tut nichts
  mehr und überschreibt den Stand nicht, auch nicht, während der Download-Client das Release
  gerade annimmt: Dann bleibt die Anfrage zurückgezogen, und `downloads.poll` entfernt den
  Download wieder ([downloads.md](downloads.md#download-starten-grab)).

### In der Request-App

Angefragt wird nur auf dem Hörbuch, mit einem hellen Knopf (Prototyp „Buch als Bühne“,
[oberflaeche.md](oberflaeche.md#ein-hörbuch)); Cover, der Vorschlag oben, der Kalender,
„Weiterhören“, die Reihe der KI und die einzelnen Bände der Lücken öffnen nur noch das Hörbuch.
Ausnahme ist die ganze Serie: „Fehlende anfragen“ und „Nur die Lücken“ auf der Seite „Lücken“
bleiben. Code: `lib/book/requesting.svelte.ts`, der Toast in `lib/portal/toast.svelte.ts`.

- **Anfragen:** `POST /wishes` mit `undoable: true` und dem, was unter „Sprache und Fassung wählen“
  anders als vorbelegt steht (`lib/book/fold.ts`). Danach der Toast „Angefragt“ mit dem Titel und
  „Rückgängig“ für 6 Sekunden; „Rückgängig“ ruft `POST /wishes/{id}/undo`. Antwortet der Server dort
  mit 409, zeigt der Toast seinen Satz, und die Anfrage bleibt (zurückziehen geht dann noch). Wer
  das Blatt während der Anfrage schließt, fragt trotzdem an.
- **Ein angekündigtes Buch** fragt „Anfragen, sobald es erscheint“ als gewöhnliche Anfrage an, die
  bis zum Erscheinungstag wartet ([wuensche.md](wuensche.md#angekündigte-bücher)), mit „Erscheint
  am …“ darunter. „Für später merken“ merkt immer nur (`POST /watchlist` mit
  `request_on_release: false`): Am Erscheinungstag fragt es nichts an.
- **Zurückziehen** („Anfrage zurückziehen“ auf dem Hörbuch, „Zurückziehen“ auf der Seite einer
  Anfrage für eine Serie oder ein Buch ohne ASIN)
  ruft sofort `DELETE /wishes/{id}`, ohne Nachfrage; der Toast „Anfrage zurückgezogen“ bietet
  „Rückgängig“ (`POST /wishes/{id}/restore`). Der Server hält das 30 Sekunden offen, der Toast
  steht 6. Angeboten wird es nur, wo das Zurückholen gehen kann (`mayWithdraw` in
  `lib/app/requests.ts`): `cancel` in `actions`, kein Band, und die Anfrage und jeder ihrer Bände
  stehen noch vor dem Laden.
- **Ganze Serie:** „Ganze Serie anfragen“ auf dem Hörbuch eines Bands öffnet den Dialog
  ([entdecken.md](entdecken.md#ganze-serie-anfragen)); auch diese Anfrage ist `undoable`, der
  Toast sagt „Angefragt“ mit dem Namen der Serie, und „Rückgängig“ nimmt ihre Bände und ein Folgen,
  das sie begonnen hat, mit zurück; „Serie folgen“ und „Gemerkt“ zeigen danach wieder, was der
  Server hält. „Fehlende anfragen“ und „Nur die Lücken“ auf der Seite „Lücken“ fragen ebenso an
  (`series_id`, `skip_asins` und `undoable: true`), mit demselben Toast; danach lädt die Karte neu.
  Im Admin-Bereich wünschen dieselben Knöpfe sofort, ohne `undoable`.
- **Was nicht geht**, sagt ein Satz unter dem Knopf, ohne Rot: „Das hat nicht geklappt. Versuch es
  gleich noch einmal.“, ohne Verbindung der Satz dazu, bei `limit_reached` der Satz, wie viel
  noch geht ([Grenzen pro Nutzer](#grenzen-pro-nutzer)). Scheitert das Zurückholen an einer
  Grenze, sagt der Toast denselben Satz.
- **Die Anfrage eines anderen** für dasselbe Buch (`wish.mine` falsch) zeigt das Wort ihres
  Stands und die Schritte, ohne „Anfragen“ und ohne Zurückziehen, mit „Das hat schon jemand
  angefragt. Du musst nichts tun.“; „Für später merken“ bleibt. Wer angefragt hat, steht nirgends.
- Wer keine Freigabe braucht (`requires_approval` falsch), sieht den Schritt „Ein Admin gibt
  frei“ von Anfang an erledigt, mit „Für dich nicht nötig, es geht gleich los.“
- Den Sprecher und „Nur genau diese Lesung“ (`pin_edition`) fragt die Request-App nicht mehr ab;
  Admins setzen beides im Admin-Bereich ([wuensche.md](wuensche.md#vorgaben-zur-anfrage)).
- Ältere Links auf `/app/requests/{id}` (Nachrichten, Lesezeichen) führen für ein Buch mit ASIN
  auf dessen Hörbuch; die Seite bleibt für Serien und Bücher ohne ASIN.
- **Freischalten:** Sieht jede Person in Audiobookshelf nur ihre Bücher
  ([bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)), steht auf einem Buch der
  Bibliothek, das das eigene Konto noch nicht zeigt (`locked`), „Freischalten“ statt „Jetzt hören“.
  Es ruft sofort `POST /unlocks`, ohne Toast und ohne „Rückgängig“; danach steht „Jetzt hören“ mit
  dem Link aus der Antwort da. Code: `lib/book/unlocking.svelte.ts`.

Der Prototyp dazu gibt vor: kein Plus mehr auf Covern, ein Tippen auf ein Cover
öffnet immer das Buch, angefragt wird nur dort mit einem hellen Knopf und danach 6 Sekunden
„Rückgängig“; am Handy ein Blatt von unten, ab 900 px eine Seite; die vier Schritte; flach und
dunkel; nie der Name eines Admins; Wörter statt Symbole; Bewegung nur als Antwort; die
Zurück-Taste schließt, was über der Ansicht liegt.

Darüber hinaus entschieden:

- Ohne Freigabe ist der zweite Schritt von Anfang an erledigt („Für dich nicht nötig, es geht
  gleich los.“ statt „Das geht meist noch am selben Tag.“), außer die Anfrage steht gerade dort.
- Die Anfrage eines anderen zeigt ihr Wort und ihren Schritt, ohne „Anfragen“ und Zurückziehen,
  mit „Das hat schon jemand angefragt. Du musst nichts tun.“; „Für später merken“ bleibt.
  „Nachricht, wenn es bereit ist“ gibt es dort nicht, weil die API Nutzern die Anfrage eines
  anderen nicht zeigt.
- „Sprache“ unter „Sprache und Fassung wählen“ hat die zwei Möglichkeiten, die zur gezeigten Ausgabe
  passen („Deutsch, sonst Englisch“ und „Nur Deutsch“, oder die englischen); eine andere Sprache
  heißt, deren Ausgabe zu öffnen. Vorbelegt wird aus dem `fallback_language` der Buchseite, für eine
  Ausgabe in der anderen Sprache also „Nur …“; geschickt wird nur, was davon abweicht.
- Zurückziehen fragt nie nach; der Toast mit „Rückgängig“ ist das Netz (der Server holt die
  Anfrage 30 Sekunden lang zurück, der Toast steht 6).
- Zurückziehen bietet die Request-App nur an, wo „Rückgängig“ es zurückholen kann. Wer Anfragen
  verwaltet, darf auf dem Server auch einen laufenden Download abbrechen; ohne Nachfrage zerstörte
  ein Tippen dann einen Download, den nichts zurückholt. Das geht weiter im Admin-Bereich.
- Ein Link von außen auf `/app/books/{asin}` zeigt das Hörbuch auch am Handy als Seite, mit
  „Zurück“ zu „Entdecken“.
- Es gibt immer nur einen Toast; ein neuer ersetzt den alten in derselben Fläche.
- „Anfragen, sobald es erscheint“ ist eine gewöhnliche Anfrage, „Für später merken“ merkt nur.
  Deshalb sagen Merkliste und Kalender bei einem nur gemerkten Buch nichts mehr von einer Anfrage
  am Erscheinungstag („Noch nicht erschienen“, „Steht auf deiner Merkliste.“), außer eine Serie
  des Buchs wird gefolgt.
- Ein bereites Buch ohne Link nach Audiobookshelf zeigt „Bereit zum Hören“ als Wort statt eines
  Knopfs, der nirgends hinführt.
- Die Sätze des Servers zu 409 (Rückgängig, Zurückholen, Zurückziehen) zeigt die App, wie er sie
  sagt, also deutsch; eigene Sätze in beiden Sprachen hat sie nur, wenn einer fehlt.
- „Anfragen“, „Merken“ und der Knopf je Band verschwinden auch aus Kalender, „Weiterhören“, der
  Reihe der KI und den Lücken, statt zu Links „Anfragen“ zu werden, die nichts anfragen: Cover und
  Titel führen dort ohnehin zum Hörbuch.
- „Freischalten“ ist der helle Knopf des Hörbuchs an der Stelle von „Jetzt hören“, mit demselben
  Kreis wie „Anfragen“, ohne Toast und ohne „Rückgängig“, weil nichts eine Freischaltung
  zurücknimmt. Danach geht der Fokus auf „Jetzt hören“, und Bildschirmleser hören, dass es eine
  Minute dauern kann.
- Ein gesperrtes Buch heißt überall „In der Bibliothek“ statt „Bereit zum Hören“: auf Covern, in
  „Weiterhören“ und auf dem Hörbuch für alle ohne das Recht `request`, die es nicht freischalten
  können. „Bereit zum Hören“ verspräche, dass es in der App wartet. Freigeschaltet heißt es wieder
  „Bereit zum Hören“.
- Was ein Tab freigeschaltet hat, merkt er sich für jede Stelle bis zum Neuladen der Seite, nicht
  nur auf dem offenen Hörbuch und nicht nur, bis die Daten es sagen: Eine Freischaltung nimmt
  nichts zurück, und Reihen, die vorher geladen wurden, sagen noch `locked`.
- Scheitert das Freischalten mit 409 (nicht mehr in der Bibliothek), steht „Das Buch ist nicht
  mehr in der Bibliothek. Du kannst es anfragen.“ da (der Satz des Servers ist nur deutsch), und
  das Hörbuch lädt neu und bietet „Anfragen“ an; sonst „Das hat nicht geklappt.
  Versuch es gleich noch einmal.“ oder der Satz zur fehlenden Verbindung.
- Gibt die Antwort keinen Link, steht „Bereit zum Hören“ als Wort da, mit „Freigeschaltet. Es kann
  eine Minute dauern, bis es in deiner App Audiobookshelf erscheint.“
- Auf der Seite „Lücken“ bleiben „Fehlende anfragen“ und „Nur die Lücken“ für die ganze Serie,
  denn dafür ist die Seite da. Sie fragen an wie „Ganze Serie anfragen“ auf dem Hörbuch, mit dem
  Toast und „Rückgängig“; im Admin-Bereich wünschen sie weiter sofort.

## Zahlen für die Request-App

- `GET /wishes/mine` zählt die eigenen Anfragen (Bücher und Serien, nicht ihre Bände):
  `open` (noch in Arbeit), `fresh` (angekommen, seit die Person zuletzt nachgesehen hat:
  importiert oder in der Bibliothek gefunden, ohne Upgrades; eine Serie zählt einmal; nur
  was noch erfüllt ist, ein zurückgenommenes „Ja, jetzt hören“ nicht) und
  `questions` (offene Rückfragen zu eigenen Anfragen und ihren Bänden, auch „Geht gerade
  nicht“, bis die Person es mit „Okay“ oder „Für später merken“ schließt).
- `POST /wishes/mine/seen` (204) merkt sich, dass die Person ihre Anfragen angesehen hat
  (`users.mine_seen_at`), danach ist `fresh` 0. Wer schon vor Migration 0038 da war, beginnt
  mit deren Zeitpunkt; ohne Zeitpunkt zählt alles, was je angekommen ist. Der API-Key hat keine
  eigenen Anfragen (400).
- `wish.mine` an Suchtreffern, Entdecken, Buchseite und Lücken: die Person hat die Anfrage
  selbst gestellt, auch über die Serie. Wer sonst angefragt hat, steht nirgends. Anderswo,
  etwa in Bibliothek, Upgrades und auf den Buch- und Serienseiten der Verwaltung, steht immer
  `false`. Wo `mine` steht, sagt `wish.asks_you`, ob eine Frage dazu auf die Person wartet.
- `book.asin` an einer Anfrage nennt die Ausgabe für die Buchseite (`/app/books/{asin}`): die
  festgelegte, sonst die beste (`rank_editions`). Push und E-Mail zu einer Anfrage führen
  Nutzer der Request-App dorthin, ohne ASIN auf `/app/requests/{id}`. Die Nachricht über eine
  neue Anfrage an Freigebende führt weiter auf die Anfrage.
- Wie viel noch geht, steht in `quota` von `GET /users/me`
  ([Grenzen pro Nutzer](#grenzen-pro-nutzer)).

Regeln dieses und des vorigen Abschnitts (Vorschlag vom
24.11.2026, beim Bau von PR #123 ergänzt): „Rückgängig“ löscht eine Anfrage
in den ersten 30 Sekunden spurlos, statt sie abzubrechen, und mit `undoable` warten ihre erste
Suche und die Nachrichten dazu 40 Sekunden; Zurückziehen geht, bis etwas geladen wird, und hat
ein eigenes „Rückgängig“ (Wiederherstellen, in den Grenzen und nur vor einem Download); das
Abzeichen zählt ab einem eigenen Zeitpunkt (`users.mine_seen_at`), nicht ab dem des
Rückblicks; die Nachricht an Freigebende über eine neue Anfrage führt auf die Anfrage statt auf
die Buchseite, weil es dort um die Entscheidung geht; lassen beide Grenzen gleich viel übrig,
nennt `quota.limited_by` `open`.

## Rückblick „Seit deinem letzten Besuch“

`GET /me/recap` sagt, was seit dem letzten Besuch mit den eigenen Anfragen geschah
(`core/recap.py`), für die Kreise oben in der Request-App. Ein Eintrag je Anfrage, höchstens 20,
in dieser Reihenfolge und darin das Neueste zuerst:

1. `ready`: ein Buch der Anfrage ist angekommen (importiert oder in der Bibliothek gefunden)
   und die Anfrage erfüllt. Auch für Anfragen anderer, denen die Person mit „Benachrichtige
   mich“ folgt (`wish.mine` ist dann `false`). Upgrades zählen nicht.
2. `question`: eine Rückfrage wartet auf die Person. Sie hängt nicht am letzten Besuch und
   kommt wieder, bis sie beantwortet ist.
3. `progress`: freigegeben, ein Release wird geladen, importiert oder umgewandelt.
4. `not_found`: die Suche fand nichts und sucht weiter (das erste Ereignis `wish.not_found`
   der Anfrage, [hermes.md](hermes.md); ein späteres ist nur für den Chat-Agenten).
5. `offer`: ein neuer Band einer Serie, aus der die Person etwas angefragt hat, ist seit dem
   letzten Besuch erschienen: „Du hast „…“ angefragt. Möchtest du auch Band …?“. Nicht für
   Serien, denen die Person folgt (die fragen neue Bände von selbst an), nicht für
   Sammelbände und nicht für Bände, die in der Bibliothek, angefragt, auf der Merkliste oder
   abgelehnt sind.

Jeder Eintrag hat `key` (gleich, solange er dasselbe meint), `kind`, `occurred_at`, `title`,
`wish` (`null` beim Angebot), `book`, `series`, `progress`, `step` (2 „Ein Admin gibt frei“,
3 „AudioARR besorgt es“, 4 „Du hörst es“), `question` und `offer` (`series`, `position`,
`requested`). Zurückgezogene und abgelehnte Anfragen fehlen. Eine Anfrage, die ein Admin mit
„Geht gerade nicht“ abgelehnt hat, steht als `question` darin, bis die Person „Für später
merken“ oder „Okay“ antwortet. Bei einer Serie zeigt `book` den Band, um den es geht; fehlt er,
bei `progress` den ersten Band auf dem Weg, sonst den ersten, der noch nicht gefunden ist.

`POST /me/recap/seen` mit `{"until": "…"}` aus der Antwort merkt sich den Besuch
(`users.recap_seen_at`, eins je Konto), der nächste Rückblick beginnt dort. Der Zeitpunkt geht
nie zurück und nie in die Zukunft. Ohne Besuch beginnt der Rückblick mit dem ersten Login
(nach Migration 0038 mit dem letzten Login davor), höchstens 30 Tage zurück.

`POST /me/recap/offers/{book_id}/dismiss` ist „Nein, danke“ zu einem neuen Band: er kommt
nicht wieder, und die Zeile „Für dich von der KI“ schlägt ihn auch nicht vor (gespeichert wie
dort „Nicht interessiert“). Der API-Key hat keinen Rückblick (400).

Festgelegte Regeln (Vorschlag vom 24.11.2026):
neue Bände nur aus Serien, aus denen die Person selbst angefragt hat, und nur, wenn sie seit
dem letzten Besuch erschienen sind; „Nein, danke“ ohne eigene Tabelle; `wish.not_found`
schreibt AudioARR seitdem für jede Anfrage einer Person, nicht nur für die, denen der Agent
folgt. Nach dem Update kommt es daher einmal für alle Anfragen, die schon länger nichts
gefunden haben.

### Rückblick in der Request-App

Die Request-App zeigt den Rückblick als Kreise auf „Entdecken“ und, nach einem Tippen auf einen
davon, als Geschichte darüber, eine Karte je Eintrag und am Ende eine Zusammenfassung
([oberflaeche.md](oberflaeche.md#seit-deinem-letzten-besuch),
[entdecken.md](entdecken.md#seit-deinem-letzten-besuch)). Von selbst startet sie nie. Code in
`frontend/src/lib/recap/`, die Aufrufe in `lib/api/recap.ts`.

- **Laden:** `GET /me/recap` einmal je Besuch von „Entdecken“ und nach den Live-Ereignissen
  `wish.`, `import.` und `release.`, nie während die Geschichte offen ist (dann einmal danach).
  Schlägt das erste Laden fehl, gibt es keine Kreise; ein späterer Fehler lässt die da, die schon
  stehen.
- **Gesehen:** `POST /me/recap/seen` mit dem `until` der geladenen Antwort, einmal je Rückblick,
  und nur, wenn die Zusammenfassung kommt und jede Karte gesehen ist, oder wenn die Person über „Zu
  meinen Hörbüchern“ geht. Schließt sie die Geschichte vorher, bleibt der Zeiger, wo er war: Der
  Browser merkt sich je Login, welche Einträge gezeigt wurden (`key` und `occurred_at`, mit dem
  `since` des Rückblicks), und zeigt ihre Kreise grau, die anderen hell, bis ein Rückblick mit
  anderem `since` kommt. Ein neueres Ereignis unter demselben `key` ist wieder neu. Schlägt der
  Aufruf fehl, bleibt das Gemerkte, und der nächste Anlass versucht es noch einmal. Ein `since`,
  das 30 Tage vor `until` liegt, ist der gekürzte Beginn (`MAX_AGE`), nicht der Zeiger: Es rückt
  mit jedem Laden mit, und die Request-App behandelt solche Rückblicke als denselben.
- **Fragen:** Antworten und „Antwort ändern“ gehen über `POST` und `DELETE
  /questions/{id}/answer` wie in „Meine Hörbücher“ ([Antworten in der
  Request-App](#antworten-in-der-request-app)). Eine offene Frage kommt wieder, bis sie
  beantwortet ist.
- **Neue Bände:** „Anfragen“ ruft `POST /wishes` mit `undoable: true` und der Ausgabe des Bands
  (`edition_asin`), „Rückgängig“ auf der Karte `POST /wishes/{id}/undo`
  ([In der Request-App](#in-der-request-app)). „Nein, danke“ ruft
  `POST /me/recap/offers/{book_id}/dismiss` und nimmt den Kreis sofort weg; schlägt das fehl,
  bleibt es still, und der Band kommt wieder.
- **Was die Person hier tat:** Was sie in diesem Tab zurückgezogen hat, behält seinen Kreis mit
  „Zurückgezogen“, obwohl der Server zurückgezogene Anfragen weglässt; eine hier beantwortete
  Frage behält „Beantwortet“, obwohl der Server nur offene Fragen schickt und die Anfrage danach
  unter anderem `key`; ein hier angefragter Band bleibt „Neu für dich“ mit „Schon angefragt.“.
  Das gilt, solange es derselbe Rückblick ist. Bringt der Server zur selben Anfrage „Bereit zum
  Hören“ oder eine andere Frage, gilt seins.
- **Abzeichen:** Der Rückblick ändert `mine_seen_at` nicht. Eine Karte „Bereit zum Hören“ nimmt
  dem Abzeichen an „Meine Hörbücher“ nichts; das tut erst ein Besuch dort.

Vorgegeben sind ein Zeiger „zuletzt gesehen“ je Konto und der Rückblick als Geschichte, die
nur von den Kreisen startet. Die Regeln dazu: Der Zeiger
rückt erst, wenn die Person jede Karte gesehen hat oder über „Zu meinen Hörbüchern“ geht; was eine
früher geschlossene Geschichte nicht zeigte, kommt beim nächsten Besuch wieder, und was sie
zeigte, bleibt in diesem Browser grau. Weil es einen Zeiger je Konto gibt, leert ein Zeiger, der
am Handy rückt, auch die Kreise am Computer. Das Abzeichen behält seinen eigenen Zeitpunkt statt
einem je Buch. „Nein, danke“ wird gespeichert, anders als in der Vorführung des Prototyps.

## Sichere Treffer ohne Freigabe

Einstellungen → Wunsch-Portal, „Sichere Treffer ohne Freigabe laden“
(`portal.auto_approve_sure_match`, anfangs aus) und „Ab Zuordnung (%)“
(`portal.auto_approve_min_match`, 50 bis 100, Vorgabe 100). Code: `core/auto_approval.py`, Job
`search.wish` in `jobs/pipeline.py`.

1. Ein Nutzer wünscht ein einzelnes Buch, der Wunsch wartet auf Freigabe. AudioARR sucht trotzdem
   sofort einmal danach (Vorabsuche; mit `undoable` erst nach 40 Sekunden, siehe
   [Rückgängig](#rückgängig-zurückziehen-wiederherstellen)). Der Wunsch bleibt dabei „Wartet auf
   Freigabe“, Admins können ihn wie immer freigeben oder ablehnen.
2. Gibt es ein Release, das mindestens so sicher das Buch ist wie eingestellt („Zuordnung“ in der
   Suche, [suche.md](suche.md#ist-es-das-buch-confidence-0-bis-1)) und das das Qualitätsprofil
   erlaubt, gibt AudioARR den Wunsch selbst frei und lädt dieses Release. Im Verlauf steht
   `wish.approved` mit Urheber `system`, „Automatisch freigegeben: Treffer zu 100 % sicher (ab
   100 %)“ und `data.automatic`. Der Nutzer bekommt die gewohnte Nachricht „freigegeben“. Ist
   das Buch in anderer Form schon in der Bibliothek, fragt AudioARR nach der Freigabe zuerst
   (`in_library`, [Rückfragen statt Ablehnen](#rückfragen-statt-ablehnen)) und lädt nichts:
   „Ja“ erfüllt den Wunsch mit dem Buch aus der Bibliothek, „Nein“ sucht neu.
3. Sonst wartet der Wunsch weiter auf einen Admin. Die Meldung nennt den besten Wert („Kein
   Treffer zu mindestens 100 % sicher (bester: 90 %)“, ohne Release-Namen). Bis zur Freigabe
   wird nicht erneut gesucht; nach der Freigabe sucht AudioARR wie gewohnt.

- 100 % heißt: Titel, Autor und Sprache stimmen genau (oder die ASIN). Ab 90 % gilt ein Treffer als
  sicher, nur so lädt die gewöhnliche Suche ohne Rückfrage. Darunter (bis 50 %) wird ein falsches
  Buch oder eine falsche Sprache wahrscheinlicher: Ein Treffer ohne Sprachangabe hat höchstens
  85 %, einer mit der Hälfte der Titelwörter 80 %, einer mit weiteren Wörtern im Titel 70 %. Unter 90 % geht der sicherere Treffer vor dem
  mit mehr Punkten, ein sicherer Treffer aber immer vor allen anderen.
- Nur einzelne Bücher. Serienwünsche warten immer, ebenso Sammel-Releases (die Vorabsuche fragt
  nicht extra danach). Upgrade-Wünsche gibt es für Nutzer nicht.
- Nur mit „Automatisch laden“ (`search.automatic`). Ist das aus, sucht die Vorabsuche nicht.
- Hat ein Admin die Person inzwischen etwas gefragt, gibt die Vorabsuche nicht frei, auch mit
  sicherem Treffer: Es entscheidet die Antwort ([Rückfragen statt Ablehnen](#rückfragen-statt-ablehnen)).
- Die Vorabsuche zählt wie jede automatische Suche für die Suchgrenze pro Stunde, den Abstand
  zwischen Suchen und eine Sperre von Prowlarr. Scheitert sie (Prowlarr nicht eingerichtet,
  gesperrt, Fehler), bleibt der Wunsch unverändert und wird später erneut versucht.
- Wünsche von der Merkliste und aus Listen (UP-20) werden ebenso vorab gesucht, und beim
  Einschalten auch alle schon wartenden Bücher, die noch nie gesucht wurden (`search.missing`,
  alle 30 Minuten, je Lauf höchstens die Hälfte der Suchgrenze).
- Gibt ein Admin den Wunsch während der Vorabsuche frei, gilt deren Ergebnis wie bei einer
  normalen Suche; lehnt er ab oder zieht der Nutzer ihn zurück, passiert nichts.
- Ein niedriges Verhältnis bei MyAnonamouse (UP-21) bevorzugt auch hier Freeleech und Usenet.

## Schnell freigeben (AP-181)

Für Admins und alle mit `manage_requests` (Freigeber), unter „Wünsche“ im Admin-Bereich:

- **Zähler:** In der Navigation steht neben „Wünsche“, wie viele Wünsche auf Freigabe warten
  (Bücher und Serien, nicht ihre Bände), ohne die, deren Rückfrage noch auf die Person wartet.
  Er folgt den Live-Ereignissen.
- **Mehrere auf einmal:** Wartende Wünsche in der Liste ankreuzen (das Kästchen im Kopf wählt
  alle wartenden), dann in der Leiste darüber „Freigeben (n)“ oder „Ablehnen“ mit einem
  gemeinsamen, optionalen Grund. Jeder Wunsch
  zählt für sich: Wartet einer nicht mehr, gehen die anderen trotzdem durch, die Seite nennt den
  Grund.
- **Eingriffe gesammelt erledigen:** Im Reiter „Eingriff nötig“ lässt sich nach dem Grund
  eingrenzen (Import angehalten, Download-Problem, Fehlgeschlagen). Dann alle oder einzelne
  Wünsche ankreuzen und „Erneut versuchen (n)“ oder „Abbrechen (n)“ wählen; Einzelheiten und
  was „Erneut versuchen“ je nach Wunsch tut in [oberflaeche.md](oberflaeche.md#wünsche-wishes)
  und in der Tabelle unten.
- **Liste mit Reitern:** Alle, Wartet auf Freigabe, Läuft, Eingriff nötig, In der Bibliothek,
  Abgelehnt, Abgebrochen, jeder mit seiner Zahl; dazu eine Person wählen oder in den Wünschen
  suchen ([oberflaeche.md](oberflaeche.md#wünsche-wishes)).
- **Vor der Freigabe ändern** auf der Seite des Wunschs: eine Ausgabe des Buchs festlegen oder
  wieder jede passende zulassen, das Qualitätsprofil wählen, oder über „Andere Sprache oder
  Ausgabe suchen“ das Buch tauschen, etwa gegen dasselbe Werk auf Englisch. Der Wunsch bleibt bei
  der Person, die ihn gestellt hat, und wartet weiter. Ist das neue Buch schon in der Bibliothek
  oder gewünscht, lehnt AudioARR ab (409). Bei einem Serienwunsch geht nur das Qualitätsprofil,
  es gilt auch für alle wartenden Bände. Im Verlauf steht `wish.changed` mit dem, was sich
  geändert hat.
- **Im Namen wünschen:** „Wünschen für“ über der Suche wählt eine Person, die sich schon einmal
  angemeldet hat. Neue Wünsche (Bücher und Serien) gehören dann ihr, zählen bei ihren Grenzen und
  in „Meine Hörbücher“, brauchen aber keine Freigabe und prüfen ihre Grenzen nicht: Wer im Namen
  wünscht, hat schon entschieden. Im Verlauf steht „im Namen von …“, Urheber ist, wer gewünscht
  hat.
- **Nachricht bei neuen Wünschen:** Über die Admin-Kanäle wie bisher (Kategorie „Braucht
  Aufmerksamkeit“, mit Link auf den Wunsch) und als Push an alle mit `manage_requests`, die das
  im Profil eingeschaltet haben
  ([benachrichtigungen.md](benachrichtigungen.md#nachrichten-pro-person-ap-192)).

## Grenzen pro Nutzer

Jede Anmeldung (lokaler Admin, Keycloak, Audiobookshelf, Proxy) legt eine Zeile in der Tabelle `users` an oder
frischt sie auf: Login, E-Mail aus Keycloak, Rolle und Zeitpunkt der letzten Anmeldung. Der
API-Key meldet sich nicht an und steht nicht darin.

| Wert | Vorgabe (Einstellungen → Wunsch-Portal) | Pro Nutzer (Liste „Nutzer“ darunter) |
| --- | --- | --- |
| Offene Wünsche | `portal.max_open_wishes`, 20 | `users.max_open_wishes` |
| Wünsche in 7 Tagen | `portal.max_wishes_per_week`, 10 | `users.max_wishes_per_week` |
| Bevorzugte Sprache | `general.default_language` (Einstellungen → Bibliothek → Wünsche) | `users.default_language` |
| Ausweichsprache | `general.fallback_language` (ebenda) | `users.fallback_language` (`none`: nie ausweichen; [wuensche.md](wuensche.md#ausweichsprache)) |
| Freigabe | `portal.require_approval` | Recht `auto_approve` erlauben: Wünsche starten sofort |

- Ein eigener Wert geht der Vorgabe vor. Leer (`null`) heißt Vorgabe, eine leere Vorgabe heißt
  keine Grenze.
- Gezählt werden Buchwünsche: Bei einer Serie zählt jeder Band, der Serienwunsch selbst nicht.
  Offen heißt jeder Status vor „In der Bibliothek“, auch „Wartet auf Freigabe“. In die 7 Tage
  zählen alle Wünsche dieser Zeit außer abgelehnten und zurückgezogenen.
- Wäre eine Grenze überschritten, legt AudioARR nichts an und antwortet mit 409 und
  `limit_reached: true`, zum Beispiel „Höchstens 20 offene Anfragen, du hast schon 20“. Eine
  Serie wird nicht teilweise gewünscht.
- Für Admins und den API-Key gelten keine Grenzen.
- `GET /users/me` sagt in `quota`, wie viele Bücher noch gehen: `remaining` (das Wenigste, was
  eine Grenze übrig lässt, nie unter 0; `null` ohne Grenze), `limited_by` (`week` oder `open`;
  lassen beide gleich viel übrig, `open`, weil dort nur eine erledigte Anfrage Platz macht) und
  `next_free_at` (nur wenn die 7 Tage nichts mehr übrig lassen: wann so viele Anfragen aus
  ihnen herausgefallen sind, dass wieder eine geht).
- Die Request-App sagt aus `quota` in einem Satz, wie viele Hörbücher jemand noch anfragen kann
  (`quotaSentence` in `lib/portal/quota.ts`): im Profil unter dem Namen, im Dialog „Ganze Serie
  anfragen“ und auf einem Hörbuch, wenn „Anfragen“ an einer Grenze scheitert (409 mit
  `limit_reached`, dann mit den neuesten Zahlen). Begrenzen die 7 Tage: „Du kannst diese Woche
  noch 6 Hörbücher anfragen.“, bei 0 „Du kannst diese Woche keine Hörbücher mehr anfragen. Ab
  Donnerstag, 27. November geht es wieder.“ (der Tag aus `next_free_at`). Begrenzen die offenen
  Anfragen: „Du kannst gerade noch 3 Hörbücher anfragen.“, bei 0 „Du kannst gerade keine
  Hörbücher mehr anfragen. Sobald eins deiner angefragten Hörbücher da ist, geht es weiter.“ Ohne
  Grenze (`remaining: null`) fehlt der Satz.

## Audiobookshelf-Konten (AP-173)

Niemand meldet sich über AudioARR bei Audiobookshelf an. AudioARR liest die Konten mit seinem
Admin-Token (`GET /api/users` von Audiobookshelf, Tokens darin werden verworfen) und merkt sich
pro Person die Id des passenden Kontos (`users.abs_user_id`). Empfehlungen aus dem Hörverlauf
(AP-175) brauchen diese Verknüpfung.

Welches Konto zu wem gehört, das sicherste zuerst:

1. Gleicher Benutzername, und Audiobookshelf kennt das Konto von einer OpenID-Anmeldung
   (`hasOpenIDLink`). Meldet sich Audiobookshelf über dasselbe Keycloak an, kommen beide Namen
   aus `preferred_username`.
2. Gleicher Benutzername. Lokale Konten legt in Audiobookshelf nur ein Admin an.
3. Gleiche E-Mail-Adresse, wenn genau ein Konto sie hat.

- Namen und Adressen vergleicht AudioARR ohne Groß- und Kleinschreibung. Erst bekommen alle das
  Konto mit ihrem Namen, die Adressen entscheiden nur unter den übrigen.
- Deaktivierte Konten werden nie verknüpft. Ein Konto gehört höchstens einer Person.
- Eine automatische Verknüpfung folgt den Konten: Wird ein Konto umbenannt, bleibt sie; ist es
  weg oder deaktiviert, geht sie.
- Von Hand (Liste „Nutzer“) lässt sich ein Konto wählen oder „Kein Konto“. Das bleibt, bis
  jemand wieder „Automatisch“ wählt. Ein Konto, das schon jemand anderem gehört, ist gesperrt.
- AudioARR gleicht beim Start und jede Stunde ab (Job `users.link_abs`), und sofort mit „Mit
  Audiobookshelf abgleichen“. Ist Audiobookshelf nicht eingerichtet, tut der Job nichts. Jede
  Änderung steht in der Historie (`user.abs_linked`).
- Die Anmeldung mit einem Audiobookshelf-Konto hängt nicht daran: Sie lässt weiterhin
  nur `root` und `admin` als Admins herein.
- Mit „Jede Person sieht nur ihre Bücher“ schränkt AudioARR die verknüpften Konten auf die
  Bücher ihrer Person ein ([bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)),
  aber nur bei sicheren Verknüpfungen: von Hand gewählt, mit dem Anmeldenamen der Person oder
  schon von AudioARR eingeschränkt. Ein Konto, das nur über die E-Mail-Adresse verknüpft ist,
  bleibt, wie es ist. „Kein Konto“ nimmt die Einschränkung wieder zurück.

## Merkliste und Serie folgen (AP-182)

- **„Für später merken“** steht auf jedem Hörbuch der Request-App, das man noch anfragen kann oder
  das jemand anderes angefragt hat (nicht mehr auf den Covern), für alle mit dem Recht `request`,
  und merkt nur (`request_on_release: false`, siehe „Merken ohne Automatik“ unten). Die Merkliste
  hat eine eigene Seite (`/app/watchlist`, im Profil unter „Mehr“ verlinkt; die gemerkten Bücher
  stehen auch unter „Gemerkt“ in „Meine Hörbücher“), mit
  Erscheinungsdatum und Stand („Noch nicht erschienen“, „Wird am Erscheinungstag angefragt“ nur bei
  Einträgen, die das tun, „Erschienen, jetzt anfragen“, „Angefragt“, „In der Bibliothek“).
- Ein Buch, das beim Merken angekündigt ist, fragt AudioARR am Erscheinungstag im Namen der Person
  an, wenn der Eintrag das will (`request_on_release`, so bei Bänden gefolgter Serien und bei
  Einträgen von vor „Für später merken“; Job `watchlist.check`, beim Start und jede Stunde). Ob die
  Anfrage auf eine Freigabe wartet, entscheiden ihre Rechte an diesem Tag (`auto_approve`); ihre
  Grenzen zählen ab da, eine erreichte Grenze hält die Anfrage aber nicht auf. Ohne das Recht
  `request` an diesem Tag fragt AudioARR nichts an.
- Ist das Buch dann schon gewünscht, folgt die Person dieser Anfrage („Benachrichtige mich“); ist
  es schon in der Bibliothek, bleibt es dabei.
- Ein Buch, das beim Merken schon erschienen ist, bleibt einfach gemerkt, bis die Person es
  anfragt.
- **Merken ohne Automatik** („Für später merken“): Mit `request_on_release: false` fragt der
  Erscheinungstag nichts an. Das Buch bleibt gemerkt und steht danach als erschienen auf der
  Liste, bis die Person es selbst anfragt. Ohne das Feld (`true`) bleibt es wie oben; Bände
  gefolgter Serien werden immer am Erscheinungstag angefragt. Merkt man ein Buch, das schon auf
  der Liste steht, bleibt sein Eintrag, wie er ist.
- **Serie folgen** (Seite einer Serie, Recht `request_series`): Bände, die ab dem Tag des
  Folgens erscheinen, kommen auf die Merkliste und werden am Erscheinungstag angefragt, auch
  einer, den die Person schon vorher nur gemerkt hatte. Die Überwachung (`monitor.check`, alle
  sechs Stunden) holt dafür die Bände gefolgter Serien bei Audible, ohne sie wie eine
  Überwachung durch Admins selbst zu wünschen. Wer nicht mehr folgt, verliert die noch nicht
  erschienenen Bände dieser Serie von der Merkliste; was schon vorher gemerkt war, bleibt nur
  gemerkt.
- **Ganze Serie anfragen mit neuen Bänden**: Ein Serienwunsch mit `follow: true` (Haken „Neue
  Bände automatisch anfragen“ auf der Serienseite und im Dialog auf dem Hörbuch,
  [entdecken.md](entdecken.md#ganze-serie-anfragen)) legt das Folgen im selben Schritt an, für
  die Person, der der Wunsch gehört (bei `requested_for` also für sie). Ohne Zeile in `users`
  (API-Key) antwortet die API mit 400 und legt nichts an. Der Serienwunsch wartet wie immer auf
  die Freigabe; ein Band, der später erscheint, ist ein eigener Buchwunsch in ihrem Namen, über
  den ihre Rechte an dem Tag entscheiden (`auto_approve`, sichere Treffer ohne Freigabe). Wird
  der Serienwunsch abgelehnt oder zurückgezogen, bleibt das Folgen bestehen, bis die Person es
  beendet.
- Nicht auf die Merkliste kommen Sammelbände („1-3“), weil sie Bände wiederholen, und Bände, die
  als andere Ausgabe schon in der Bibliothek stehen.
- Am Erscheinungstag steht `watchlist.released` in der Historie, mit `data.logins` und dem
  Ausgang (`requested`, `wished`, `owned`, `not_allowed`). Daraus wird die persönliche Nachricht
  „Merkliste“ ([benachrichtigungen.md](benachrichtigungen.md#nachrichten-pro-person-ap-192)).
- Höchstens 500 Bücher und 100 Serien pro Person. Tabellen `watchlist_items` und
  `series_follows` (Migration 0021, `request_on_release` seit 0038). Die Überwachung durch
  Admins (AP-035) bleibt, wie sie ist.

## API

Jede Route unter `/api/v1` ist nur für Admins, außer sie ist mit `@for_users` (jeder
Angemeldete, die Route prüft selbst) oder `@allow(Permission.X, …)` (wer eines der Rechte hat)
aus `api/roles.py` markiert. Für jeden Angemeldeten offen sind:

| Aufruf | Für Nutzer |
| --- | --- |
| `GET /auth/status`, `GET /auth/me` | mit `role`, `area` (`admin` oder `app`: welche Oberfläche), `role_id` und `permissions` |
| `GET /catalog/search`, `GET /catalog/series-search`, `GET /catalog/series/{asin}` | wie für Admins; `wish.mine` sagt, ob es die eigene Anfrage ist, `wish.asks_you`, ob dazu eine Frage wartet, `locked`, dass das Buch in der Bibliothek ist, das eigene Audiobookshelf-Konto es aber nicht zeigt; dann ist `library_url` `null` ([bibliothek.md](bibliothek.md#jede-person-sieht-nur-ihre-bücher)) |
| `POST /unlocks` | `{"book_id": n}`: ein Buch der Bibliothek für sich freischalten, damit das eigene Audiobookshelf-Konto es zeigt, solange jede Person nur ihre Bücher sieht; braucht `request`. 201 neu, 200 schon freigeschaltet, 404 unbekanntes Buch, 409 nicht in der Bibliothek, 400 für den API-Key. Antwort `{"book_id", "new", "library_url"}`, der Link öffnet das Buch, sobald der Tag da ist (meist nach Sekunden) |
| `GET /catalog/suggest?q=…` | „Meintest du …?“ für eine Suche ohne Treffer: `{"suggestion": "…"}` mit einem bekannten Titel, Autor oder Seriennamen aus dem Katalog, der der Suche ähnelt, sonst `null`. Erst wird die ganze Suche verglichen, dann jedes Wort ab vier Buchstaben (`core/suggestions.py`); es fragt weder Audible noch ein Sprachmodell |
| `GET /wishes`, `GET /wishes/{id}` | nur eigene Wünsche (auch die Bände eigener Serienwünsche), fremde antworten 404; mit `view_requests` oder `manage_requests` alle. Mit `progress` (Stufe, Prozent, Restzeit, Link; bei fremden Anfragen ohne Link, solange das eigene Audiobookshelf-Konto das Buch nicht zeigt) und `question` (offene oder noch änderbare Rückfrage); `status_message` nur beim Warten auf Freigabe und mit dem Grund einer Ablehnung, weil die Meldung sonst Release-Namen enthalten kann |
| `GET /wishes/mine` | `{"open": n, "fresh": n, "questions": n}`: eigene Wünsche (Bücher und Serien, nicht deren Bände), an denen noch gearbeitet wird, die seit dem letzten Nachsehen angekommen sind und deren Rückfrage wartet ([Zahlen für die Request-App](#zahlen-für-die-request-app)); für die Zahlen neben „Meine Anfragen“. Auch Admins zählen hier nur, was sie selbst gewünscht haben |
| `POST /wishes/mine/seen` | die eigenen Anfragen angesehen: `fresh` beginnt bei 0 (204; 400 für den API-Key) |
| `POST /wishes` | braucht `request` (Serien `request_series`), `quality_profile_id` und `monitor` brauchen `request_advanced` (sonst 403); wartet auf Freigabe ohne `auto_approve`. Bei Serien folgt die Person mit `follow: true` zugleich der Serie. Mit `undoable: true` warten die erste Suche, die Nachrichten und der Tag für Bände, die die Serienanfrage freigeschaltet hat, 40 Sekunden, damit „Rückgängig“ vorher kommt |
| `DELETE /wishes/{id}` | nur eigene, nur solange nichts geladen wird (sonst 409); mit `manage_requests` jeden |
| `POST /wishes/{id}/undo`, `POST /wishes/{id}/restore` | die eigene Anfrage gleich nach dem Anfragen zurücknehmen (204) oder das eigene Zurückziehen zurücknehmen (Antwort: die Anfrage), 30 Sekunden lang, sonst 409; fremde antworten 404 wie bei `GET` ([Rückgängig, Zurückziehen, Wiederherstellen](#rückgängig-zurückziehen-wiederherstellen)) |
| `GET /users/me`, `PATCH /users/me` | Rolle, Rechte, Anzeigename und Bild, ob Wünsche eine Freigabe brauchen, Grenzen, was davon verbraucht ist und was noch geht (`quota`), verknüpftes Audiobookshelf-Konto. Dazu die Sprachen für Hörbücher: `default_language` und `fallback_language` sagen, was gilt (`null` bei der Ausweichsprache: keine), `own_language` und `own_fallback_language` die eigene Wahl (`null`: allgemeine Einstellung). `PATCH` nimmt `default_language` und `fallback_language` (`none`, `de`, `en`); nur was mitgeschickt wird, ändert sich, `null` gibt an die allgemeine Einstellung zurück. Dazu, was am Konto bleibt statt im Browser ([einfuehrung.md](einfuehrung.md#am-konto-gemerkt)): `theme` (`system`, `light`, `dark`) und `locale` (`de`, `en`), `null`: nie gewählt, und `seen`, die gesehenen Teile der Einführung (`intro`, `tour_admin`, `tip_news`, `tip_ask`, `tip_mine`); `PATCH` fügt `seen` hinzu und nimmt nichts weg |
| `GET/PUT /me/notifications`, `POST /me/push-subscriptions`, `POST /me/push-subscriptions/remove`, `DELETE /me/push-subscriptions/{id}`, `POST /me/push-subscriptions/test` | nur die eigenen Nachrichten und Geräte ([benachrichtigungen.md](benachrichtigungen.md#nachrichten-pro-person-ap-192)) |
| `GET /me/recap`, `POST /me/recap/seen`, `POST /me/recap/offers/{book_id}/dismiss` | der eigene Rückblick „Seit deinem letzten Besuch“, gesehen bis `until`, „Nein, danke“ zu einem neuen Band; 400 für den API-Key ([Rückblick](#rückblick-seit-deinem-letzten-besuch)) |
| `POST /reports`, `GET /reports`, `GET /reports/counts`, `GET /reports/{id}`, `POST /reports/{id}/messages`, `/resolve`, `/reopen` | Melden mit `report_issues`, sonst nur die eigenen Meldungen; alle Meldungen und „neu suchen“ mit `manage_issues` ([meldungen.md](meldungen.md)). `library_url` fehlt, solange das eigene Audiobookshelf-Konto das Buch nicht zeigt |
| `PUT /wishes/{id}/notify` | „Benachrichtige mich“, nur an Wünschen, die die Person sehen darf |
| `GET /watchlist`, `GET /watchlist/keys`, `DELETE /watchlist/{id}` | nur die eigene Merkliste; `keys` nennt gemerkte Ausgaben und gefolgte Serien nach ASIN für die Knöpfe |
| `POST /watchlist` | `{"edition_asin": "…"}` merken, braucht `request`; 409, wenn das Buch in der Bibliothek ist. `"request_on_release": false` merkt nur, ohne Anfrage am Erscheinungstag |
| `GET /watchlist/series`, `POST /watchlist/series`, `DELETE /watchlist/series/{id}` | gefolgte Serien; `POST` mit `{"series_asin": "…"}` braucht `request_series` |
| `GET /gaps` | Serien der Bibliothek, denen Bände fehlen, für die Seite „Lücken“ ([bibliothek.md](bibliothek.md#die-seite-lücken)); der Stand eines Wunschs steht wie bei der Suche dabei, auch wenn ihn jemand anderes angelegt hat |
| `GET /questions` | Rückfragen zu eigenen Anfragen (auch zu Bänden eigener Serien), neueste zuerst. `state=open` (Vorgabe: nur die noch gültigen), `answered` oder `all`, `wish_id` grenzt auf eine Anfrage und ihre Bände ein. Mit `view_requests` oder `manage_requests` die aller, außer mit `mine=true`. Felder: `reason`, `state`, `asked_by` (`admin` oder `audioarr`, nie ein Name; `asked_by_login` nur mit `manage_requests`), `text` (eigene Worte, `null`: die App formuliert aus `reason` und `params`), `params`, `title`, `book`, `offer`, `offer_edition`, `answer`, `answer_text`, `asked_at`, `answered_at`, `reminded`, `undo_until`, `can_change`, `request_id` (die Anfrage, bei einem Band die Serie) |
| `GET /questions/{id}` | eine eigene Rückfrage, fremde antworten 404 |
| `POST /questions/{id}/answer`, `PUT /questions/{id}/answer`, `DELETE /questions/{id}/answer` | antworten (`{"answer": "yes" \| "no", "text": "…"}`), Antwort ändern, zurücknehmen; nur wer angefragt hat (sonst 403). Antwort `{"question", "wish"}` mit der Anfrage danach. 409, wenn die Frage nicht mehr offen ist oder sich die Antwort nicht mehr ändern lässt, 422 ohne Text bei „Antworten“ |
| `GET /events` | Live-Ereignisse nur zu eigenen Wünschen, nur Nummer, Zeit, Art und Wunsch ([oberflaeche.md](oberflaeche.md#live-aktualisierung)) |

Mit einem Recht (Admins immer):

| Aufruf | Recht | Zweck |
| --- | --- | --- |
| `POST /wishes/{id}/approve` | `manage_requests` | freigeben, Suche starten. 409, wenn der Wunsch nicht wartet oder ein Band einer Serie ist (`wish_id` nennt dann die Serie) |
| `POST /wishes/{id}/reject` | `manage_requests` | ablehnen, optional `{"reason": "…"}` (höchstens 500 Zeichen); wer angefragt hat, bekommt „Geht gerade nicht“ mit dem Grund |
| `POST /questions` | `manage_requests` | nachfragen: `{"wish_id", "reason", "text", "offer_book_id", "offer_edition_id"}` oder statt der Ausgabe `offer_edition_asin` aus der Katalogsuche (etwa die Sammlung), nur die Gründe der Admins. 409, wenn der Wunsch nicht wartet oder schon eine Frage offen ist, 422 bei fehlendem Angebot oder Text |
| `POST /questions/bulk` | `manage_requests` | mehrere: `{"ids": [...], "reason": "own_question" \| "not_possible", "text": "…"}`, Antwort `{"done", "failed"}` |
| `PATCH /questions/{id}` | `manage_requests` | Worte einer offenen Frage ändern, `{"text": null}` lässt die App formulieren |
| `DELETE /questions/{id}` | `manage_requests` | offene Frage zurückziehen |
| `GET /wishes?cause=import\|download\|failed` | angemeldet | nur Wünsche, die aus diesem Grund einen Eingriff brauchen (`core/attention.py`, dieselbe Einordnung wie beim Agenten), zusammen mit `status`, `requested_by` und `q` |
| `POST /wishes/{id}/retry` | `manage_requests` | fehlgeschlagenen oder abgebrochenen Wunsch neu suchen |
| `POST /wishes/approve` | `manage_requests` | mehrere freigeben: `{"ids": [1, 2]}` (bis 200). Antwort `{"done": [...], "failed": [{"wish_id", "message"}]}` |
| `POST /wishes/reject` | `manage_requests` | mehrere ablehnen: `{"ids": [...], "reason": "…"}`, Antwort wie oben |
| `POST /wishes/retry` | `manage_requests` | mehrere erneut versuchen: `{"ids": [...]}` (bis 200), Antwort wie bei `approve`. Fehlgeschlagene und abgebrochene Buchwünsche werden geöffnet und gesucht; ein angehaltener oder fehlgeschlagener Import läuft erneut (nur Admins, nur wenn „Erneut ausführen“ passt, nicht bei „Trotzdem importieren“ oder Ordnerwahl). Alles andere steht in `failed`: Serien (die Bände einzeln), Downloads mit Eingriff, Wünsche, die nichts erneut zu versuchen haben |
| `POST /wishes/cancel` | `manage_requests` | mehrere abbrechen: `{"ids": [...], "confirm": true}`, ohne `confirm` 422. Nur offene Wünsche; wartende (freigeben oder absagen, damit die Person Bescheid weiß) und nicht offene stehen in `failed`. Laufende Downloads bleiben im Client |
| `GET /wishes/causes` | `view_requests`, `manage_requests` | wie viele Wünsche (Bücher und Serien) aus welchem Grund einen Eingriff brauchen: `{"by_cause": {"import": 2, "download": 1, "failed": 1}}`, mit `requested_by` und `q` wie die Liste |
| `PATCH /wishes/{id}` | `manage_requests` | vor der Freigabe ändern, nur die geschickten Felder: `edition_id` (Ausgabe des Buchs, `null` = jede), `edition_asin` mit optional `pin_edition` (anderes Buch aus der Katalogsuche), `quality_profile_id` (`null` = Standard), `wanted_version` und `wanted_narrator` (`null` = keine Vorgabe, [wuensche.md](wuensche.md#vorgaben-zur-anfrage)). 409, wenn der Wunsch nicht wartet oder das andere Buch vorhanden oder gewünscht ist |
| `GET /wishes/{id}/choices` | `manage_requests` | Ausgaben des Buchs und Qualitätsprofile für das Ändern |
| `POST /wishes` mit `requested_for` | `manage_requests` | im Namen einer Person, die sich schon angemeldet hat (sonst 422); ohne Freigabe |
| `GET /wishes/summary` | `view_requests` oder `manage_requests` | `{"awaiting_approval": n, "asked": n, "answered": n, "to_decide": n}` für die Navigation ([Rückfragen](#rückfragen-statt-ablehnen)) |
| `GET /wishes?requested_by=<login>` | `view_requests` oder `manage_requests` | Wünsche eines Nutzers |
| `GET /wishes/counts` | `view_requests` oder `manage_requests` | `{"total": n, "by_status": {…}}`: Wünsche je Stand (Bücher und Serien, nicht ihre Bände), mit `requested_by` und `q` eingegrenzt wie die Liste |
| `GET /users` | `manage_users` oder `manage_requests` | alle, die sich schon angemeldet haben, mit Rolle, eigenen Werten, Rechten, geltenden Grenzen und Verbrauch |
| `PATCH /users/{id}` | `manage_users` | eigene Werte setzen: `max_open_wishes`, `max_wishes_per_week` (1 bis 10 000, `null` = Vorgabe), `default_language` und `fallback_language` (`null` = Vorgabe), `permission_overrides` (ersetzt alle, `admin` geht nicht), `skip_approval` (ältere Form von `auto_approve`) |
| `GET /users/abs-accounts` | `manage_users` | Konten in Audiobookshelf mit `linked_login`, ohne Tokens. 409: nicht eingerichtet, 502: keine Antwort |
| `POST /users/abs-link` | `manage_users` | jetzt abgleichen, Antwort `{"linked": [...], "unlinked": [...], "accounts": n}` |
| `PUT /users/{id}/abs-link` | `manage_users` | von Hand: `{"abs_user_id": "…"}` oder `{"abs_user_id": null}` (kein Konto), `{"automatic": true}` zurück zu den Regeln. 409, wenn das Konto schon jemandem gehört, 422 für ein unbekanntes |

Nur für Admins: `GET /roles` (Rollen, Zuordnung, Standardrolle, alle Rechte) und `PUT /roles`
(alles auf einmal ersetzen, 422 bei Widersprüchen wie einer fehlenden eingebauten Rolle).

`/api/docs` und `/api/openapi.json` sind für Nutzer ebenfalls gesperrt. Ein Test ruft jede Route
als Nutzer mit der Rolle `user` auf und vergleicht mit der Liste oben
(`tests/portal/test_portal_api.py`); Rollen und Rechte prüft `tests/portal/test_roles_api.py`. Wer eine
Route für Nutzer öffnet, ergänzt dort die Liste und prüft, dass die Route nur Eigenes zeigt.
`GET /events` steht nicht in OpenAPI, weil der Datenstrom nicht endet; ihn prüft
`tests/portal/test_live_events_route.py`.

## Oberfläche

Siehe [oberflaeche.md](oberflaeche.md#request-app-nutzer): Nutzer sehen nur die Request-App
unter `/app`, Admins im Admin-Bereich zusätzlich den Reiter „Wartet auf Freigabe“, die Seite
„Nutzer“ und unter Einstellungen die Rollen. Freigeber sehen im Admin-Bereich nur die Wünsche.

Die Request-App ist dunkel, solange jemand nichts anderes wählt, und sagt den Stand jeder Anfrage in
Worten statt in Zeichen ([oberflaeche.md](oberflaeche.md#aussehen-der-request-app)). Ein Hörbuch
öffnet sich am Handy als Blatt über der Ansicht, ab 900 px als Seite; angefragt wird nur dort
([oberflaeche.md](oberflaeche.md#ein-hörbuch), [In der Request-App](#in-der-request-app)). Was
seit dem letzten Besuch geschah, zeigen Kreise auf „Entdecken“ und eine Geschichte darüber
([Rückblick in der Request-App](#rückblick-in-der-request-app)). Wer die Request-App
zum ersten Mal öffnet, bekommt zwei Karten zum Einrichten und zu den vier Schritten bis zum
Hörbuch, danach drei Tipps je einmal an der Stelle, an der man sie braucht
([einfuehrung.md](einfuehrung.md#request-app)); „So funktioniert AudioARR“ im Profil zeigt die
Schritte wieder.

## Bücherregal

Die Startseite der Request-App gibt es in zwei Ansichten. **Klassisch** ist die Vorgabe. Das
**Bücherregal** wählt jede Person für sich, über den Regal-Knopf oben auf der Startseite oder im
Profil unter Aussehen → Ansicht der Startseite. Die Wahl gehört zum Konto (`users.portal_view`) und
gilt auf allen Geräten.

- Treffer stehen als Bücher im Regal, wahlweise als Liste. So viele, wie Platz haben, zeigen ihr
  Cover: am Handy eines, am Rechner zwei, am breiten Monitor mehr, bei wenigen Treffern alle. Die
  anderen stehen mit dem Rücken nach vorn, in der Farbe ihres Covers und mit einem kleinen Bild
  davon. Je länger das Buch, desto dicker der Rücken. Den besten Treffer nennt ein Schild am Brett.
- Ein Tippen auf einen Rücken dreht das Buch mit dem Cover nach vorn, ein Nachbar dreht sich dafür
  zurück. Unter der Maus schaut das Cover schon ein Stück hervor.
- Die Cover kommen aus dem Katalog von Audible. E-Books haben ihr eigenes im Hochformat
  ([ebooks.md](ebooks.md#cover)); solange keines da ist, sitzt das quadratische auf einem Umschlag mit
  der Aufschrift „E-Book“. Ohne Cover stehen Titel und Autor auf einem einfarbigen Buch.
- Das angetippte Buch liegt auf einer Karte darunter: **Anfragen** oder **In den Korb**.
- Der **Korb** sammelt mehrere Bücher und fragt sie auf einmal an. Er bleibt auf dem Gerät
  gespeichert, je Person. Was nicht angefragt werden kann (zum Beispiel wegen der Grenze), bleibt
  mit dem Grund darin.
- **Unterwegs** zeigt die eigenen Downloads mit den vier Schritten Angefragt, Wird geladen, Wird
  eingeräumt, Im Regal.
- Sind [E-Books](ebooks.md) eingeschaltet, wechselt ein Schalter im Suchfeld zwischen Hörbüchern
  und E-Books. Ein fertiges E-Book hat den Knopf **In Audiobookshelf lesen**.

Die Farbe eines Rückens liest der Browser aus dem Cover (`lib/shelf/paint.ts`): die Farbe, die den
größten Teil des Bildes füllt, auch Weiß und Schwarz. Der linke Rand zählt doppelt, weil dort der
Rücken anschließt. Die Schrift darauf ist hell oder dunkel, mit mindestens 4,5:1 Kontrast. Erlaubt der
Server des Bildes das Auslesen nicht ([entdecken.md](entdecken.md)), bekommt der Rücken eine der acht
festen Farben.

Das Bücherregal hat eigene, dunkle Farben. Hell, dunkel und Farbthema gelten für die klassische
Ansicht. Die Bewegungen entfallen, wenn das Gerät „weniger Bewegung“ verlangt.

## Benachrichtigung an Wünschende

Mit „Wünschende per E-Mail benachrichtigen“ unter Einstellungen → Benachrichtigungen → E-Mail
bekommen Portal-Nutzer eine Mail bei Freigabe, Ablehnung (mit Grund) und wenn das Buch in
Audiobookshelf ist, an die Adresse aus Keycloak ([benachrichtigungen.md](benachrichtigungen.md#nachrichten-an-wünschende)).
Seit AP-192 wählt jede Person selbst Anlässe, Weg (Push, E-Mail oder beides) und Sprache, und
schaltet an jeder Anfrage die Nachrichten dazu („Nachricht, wenn es bereit ist“, im Admin-Bereich
„Benachrichtige mich“, [benachrichtigungen.md](benachrichtigungen.md#nachrichten-pro-person-ap-192)).

## Noch offen

- Für einen einzelnen Nutzer „keine Grenze“, wenn die Vorgabe eine hat: Bisher bleibt dafür nur
  ein hoher eigener Wert (bis 10 000).
