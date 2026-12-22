/**
 * The fixed words of the request app (docs/oberflaeche.md#request-app-nutzer), spread into
 * `de.ts`: anfragen, merken, folgen (Serien und Autoren), never "Wunsch"; one word per state;
 * the four steps of a request. Where the admin area shares a text, the portal has its own here.
 */
export const portalDe = {
	'portal.state.waiting': 'Wartet auf Freigabe',
	'portal.state.onTheWay': 'Wird besorgt',
	'portal.state.notFound': 'Noch nicht gefunden',
	'portal.state.ready': 'Bereit zum Hören',
	/**
	 * In the library, but the person's own account in Audiobookshelf does not show it yet (each
	 * person sees only their books): no promise that it is waiting in the app.
	 */
	'portal.state.locked': 'In der Bibliothek',
	'portal.state.question': 'Frage an dich',
	'portal.state.release': 'Erscheint am {date}',
	'portal.state.releaseOpen': 'Noch kein Termin',
	'portal.state.notPossible': 'Geht gerade nicht',
	/** Withdrawn by the person or cancelled by an admin: the data does not say who. */
	'portal.state.cancelled': 'Nicht mehr angefragt',
	/** Asked for, while the state itself is not known here (gaps): plain text, no state. */
	'portal.requestedShort': 'Angefragt',

	'portal.hint.onTheWay': 'Wir melden uns, sobald du es hören kannst.',
	'portal.hint.notFound': 'Wir suchen jeden Tag weiter, du musst nichts tun.',
	'portal.hint.slow': 'Das dauert gerade etwas länger, du musst nichts tun.',
	'portal.hint.queued': 'Der Download wartet in der Warteschlange, du musst nichts tun.',
	'portal.hint.paused': 'Der Download ist gerade pausiert.',
	'portal.hint.waitingTurn': 'Gefunden, der Download startet später. Du musst nichts tun.',
	'portal.hint.adminChecking': 'Ein Admin schaut sich das an.',
	'portal.hint.ready': 'Öffnet die App Audiobookshelf.',
	/** On a request whose messages the person switched off: no "Wir melden uns". */
	'portal.hint.noMessage': 'Du bekommst dazu keine Nachricht.',

	/** The three tabs of the request app (docs/oberflaeche.md#request-app-nutzer). */
	'portal.nav.label': 'Bereiche',
	/** Read after the number on "Meine Hörbücher": "3 neu". */
	'portal.nav.fresh': 'neu',

	/** "Meine Hörbücher": the tab and its page. */
	'portal.mine.title': 'Meine Hörbücher',
	'portal.mine.lede': 'Alles, was du angefragt hast, und wie weit es ist.',
	/** A request in "Unterwegs": its step of four and what happens there. */
	'portal.mine.step': 'Schritt {n} von 4: {text}',
	'portal.mine.notFound': 'Noch nicht gefunden, wir suchen jeden Tag weiter',
	'portal.mine.questions': 'Fragen an dich',
	'portal.mine.ready': 'Bereit zum Hören',
	'portal.mine.arrivedToday': 'Seit heute da',
	'portal.mine.arrivedYesterday': 'Seit gestern da',
	'portal.mine.arrivedOn': 'Seit {day} da',
	'portal.mine.arrivedSince': 'Seit {date} da',
	'portal.mine.way': 'Unterwegs',
	'portal.mine.saved': 'Gemerkt',
	'portal.mine.savedEmpty': 'Noch nichts gemerkt. Öffne ein Buch und wähle „Für später merken“.',
	/** Older ready requests and those that ended, behind a button at the end. */
	'portal.mine.earlier': 'Früher',
	'portal.mine.showEarlier': 'Ältere Anfragen zeigen',
	'portal.mine.empty':
		'Noch nichts angefragt. Auf „Entdecken“ findest du Hörbücher, die du anfragen kannst.',
	'portal.mine.toDiscover': 'Zu „Entdecken“',

	/** A question to the person in "Meine Hörbücher" (the texts of the questions: `questions.*`). */
	'portal.question.sending': 'Antwort wird geschickt',
	'portal.question.gone': 'Die Frage hat sich inzwischen erledigt.',
	'portal.question.empty': 'Schreib zuerst deine Antwort.',
	'portal.question.fixed': 'Die Antwort lässt sich nicht mehr ändern.',
	'portal.question.searching': 'AudioARR sucht gerade danach. Versuch es gleich noch einmal.',

	/** Before the thanks after an answer to a question: "Danke! Wir nehmen die gekürzte Fassung." */
	'portal.thanks': 'Danke!',

	/** The search on Entdecken. */
	'portal.search.heading': 'Was möchtest du hören?',
	'portal.search.placeholder': 'Titel, Autor oder Sprecher',
	'portal.search.label': 'Hörbücher suchen',
	'portal.search.clear': 'Suche löschen',
	'portal.search.hits': '{count} Treffer',
	'portal.search.hitsOne': '1 Treffer',
	'portal.search.nothing': 'Nichts gefunden',
	'portal.search.none': 'Zu „{query}“ haben wir nichts gefunden.',
	'portal.search.didYouMean': 'Meintest du „{title}“?',
	'portal.search.back': 'Zurück zu „Entdecken“',
	'portal.search.tipSpelling': 'Prüf die Schreibweise.',
	'portal.search.tipAuthor': 'Such nur nach dem Namen der Autorin oder des Autors.',
	'portal.search.tipEnglish': 'Viele Bücher heißen auf Englisch anders.',
	'portal.search.also': 'Auch suchen nach:',
	'portal.search.series': 'Serien',
	'portal.search.authors': 'Autorinnen und Autoren',
	'portal.search.narrators': 'Sprecherinnen und Sprecher',

	'portal.steps': 'So weit ist es',
	'portal.step.ask': 'Du fragst an',
	'portal.step.approve': 'Ein Admin gibt frei',
	'portal.step.fetch': 'AudioARR besorgt es',
	'portal.step.listen': 'Du hörst es',
	'portal.step.done': 'erledigt',
	'portal.step.now': 'jetzt',

	'portal.listen': 'Jetzt hören',
	'portal.listenTo': 'Jetzt hören: „{title}“ in Audiobookshelf',
	'portal.saveForLater': 'Für später merken',
	'portal.saved': 'Gemerkt',
	'portal.okay': 'Okay',
	'portal.saveFailed': 'Das Hörbuch ließ sich gerade nicht merken. Versuch es später noch einmal.',
	/**
	 * The watchlist without a promise (Merkliste, Kalender): a book only kept in mind waits for
	 * nobody, its release day asks for nothing.
	 */
	'portal.savedNotOut': 'Noch nicht erschienen',
	'portal.savedNote': 'Steht auf deiner Merkliste.',
	/**
	 * Messages about one request, in the words of the profile ("Nachrichten"); the admin area
	 * says "Benachrichtige mich".
	 */
	'portal.notify': 'Nachricht, wenn es bereit ist',

	/** Own requests: the admin area has its own words for cancelling a wish. */
	'portal.action.withdraw': 'Zurückziehen',

	'portal.volumes.ready': '{available} von {total} Bänden bereit zum Hören',
	'portal.volumes.onTheWay': '{count} werden besorgt',
	'portal.volumes.onTheWayOne': '1 wird besorgt',
	'portal.volumes.waiting': '{count} warten auf Freigabe',
	'portal.volumes.waitingOne': '1 wartet auf Freigabe',

	'portal.requested': 'Angefragt {when}',
	'portal.noVolumes': 'Keine Bände angefragt.',

	'portal.book.unabridged': 'Ungekürzt, das ganze Buch',
	'portal.book.abridged': 'Gekürzt',

	/** The one light button of a book (prototype "Buch als Bühne") and what stands under it. */
	'portal.book.request': 'Anfragen',
	'portal.book.requestOnRelease': 'Anfragen, sobald es erscheint',
	/** Hidden label of the button while the request is on its way. */
	'portal.book.requesting': 'Wird angefragt',
	'portal.book.requested': 'Angefragt',
	'portal.book.requestHint': 'Du bekommst eine Nachricht, sobald du es hören kannst.',
	'portal.book.notFound': 'Noch nicht gefunden.',
	'portal.book.releaseOn': 'Erscheint am {date}.',
	'portal.book.releaseOpen': 'Angekündigt, noch ohne Erscheinungstermin.',
	/** Someone else asked for the same book: nothing to do, no name. */
	'portal.book.othersRequest': 'Das hat schon jemand angefragt. Du musst nichts tun.',
	'portal.book.withdraw': 'Anfrage zurückziehen',
	'portal.book.failed': 'Das hat nicht geklappt. Versuch es gleich noch einmal.',
	/** Said instead of "Für später merken" once taken off again (screen readers). */
	'portal.book.unsaved': 'Nicht mehr gemerkt',
	/**
	 * A book of the library that the own account in Audiobookshelf does not show yet: the light
	 * button unlocks it there, for good.
	 */
	'portal.book.unlock': 'Freischalten',
	/** Hidden label of the button while unlocking is on its way. */
	'portal.book.unlocking': 'Wird freigeschaltet',
	'portal.book.unlockHint': 'Dann siehst du es auch in deiner App Audiobookshelf.',
	/** Under "Jetzt hören" right after unlocking: Audiobookshelf shows it within a minute. */
	'portal.book.unlockedHint':
		'Öffnet die App Audiobookshelf. Es kann eine Minute dauern, bis es dort erscheint.',
	/** After "Freischalten": the book left the library meanwhile (409). */
	'portal.book.unlockGone': 'Das Buch ist nicht mehr in der Bibliothek. Du kannst es anfragen.',
	/** Said to screen readers after unlocking, and under the word where no link is known. */
	'portal.book.unlocked':
		'Freigeschaltet. Es kann eine Minute dauern, bis es in deiner App Audiobookshelf erscheint.',

	/** The book as a sheet over the view (phones) and as a page. */
	'portal.book.close': 'Schließen',
	'portal.book.loading': 'Das Hörbuch wird geladen',
	'portal.book.retry': 'Noch einmal versuchen',
	/** The pills under the names: "11 Std.", "Deutsch", "Ungekürzt". */
	'portal.book.hoursShort': '{count} Std.',
	'portal.book.minutesShort': '{count} Min.',
	'portal.book.unabridgedShort': 'Ungekürzt',
	/** The length in the list of facts. */
	'portal.book.hours': '{count} Stunden',
	'portal.book.hoursOne': '1 Stunde',
	'portal.book.minutes': '{count} Minuten',
	'portal.book.minutesOne': '1 Minute',

	/** The four steps on the book: before a request, after it, and while a question waits. */
	'portal.journey.before': 'So geht es weiter',
	'portal.journey.question': 'Wir brauchen deine Antwort',
	'portal.journey.ask': 'Einmal auf „Anfragen“ drücken genügt.',
	'portal.journey.approve': 'Das geht meist noch am selben Tag.',
	/** Step 2 for people whose requests need no approval. */
	'portal.journey.noApproval': 'Für dich nicht nötig, es geht gleich los.',
	'portal.journey.fetch': 'Suchen, laden, Kapitel ordnen. Du musst nichts tun.',
	'portal.journey.fetchQuestion':
		'AudioARR hat eine Frage an dich. Antworte oben, dann geht es weiter.',
	'portal.journey.listen': 'In der App Audiobookshelf.',

	/** The fold under the button: what a request may say beyond the book. */
	'portal.fold.title': 'Sprache und Fassung wählen',
	'portal.fold.subtitle': 'Optional, auch eine Nachricht an den Admin',
	'portal.fold.language': 'Sprache',
	'portal.fold.version': 'Fassung',
	'portal.fold.versionAny': 'Egal',
	'portal.fold.versionUnabridged': 'Nur ungekürzt',
	'portal.fold.note': 'Nachricht an den Admin',
	'portal.fold.notePlaceholder': 'Zum Beispiel: Gern die neue Lesung.',

	/** The toast after asking for a book or withdrawing a request, with 6 seconds to undo. */
	'portal.toast.requested': 'Angefragt',
	'portal.toast.withdrawn': 'Anfrage zurückgezogen',
	/** After answering a question, in "Meine Hörbücher" or on the book. */
	'portal.toast.answered': 'Antwort gespeichert',
	'portal.toast.undo': 'Rückgängig',
	/** Only for screen readers, after the text of the toast. */
	'portal.toast.undoHint': 'Du kannst es 6 Sekunden lang rückgängig machen.',
	/** When the server gives no words of its own for a late undo. */
	'portal.toast.tooLate': 'Das lässt sich nicht mehr rückgängig machen',

	'portal.gaps.unknown': 'Bei Audible nicht zu finden: Band {positions}',

	/** An entry of an own list that someone had asked for already ("Meine Listen"). */
	'portal.lists.wished': 'War schon angefragt',

	/**
	 * How many more audiobooks the limits leave (`Me.quota`): those of the last 7 days ("diese
	 * Woche", as the prototype says), or the open requests. Each volume of a series counts.
	 */
	'portal.quota.week': 'Du kannst diese Woche noch {count} Hörbücher anfragen.',
	'portal.quota.weekOne': 'Du kannst diese Woche noch ein Hörbuch anfragen.',
	'portal.quota.weekNone': 'Du kannst diese Woche keine Hörbücher mehr anfragen.',
	'portal.quota.freeFrom': 'Ab {date} geht es wieder.',
	'portal.quota.open': 'Du kannst gerade noch {count} Hörbücher anfragen.',
	'portal.quota.openOne': 'Du kannst gerade noch ein Hörbuch anfragen.',
	'portal.quota.openNone': 'Du kannst gerade keine Hörbücher mehr anfragen.',
	'portal.quota.openGoesOn': 'Sobald eins deiner angefragten Hörbücher da ist, geht es weiter.',

	'portal.profile.languages': 'Deine Hörbuch-Sprachen',
	'portal.profile.language': 'Deine Hörbuch-Sprache',
	'portal.profile.look': 'Aussehen',
	'portal.profile.appLanguage': 'Sprache der App',
	'portal.profile.news': 'Nachrichten',
	'portal.profile.newsText':
		'Wir melden uns, wenn ein Hörbuch bereit ist oder wir eine Frage an dich haben.',
	'portal.profile.push': 'Nachrichten auf diesem Gerät',
	'portal.profile.newsSettings': 'Nachrichten einstellen',
	'portal.profile.help': 'Hilfe',
	'portal.profile.howItWorks': 'So funktioniert AudioARR',
	'portal.profile.more': 'Mehr',

	/** Push on this device in the profile, without the words of browsers and servers. */
	'portal.push.unavailable':
		'An dieses Gerät können wir dir keine Nachrichten schicken. Du siehst alles hier in AudioARR.',
	'portal.push.needsInstall':
		'Auf iPhone und iPad kommen Nachrichten nur in der App: Teilen, „Zum Home-Bildschirm“, dann AudioARR von dort öffnen.',
	'portal.push.denied':
		'Dein Browser hält die Nachrichten zurück. Erlaube in seinen Einstellungen Benachrichtigungen für AudioARR.',
	'portal.push.reload': 'Hat nicht geklappt. Lade die Seite neu und versuch es noch einmal.',
	'portal.push.failed': 'Hat nicht geklappt. Versuch es später noch einmal.',

	'portal.languages.deEn': 'Deutsch, sonst Englisch',
	'portal.languages.de': 'Nur Deutsch',
	'portal.languages.enDe': 'Englisch, sonst Deutsch',
	'portal.languages.en': 'Nur Englisch',

	'portal.theme.dark': 'Dunkel',
	'portal.theme.light': 'Hell',
	'portal.theme.system': 'Wie mein Gerät'
} as const;
