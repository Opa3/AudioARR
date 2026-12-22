/**
 * "Seit deinem letzten Besuch" (prototype-spec §4.3, §10; docs/oberflaeche.md#request-app-nutzer),
 * spread into `de.ts`: the circles on Entdecken and the story over them. The words of the states
 * and the questions come from `portal.*` and `questions.*`.
 */
export const recapDe = {
	'recap.title': 'Seit deinem letzten Besuch',
	/** The label of a circle: "Der Hobbit: Bereit zum Hören". */
	'recap.circle': '{title}: {caption}',
	'recap.circleSeen': '{title}: {caption}, gesehen',

	/** Words of the cards that are no state of a request. */
	'recap.state.answered': 'Beantwortet',
	'recap.state.withdrawn': 'Zurückgezogen',
	'recap.state.newForYou': 'Neu für dich',
	'recap.state.newFrom': 'Neu von {author}',

	/** The day of the last visit, for today and yesterday; the other days by name or date. */
	'recap.day.today': 'Heute',
	'recap.day.yesterday': 'Gestern',

	/** The card of a book that arrived, by the day it came. */
	'recap.ready.today': 'Seit heute in Audiobookshelf. Viel Spaß beim Hören.',
	'recap.ready.yesterday': 'Seit gestern in Audiobookshelf. Viel Spaß beim Hören.',
	'recap.ready.on': 'Seit {day} in Audiobookshelf. Viel Spaß beim Hören.',
	'recap.ready.since': 'Seit dem {date} in Audiobookshelf. Viel Spaß beim Hören.',
	'recap.ready.plain': 'Jetzt in Audiobookshelf. Viel Spaß beim Hören.',

	/** A request on its way; the first only for people whose requests an admin approves. */
	'recap.progress.approved': 'Ein Admin hat freigegeben. AudioARR besorgt es gerade.',
	'recap.progress.text': 'AudioARR besorgt es gerade.',

	'recap.notFound.text':
		'Wir haben es noch nirgends gefunden und suchen jeden Tag weiter. Du musst nichts tun.',
	/** After a "no" to a question: what is still missing, then that the search goes on. */
	'recap.notFound.later': '{later} Wir suchen jeden Tag weiter, du musst nichts tun.',

	/** A new volume of a series the person requested from. */
	'recap.offer.volume': 'Du hast „{requested}“ angefragt. Möchtest du auch Band {position}?',
	'recap.offer.book': 'Du hast „{requested}“ angefragt. Möchtest du auch „{title}“?',
	/** Bold before the sentence after "Anfragen", and when the card shows again later. */
	'recap.offer.requested': 'Angefragt.',
	'recap.offer.requestedBefore': 'Schon angefragt.',
	'recap.offer.approves': 'Ein Admin gibt es frei.',
	'recap.offer.no': 'Nein, danke',
	'recap.offer.owned': 'Das Hörbuch ist schon da. Du findest es in Audiobookshelf.',
	/** Said to screen readers after "Rückgängig" on the card. */
	'recap.offer.undone': 'Anfrage zurückgezogen.',

	'recap.withdrawn.text': 'Du hast die Anfrage zurückgezogen.',

	/** Under a card that waits: how to go on, by the way the person points. */
	'recap.hint.askArrows': 'Antworte oder klicke auf den Pfeil rechts.',
	'recap.hint.askMouse': 'Antworte oder klicke auf die rechte Seite, um weiterzublättern.',
	'recap.hint.askTouch': 'Antworte oder tippe rechts, um weiterzublättern.',
	'recap.hint.arrows': 'Weiter mit dem Pfeil rechts.',
	'recap.hint.mouse': 'Klicke auf die rechte Seite, um weiterzublättern.',
	'recap.hint.touch': 'Tippe rechts, um weiterzublättern.',

	'recap.pause': 'Pausieren',
	'recap.play': 'Weiter abspielen',
	'recap.back': 'Zurück',
	'recap.next': 'Weiter',

	/** The last card: what came since the last visit, in groups. */
	'recap.summary.today': 'Das war alles von heute.',
	'recap.summary.yesterday': 'Das war alles seit gestern.',
	'recap.summary.on': 'Das war alles seit {day}.',
	'recap.summary.since': 'Das war alles seit dem {date}.',
	'recap.summary.plain': 'Das war alles.',
	'recap.summary.readyMany': '{count} Hörbücher bereit zum Hören',
	'recap.summary.question': 'Eine Frage an dich',
	'recap.summary.questions': '{count} Fragen an dich',
	'recap.summary.questionsWhere': 'In „Meine Hörbücher“',
	'recap.summary.answered': 'Eine Frage beantwortet',
	'recap.summary.answeredMany': '{count} Fragen beantwortet',
	'recap.summary.answeredThanks': 'Danke, wir machen weiter',
	'recap.summary.progressMany': '{count} werden besorgt',
	'recap.summary.notFoundMany': '{count} noch nicht gefunden',
	'recap.summary.notFoundSub': '{titles} · wir suchen jeden Tag weiter',
	'recap.summary.withdrawnMany': '{count} zurückgezogen',
	'recap.summary.offerSub': '{title} · {state}',
	'recap.summary.notRequested': 'noch nicht angefragt',
	'recap.summary.toMine': 'Zu meinen Hörbüchern',

	/** Numbers as words up to twelve, at the start of a line ("Zwei Fragen an dich"). */
	'recap.number.0': 'Keine',
	'recap.number.1': 'Eine',
	'recap.number.2': 'Zwei',
	'recap.number.3': 'Drei',
	'recap.number.4': 'Vier',
	'recap.number.5': 'Fünf',
	'recap.number.6': 'Sechs',
	'recap.number.7': 'Sieben',
	'recap.number.8': 'Acht',
	'recap.number.9': 'Neun',
	'recap.number.10': 'Zehn',
	'recap.number.11': 'Elf',
	'recap.number.12': 'Zwölf'
} as const;
