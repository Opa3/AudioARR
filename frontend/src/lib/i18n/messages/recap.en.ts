import type { recapDe } from './recap.de';

/** "Since your last visit": the circles on Discover and the story (recap.de.ts), spread into `en.ts`. */
export const recapEn: Record<keyof typeof recapDe, string> = {
	'recap.title': 'Since your last visit',
	'recap.circle': '{title}: {caption}',
	'recap.circleSeen': '{title}: {caption}, seen',

	'recap.state.answered': 'Answered',
	'recap.state.withdrawn': 'Withdrawn',
	'recap.state.newForYou': 'New for you',
	'recap.state.newFrom': 'New from {author}',

	'recap.day.today': 'Today',
	'recap.day.yesterday': 'Yesterday',

	'recap.ready.today': 'In Audiobookshelf since today. Enjoy listening.',
	'recap.ready.yesterday': 'In Audiobookshelf since yesterday. Enjoy listening.',
	'recap.ready.on': 'In Audiobookshelf since {day}. Enjoy listening.',
	'recap.ready.since': 'In Audiobookshelf since {date}. Enjoy listening.',
	'recap.ready.plain': 'Now in Audiobookshelf. Enjoy listening.',

	'recap.progress.approved': 'An admin approved it. AudioARR is getting it now.',
	'recap.progress.text': 'AudioARR is getting it now.',

	'recap.notFound.text':
		'We haven’t found it anywhere yet and keep looking every day. You don’t need to do anything.',
	'recap.notFound.later': '{later} We keep looking every day, you don’t need to do anything.',

	'recap.offer.volume': 'You requested “{requested}”. Would you like volume {position} too?',
	'recap.offer.book': 'You requested “{requested}”. Would you like “{title}” too?',
	'recap.offer.requested': 'Requested.',
	'recap.offer.requestedBefore': 'Already requested.',
	'recap.offer.approves': 'An admin will approve it.',
	'recap.offer.no': 'No, thanks',
	'recap.offer.owned': 'This audiobook is here already. You’ll find it in Audiobookshelf.',
	'recap.offer.undone': 'Request withdrawn.',

	'recap.withdrawn.text': 'You withdrew the request.',

	'recap.hint.askArrows': 'Answer, or click the arrow on the right.',
	'recap.hint.askMouse': 'Answer, or click the right side to go on.',
	'recap.hint.askTouch': 'Answer, or tap on the right to go on.',
	'recap.hint.arrows': 'Go on with the arrow on the right.',
	'recap.hint.mouse': 'Click the right side to go on.',
	'recap.hint.touch': 'Tap on the right to go on.',

	'recap.pause': 'Pause',
	'recap.play': 'Play',
	'recap.back': 'Back',
	'recap.next': 'Next',

	'recap.summary.today': 'That was everything from today.',
	'recap.summary.yesterday': 'That was everything since yesterday.',
	'recap.summary.on': 'That was everything since {day}.',
	'recap.summary.since': 'That was everything since {date}.',
	'recap.summary.plain': 'That was everything.',
	'recap.summary.readyMany': '{count} audiobooks ready to listen',
	'recap.summary.question': 'One question for you',
	'recap.summary.questions': '{count} questions for you',
	'recap.summary.questionsWhere': 'In “My audiobooks”',
	'recap.summary.answered': 'One question answered',
	'recap.summary.answeredMany': '{count} questions answered',
	'recap.summary.answeredThanks': 'Thanks, we’ll carry on',
	'recap.summary.progressMany': '{count} on their way',
	'recap.summary.notFoundMany': '{count} not found yet',
	'recap.summary.notFoundSub': '{titles} · we keep looking every day',
	'recap.summary.withdrawnMany': '{count} withdrawn',
	'recap.summary.offerSub': '{title} · {state}',
	'recap.summary.notRequested': 'not requested yet',
	'recap.summary.toMine': 'Go to my audiobooks',

	'recap.number.0': 'No',
	'recap.number.1': 'One',
	'recap.number.2': 'Two',
	'recap.number.3': 'Three',
	'recap.number.4': 'Four',
	'recap.number.5': 'Five',
	'recap.number.6': 'Six',
	'recap.number.7': 'Seven',
	'recap.number.8': 'Eight',
	'recap.number.9': 'Nine',
	'recap.number.10': 'Ten',
	'recap.number.11': 'Eleven',
	'recap.number.12': 'Twelve'
};
