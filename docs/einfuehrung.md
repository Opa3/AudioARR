# Einführung für neue Nutzer

Die Request-App erklärt sich mit zwei Karten beim ersten Besuch, einer Hilfe „So funktioniert
AudioARR“ und drei kleinen Tipps, die je einmal dort erscheinen, wo man sie zum ersten Mal
braucht. Der Admin-Bereich hat weiter seine geführte Einführung: Die Oberfläche tritt zurück,
ein Teil der Seite bleibt hell, daneben steht in zwei, drei Sätzen, wozu er da ist. Alles gibt
es auf Deutsch und Englisch.

Code: `frontend/src/lib/tour/`. Request-App: `intro.svelte.ts` (wann die Karten kommen, Verlauf),
`Intro.svelte` (die Karten), `tips.svelte.ts` (Tipps, „gesehen“, Lage) und `Tip.svelte` (die
schwebenden Tipps im Rahmen der App); der Tipp unter „Anfragen“ steht in `lib/book/BookView.svelte`.
Admin-Bereich: `steps.ts` (Schritte), `Tour.svelte` (Darstellung), `place.ts` (Lage der Karte),
`tour.svelte.ts` (Zustand) und `SetupLook.svelte` (Auswahl beim Willkommen). Texte in
`lib/i18n/messages/tour.{de,en}.ts`. Was die Person gewählt und gesehen hat, liegt an ihrem
Konto (`lib/account/`, siehe [Am Konto gemerkt](#am-konto-gemerkt)).

## Request-App

### Wann sie erscheint

- **Von selbst, einmal:** auf „Entdecken“ (`/app`), sobald die Seite dahinter steht: ihre
  Schriften und die ersten drei Cover ihrer Reihen, höchstens 2,5 Sekunden nach dem Laden. Auf
  jeder anderen Seite nicht: Wer über einen Link aus einer Nachricht kommt, soll erst sehen,
  weswegen er gekommen ist. Ist bis dahin ein Hörbuch oder die Geschichte „Seit deinem letzten
  Besuch“ offen, wartet sie auf den nächsten Besuch von „Entdecken“.
- **Als Hilfe, jederzeit:** „So funktioniert AudioARR“ im Profil unter „Hilfe“ und ab 900 px
  unten in der Seitenleiste. Die Hilfe ist nur die zweite Karte, mit einem X.
- Die Karten liegen im Verlauf des Browsers ohne eigene Adresse (`page.state.intro`, wie das
  Blatt eines Hörbuchs und die Geschichte). „Zurück“ des Browsers schließt sie, ebenso `Esc`,
  „Los geht’s“ am Ende, in der Hilfe „Fertig“ und das X, ab 900 px auch ein Klick neben die Karte
  der Hilfe. Danach steht der Fokus wieder auf dem Knopf, der die Hilfe geöffnet hat, sonst auf
  der Überschrift der Seite.

Gemerkt wird der erste Besuch am Konto ([Am Konto gemerkt](#am-konto-gemerkt)): Die Karten
kommen einmal pro Person, nicht einmal pro Browser. Sie zählen als gesehen, sobald sie
erscheinen, egal wie sie schließen. Wer den früheren Rundgang gesehen hat, bekommt die Karten
nicht mehr von selbst. Die Karten warten, bis das Konto gesagt hat, ob die Person sie kennt
(höchstens so lange wie die Seite dahinter).

### Einrichten

Die erste Karte heißt „Willkommen bei AudioARR.“ Über ihr fächern sich die ersten drei Cover der
Reihen von „Entdecken“ auf (zur Zierde, Bildschirmleser hören sie nicht); zeigt die Seite keine,
fehlt der Fächer, und ein Bild, das nicht lädt, fehlt darin. Darunter zwei Fragen und leise die Sprache der App. Jede Wahl gilt sofort, ohne
„Speichern“, und lässt sich später im Profil ändern. Wer mit `Esc` schließt, behält, was bis dahin
gewählt ist.

| Frage | Auswahl | Gespeichert |
| --- | --- | --- |
| Wie soll AudioARR aussehen? | Dunkel, Hell, Wie mein Gerät | am Konto (`users.theme`) |
| In welcher Sprache hörst du? | Deutsch, sonst Englisch; Nur Deutsch; Englisch, sonst Deutsch (wie im Profil, „Nur Englisch“ nur, wenn es gerade gilt) | am Konto (`users.default_language`, `users.fallback_language`) |
| Sprache der App | Deutsch, English | am Konto (`users.locale`) |

- Die erste Sprache ist die, mit der „Entdecken“ und die Suche beginnen. Die zweite gilt für
  die eigenen Wünsche: Findet AudioARR ein angefragtes Hörbuch in der ersten Sprache nicht, nimmt
  es die Ausgabe in der zweiten ([wuensche.md](wuensche.md#ausweichsprache)). Vorausgewählt ist,
  was bisher gilt: die eigene Wahl, sonst die allgemeine Einstellung.
- Wer nichts anfragen darf (ohne das Recht `request`), hat keine Wünsche, die ausweichen
  könnten, und wählt nur Deutsch oder Englisch.
- Schlägt das Speichern fehl, steht das unter der Auswahl, und die Karte zeigt wieder den
  alten Stand. Wer schnell hintereinander wählt, behält die letzte Wahl.

### In vier Schritten zum Hörbuch

Die zweite Karte, und allein die Hilfe:

| Schritt | Text |
| --- | --- |
| Du fragst an | Such dir ein Hörbuch aus und drück auf „Anfragen“. |
| Ein Admin gibt frei | Das geht meist noch am selben Tag. (Wessen Anfragen niemand freigeben muss, liest hier denselben Satz wie im Hörbuch.) |
| AudioARR besorgt es | Du musst nichts tun. |
| Du hörst es | Du bekommst eine Nachricht und hörst in der App Audiobookshelf. |

Wer nichts anfragen darf, bekommt beim ersten Besuch nur die erste Karte; die Hilfe zeigt die
Schritte allen.

### Bedienung

- Am Handy füllen die Karten den Bildschirm, oben das Zeichen. Ab 900 px steht eine Karte von
  560 px in der Mitte, die Seite dahinter dunkelt ab. Beides ist ein Dialog (`aria-modal`), die
  Seite dahinter nimmt weder Klicks noch Tasten an.
- „Weiter“ und „Zurück“ blättern; die Punkte unten zeigen, wo man ist (Bildschirmleser hören
  stattdessen die Überschrift). Die Überschrift jeder Karte bekommt den Fokus. Ein Doppelklick
  blättert nur einmal.
- Bewegung: Die nächste Karte steigt in 360 ms auf, nach „Zurück“ fächern sich die Cover in
  600 ms wieder auf, die Punkte wandern in 240 ms. Beim Öffnen bewegt sich nichts, mit weniger
  Bewegung nie etwas ([oberflaeche.md](oberflaeche.md#bewegung)).

### Tipps

Drei Tipps, jeder einmal je Konto. Ein Tipp zählt als gesehen, sobald er erscheint, und
erscheint erst, wenn das Konto gesagt hat, was die Person schon kennt. Er steht in Papierfarbe mit „Verstanden“, erscheint
ohne Bewegung und nie über einem Hörbuch, der Geschichte oder den Karten der Einführung.

| Tipp | Wo | Wann |
| --- | --- | --- |
| Neu seit deinem letzten Besuch | am ersten Kreis von „Seit deinem letzten Besuch“ | 900 ms, nachdem „Entdecken“ die Kreise zeigt; nicht im selben Laden der Seite wie die Karten des ersten Besuchs |
| Hier anfragen | im Hörbuch unter „Anfragen“, als Hinweis in der Seite | im ersten Hörbuch, das man anfragen kann und das noch keinen Stand hat |
| Hier liegt es jetzt | am Tab „Meine Hörbücher“ (unten in der Leiste, ab 900 px in der Seitenleiste) | nachdem das Cover der ersten Anfrage dort gelandet ist: ab 900 px 300 ms danach, am Handy 300 ms, nachdem der Toast mit „Rückgängig“ gegangen ist |

- Der Text am Kreis sagt, wie man ihn öffnet und weiterblättert, so wie die Geschichte es
  annimmt: „Tippe“ oder „Klicke auf ein Bild.“, „Die Neuigkeiten laufen dann von selbst weiter.“
  (fehlt mit weniger Bewegung, weil sie dann warten) und je nach Gerät „Rechts tippen: weiter,
  links tippen: zurück.“, „Mit den Pfeilen kannst du blättern.“ oder ein Satz für die Maus.
- Unter „Anfragen“: „Aus Versehen angefragt? Du kannst es danach 6 Sekunden lang rückgängig
  machen.“ „Verstanden“ nimmt den Hinweis weg und gibt den Fokus an „Anfragen“; „Anfragen“ nimmt
  ihn ebenfalls weg.
- Am Tab: „In „Meine Hörbücher“ siehst du, wie weit deine Anfragen sind.“ „Rückgängig“ nimmt
  diesen Tipp zurück, ob er schon steht oder noch kommt. Ist gerade etwas über der Seite offen,
  versucht es die nächste Landung wieder.
- Ein schwebender Tipp geht mit „Verstanden“, einem Klick woanders hin, `Esc`, jedem Scrollen,
  einer neuen Fenstergröße, Tippen in ein Feld, einer anderen Seite und mit allem, was sich über
  die Seite legt. Solange er steht, beschreibt er den Teil, auf den er zeigt
  (`aria-describedby`), und Bildschirmleser hören ihn einmal.
- Lage (`placeTip`): unter einem Teil in der oberen Hälfte des Bildschirms, über einem Teil in
  der unteren, rechts neben einem Teil der Seitenleiste; der Pfeil zeigt auf die Mitte des Teils.
  Er hält 12 px Abstand zum Rand und legt sich ab 900 px nie über die Seitenleiste.

Die Einführung folgt dem Prototyp. Darüber hinaus gewählt:

- Die erste Karte hat zusätzlich die Sprache der App, leise wie im Profil, damit bleibt, was das
  Einrichten schon konnte.
- Wer nichts anfragen darf, bekommt beim ersten Besuch nur die erste Karte, weil die zweite vom
  Anfragen erzählt.
- Schritt 2 sagt dasselbe wie die Schritte in jedem Hörbuch: ohne Freigabe den Satz dafür.
- Die Karten zählen als gesehen, sobald sie erscheinen, und behalten den Schlüssel des früheren
  Rundgangs. Die Tipps werden wie sie am Konto gemerkt.
- Ein Klick neben die Karte schließt nur die Hilfe; beim ersten Besuch soll ein Klick daneben
  das Einrichten nicht beenden.
- Die Cover des Fächers sind die der Seite dahinter. Dafür wartet der erste Besuch bis zu
  2,5 Sekunden, bis drei da sind.

## Am Konto gemerkt

Die Einführung kam früher nach jedem Löschen der Browserdaten, in jedem neuen Browser und auf
jedem Gerät wieder, weil „gesehen“ nur im Browser lag (`localStorage`). Jetzt liegt es am Konto
(`lib/account/account.svelte.ts`): `users.seen_hints` (welche Teile die Person kennt: `intro`,
`tour_admin`, `tip_news`, `tip_ask`, `tip_mine`), dazu `users.theme` und `users.locale` (Design und
Sprache der App), Migration 0040, und `users.palette` (das Farbthema, Migration 0041,
[oberflaeche.md](oberflaeche.md#farbthemen)). Die Hörbuch-Sprachen lagen schon am Konto (`PATCH /users/me`).

- Nach jeder Anmeldung liest die App das Konto einmal (`GET /users/me`: `seen`, `theme`,
  `palette`, `locale`). Was das Konto hat, gilt und wird im Browser mitgemerkt (`localStorage`, die
  Schlüssel von früher: `audioarr.tour.app.<Login>`, `audioarr.tour.admin.<Login>`,
  `audioarr.tip.<news|ask|mine>.<Login>`, `audioarr.theme`, `audioarr.palette`, `audioarr.locale`), damit die Seite
  nicht aufblitzt und nichts verloren geht, wenn das Konto nicht antwortet.
- Was nur dieser Browser weiß (die Einführung wurde vor dieser Änderung gesehen, oder das Design
  auf der Anmeldeseite gewählt), geht beim ersten Besuch ans Konto. Wer die Einführung schon
  kannte, bekommt sie danach nicht noch einmal.
- Jede Wahl und jedes „gesehen“ geht sofort an `PATCH /users/me` (`theme`, `palette`, `locale`; `seen` fügt
  hinzu und nimmt nie etwas weg). Eine Wahl, die die Person trifft, bevor die Antwort des Kontos
  da ist, bleibt.
- Antwortet das Konto nicht (kein Netz, ein Zugang ohne Konto wie der API-Key), gilt der Browser
  allein, wie früher. Ein Browser, der nichts speichern darf (privates Fenster), und ein Konto,
  das nicht antwortet, zeigen die Karten bei jedem Laden von „Entdecken“.
- Ansehen lässt sich die Einführung jederzeit: „So funktioniert AudioARR“ im Profil und
  „Einführung“ im Menü des Kontos zeigen sie, ohne etwas am Konto zu ändern.

## Admin-Bereich

### Wann sie erscheint

- **Von selbst, einmal:** auf der Seite, auf der man nach der Anmeldung landet (Übersicht, für
  Freigeber die Wünsche, mit `manage_users` allein die Nutzer).
- **Jederzeit von Hand:** mit „Einführung“ im Menü des Kontos (unten in der Seitenleiste, am
  Handy oben rechts).
- Beenden mit „Überspringen“, dem Kreuz, `Esc` oder „Fertig“ am Ende. Danach bietet sie sich
  nicht mehr an.

Gemerkt wird das am Konto ([Am Konto gemerkt](#am-konto-gemerkt)), nicht im Browser: Auf einem
zweiten Gerät erscheint sie nicht noch einmal.

### Willkommen

Die erste Karte zeigt nicht auf die Seite, sie fragt die **Sprache der App** (Deutsch, English)
und das **Design** (System, Hell, Dunkel). Beides gilt sofort, bleibt am Konto und lässt sich im
Menü des Kontos ändern. Wer die
Einführung überspringt, behält, was bis dahin gewählt ist.

### Die Schritte

Willkommen, Übersicht („Wartet auf dich“), Verbindungen (Reiter der Einstellungen), Bibliothek
(Ansichten), Bibliothek prüfen (Links im Kasten „Bestand“), Wünsche, Aktivität, Nutzer, System,
„Außerdem“ (Meldungen, Listen, Kalender, Statistik), Request-App, Schluss. Rollen ohne
Admin-Rechte sehen nur die Schritte zu den Seiten, die sie öffnen dürfen
([portal.md](portal.md#rollen-und-rechte)): Freigeber also Willkommen, Wünsche, Request-App und
Schluss.

### Bedienung

- `→` oder Enter auf „Weiter“ geht vor, `←` zurück, `Esc` beendet. Steht der Fokus auf der
  Auswahl beim Willkommen, tun die Pfeiltasten nichts, damit man die Karte nicht aus Versehen
  verlässt.
- Solange die Einführung zeigt, bekommt die Seite dahinter weder Klicks noch Tasten. Die
  Tastenkürzel einer Seite (etwa beim Swipen) lösen also nichts aus.
- Fehlt der Teil, auf den ein Schritt zeigt (leere Bibliothek, Seite lädt noch, kein Recht),
  nimmt der Schritt nach gut einer Sekunde seinen Ersatz (meist den Eintrag in der Navigation)
  und sonst die Mitte des Bildschirms. Stecken bleibt die Einführung nie.

### Einen Schritt ändern oder ergänzen

1. In der Seite den Teil mit `data-tour="name"` markieren. Mehrere Elemente dürfen denselben
   Namen tragen (die Navigation gibt es für breite und schmale Bildschirme): Das erste
   sichtbare zählt.
2. In `steps.ts` den Schritt eintragen: `route` (wohin die Einführung dafür geht), `targets`
   (Namen in der Reihenfolge, in der sie gesucht werden), `title` und `text` als Schlüssel,
   bei Bedarf `when` (für wen) und `form: 'look'` (die Auswahl beim Willkommen).
3. Die Texte in `tour.de.ts` und `tour.en.ts` ergänzen. Ein Test prüft, dass jeder Schritt in
   beiden Sprachen einen Text hat (`steps.spec.ts`).

Die Navigationseinträge heißen nach ihrem Textschlüssel: `nav-library`, `nav-wishes`, … Die
Request-App benutzt einige dieser Marken weiter für ihre Tipps und die Karten: `nav-mine` (der
Tab „Meine Hörbücher“, in der Seitenleiste und in der Leiste unten derselbe Name) und `tile`
(ein Cover in den Reihen von „Entdecken“).
