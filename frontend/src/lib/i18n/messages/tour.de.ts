/** For new people (docs/einfuehrung.md): the introduction and the tips of the request app, the
 * guided tour of the admin area. Own file, so that `de.ts` only gets one line. The steps of the
 * tour and their order are in `lib/tour/steps.ts`. */
export const tourDe = {
	'tour.label': 'Einführung',
	'tour.progress': 'Schritt {step} von {total}',
	'tour.start': 'Los geht’s',
	'tour.next': 'Weiter',
	'tour.back': 'Zurück',
	'tour.skip': 'Überspringen',
	'tour.finish': 'Fertig',
	'tour.close': 'Einführung schließen',
	'tour.setup.appLanguage': 'Sprache der App',
	'tour.setup.problem': 'Das wurde nicht gespeichert. Versuch es gleich noch einmal.',

	/** The introduction of the request app (`lib/tour/Intro.svelte`): two cards on the first visit. */
	'intro.welcome.title': 'Willkommen bei AudioARR.',
	'intro.welcome.text': 'Zwei Fragen, dann geht es los. Du kannst alles später im Profil ändern.',
	'intro.welcome.look': 'Wie soll AudioARR aussehen?',
	'intro.welcome.languages': 'In welcher Sprache hörst du?',
	'intro.steps.title': 'In vier Schritten zum Hörbuch.',
	'intro.steps.ask': 'Such dir ein Hörbuch aus und drück auf „Anfragen“.',
	'intro.steps.fetch': 'Du musst nichts tun.',
	'intro.steps.listen': 'Du bekommst eine Nachricht und hörst in der App Audiobookshelf.',
	'intro.next': 'Weiter',
	'intro.back': 'Zurück',
	'intro.start': 'Los geht’s',
	'intro.done': 'Fertig',
	'intro.close': 'Schließen',

	/** Three tips, each once, where they are first needed (`lib/tour/Tip.svelte`). */
	'tip.understood': 'Verstanden',
	'tip.news.title': 'Neu seit deinem letzten Besuch',
	'tip.news.touch': 'Tippe auf ein Bild.',
	'tip.news.click': 'Klicke auf ein Bild.',
	'tip.news.runs': 'Die Neuigkeiten laufen dann von selbst weiter.',
	'tip.news.turnTouch': 'Rechts tippen: weiter, links tippen: zurück.',
	'tip.news.turnArrows': 'Mit den Pfeilen kannst du blättern.',
	'tip.news.turnMouse': 'Ein Klick auf die rechte Seite blättert weiter, auf die linke zurück.',
	'tip.ask.title': 'Hier anfragen',
	'tip.ask.text':
		'Aus Versehen angefragt? Du kannst es danach 6\u00a0Sekunden lang rückgängig machen.',
	'tip.mine.title': 'Hier liegt es jetzt',
	'tip.mine.text': 'In „Meine Hörbücher“ siehst du, wie weit deine Anfragen sind.',

	'tour.admin.welcome.title': 'Willkommen im Admin-Bereich',
	'tour.admin.welcome.text':
		'Hier verwaltest du AudioARR: Wünsche, Downloads, die Bibliothek und wer was darf. Wähl Sprache und Design, danach zeigt dir die Einführung die wichtigsten Seiten.',
	'tour.admin.overview.title': 'Übersicht',
	'tour.admin.overview.text':
		'Hier beginnt der Admin-Bereich: was auf dich wartet, was gerade läuft, ob die Dienste erreichbar sind und was zuletzt in die Bibliothek kam.',
	'tour.admin.settings.title': 'Zuerst: die Verbindungen',
	'tour.admin.settings.text':
		'AudioARR braucht Audiobookshelf, Prowlarr und einen Download-Client. Trag sie hier ein und prüf jede mit dem Verbindungstest. Die anderen Reiter regeln Bibliothek, Qualität, Suche, KI, Anmeldung, Rollen und Benachrichtigungen.',
	'tour.admin.library.title': 'Bibliothek',
	'tour.admin.library.text':
		'Alles, was AudioARR kennt, nach Autoren oder Büchern, jeweils vorhanden, gewünscht oder fehlend. „Lücken“ zeigt Serien, bei denen Bände fehlen.',
	'tour.admin.review.title': 'Bibliothek prüfen',
	'tour.admin.review.text':
		'„Bibliothek prüfen und umsortieren“ findet falsch einsortierte Ordner und schlägt den richtigen Platz vor. Beim Swipen genehmigst du die Umzüge Karte für Karte. Mehrteilige Bücher lassen sich von hier zu M4B umwandeln.',
	'tour.admin.wishes.title': 'Wünsche',
	'tour.admin.wishes.text':
		'„Wunsch anlegen“ sucht im Katalog nach einem Buch oder einer Serie. Darunter stehen alle Wünsche mit ihrem Stand, die dringendsten zuerst. Die Reiter zeigen, was auf Freigabe wartet, was läuft und wo du eingreifen musst.',
	'tour.admin.wishes.textApprove':
		'Hier stehen die Anfragen, die auf Freigabe warten, und alle Wünsche mit ihrem Stand. Die Zahl neben „Wünsche“ zeigt, wie viele gerade warten.',
	'tour.admin.activity.title': 'Aktivität',
	'tour.admin.activity.text':
		'Laufende Downloads, Importe und der Verlauf. Braucht ein Import eine Entscheidung von dir, steht sie hier.',
	'tour.admin.users.title': 'Nutzer',
	'tour.admin.users.text':
		'Wer sich angemeldet hat, mit Rolle, Grenzen und verknüpftem Audiobookshelf-Konto. Einzelne Rechte und Grenzen änderst du pro Nutzer.',
	'tour.admin.system.title': 'System',
	'tour.admin.system.text':
		'Zustand der Verbindungen, Aufgaben im Hintergrund, Sicherungen und das Protokoll. Wenn etwas hakt, schau zuerst hier.',
	'tour.admin.more.title': 'Außerdem',
	'tour.admin.more.text':
		'Meldungen: Probleme, die Nutzer zu einem Hörbuch melden. Listen: Goodreads-, Hardcover- und Audible-Listen als Wünsche. Kalender: kommende Bände. Statistik: Zahlen zur Bibliothek und zum Hören.',
	'tour.admin.requestApp.title': 'So sehen es deine Nutzer',
	'tour.admin.requestApp.text':
		'Die Request-App ist die Oberfläche für alle anderen: entdecken, suchen, anfragen. Dort gibt es eine eigene Einführung.',
	'tour.admin.done.title': 'Das war’s',
	'tour.admin.done.text':
		'Die Einführung startest du jederzeit noch einmal: hier im Menü deines Kontos, wo auch Sprache, Design und Abmelden stehen.'
} as const;
