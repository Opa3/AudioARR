import { describe, expect, it } from 'vitest';
import { translate, type MessageKey, type Params } from '#lib/i18n/translate.ts';
import { portalState, type StateInput } from '#lib/portal/state.ts';
import {
	bookActions,
	openStanding,
	sentenceText,
	type BookQuestion,
	type BookSituation,
	type Sentence
} from './actions.ts';

const standing = (input: StateInput) => portalState(input, 'de');

function situation(changes: Partial<BookSituation> = {}): BookSituation {
	return {
		standing: null,
		mine: true,
		listen: false,
		locked: false,
		unlocking: false,
		unlocked: false,
		releaseDate: null,
		mayRequest: true,
		withdrawable: false,
		busy: false,
		notify: null,
		problem: null,
		question: null,
		writing: false,
		answering: null,
		later: null,
		...changes
	};
}

function question(changes: Partial<BookQuestion> = {}): BookQuestion {
	return { reason: 'abridged_only', open: true, answer: null, canChange: false, ...changes };
}

const de = (key: MessageKey, params?: Params) => translate('de', key, params);

/** The sentences as the person reads them. */
function say(hint: Sentence[]): string {
	return hint.map((sentence) => sentenceText(sentence, de)).join(' ');
}

describe('bookActions before a request', () => {
	it('offers "Anfragen", saving and the fold', () => {
		const actions = bookActions(situation());
		expect(actions).toMatchObject({
			cta: 'request',
			label: 'portal.book.request',
			save: true,
			withdraw: false,
			fold: true,
			journey: true
		});
		expect(say(actions.hint)).toBe('Du bekommst eine Nachricht, sobald du es hören kannst.');
	});

	it('asks for an announced book once it is out', () => {
		const actions = bookActions(situation({ releaseDate: '12.03.2027' }));
		expect(actions).toMatchObject({
			cta: 'request',
			label: 'portal.book.requestOnRelease',
			save: true,
			fold: true
		});
		expect(say(actions.hint)).toBe('Erscheint am 12.03.2027.');
	});

	it('turns the button into a spinner while the request is on its way', () => {
		const actions = bookActions(situation({ busy: true, problem: { text: 'Alt' } }));
		expect(actions).toMatchObject({
			cta: 'busy',
			// The words stay under the spinner, so that the button keeps its width.
			label: 'portal.book.request',
			save: true,
			fold: true
		});
		// An old problem goes away with the new attempt.
		expect(say(actions.hint)).toBe('Du bekommst eine Nachricht, sobald du es hören kannst.');
	});

	it('says what went wrong instead of the hint', () => {
		const actions = bookActions(
			situation({ problem: { key: 'portal.book.failed' }, releaseDate: '12.03.2027' })
		);
		expect(actions.cta).toBe('request');
		expect(say(actions.hint)).toBe('Das hat nicht geklappt. Versuch es gleich noch einmal.');
	});

	it('offers nothing to someone who may not request', () => {
		expect(bookActions(situation({ mayRequest: false }))).toEqual({
			cta: 'none',
			label: null,
			hint: [],
			save: false,
			withdraw: false,
			fold: false,
			journey: false,
			ask: null,
			thanks: null,
			change: false,
			offer: false
		});
	});

	it('treats a request that ended like none', () => {
		for (const status of ['rejected', 'cancelled'] as const) {
			expect(bookActions(situation({ standing: standing({ status }) })).cta).toBe('request');
		}
	});
});

describe('bookActions after an own request', () => {
	it('shows "Angefragt" and the withdraw link while it waits', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'awaiting_approval' }), withdrawable: true })
		);
		expect(actions).toMatchObject({
			cta: 'requested',
			label: 'portal.book.requested',
			save: false,
			withdraw: true,
			fold: false,
			journey: true
		});
		expect(say(actions.hint)).toBe('Wir melden uns, sobald du es hören kannst.');
	});

	it('offers withdrawing only when the request allows it', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'downloading' }), withdrawable: false })
		);
		expect(actions).toMatchObject({ cta: 'requested', withdraw: false });
	});

	it('keeps its promise true to the message switch', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'searching' }), notify: false })
		);
		expect(say(actions.hint)).toBe('Du bekommst dazu keine Nachricht.');
	});

	it('says that it was not found yet', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'not_found' }), withdrawable: true })
		);
		expect(actions).toMatchObject({ cta: 'requested', withdraw: true });
		expect(say(actions.hint)).toBe(
			'Noch nicht gefunden. Wir suchen jeden Tag weiter, du musst nichts tun.'
		);
	});

	it('names the day a requested book comes out', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'pending', releaseDate: '2099-03-12' }) })
		);
		expect(actions.cta).toBe('requested');
		expect(say(actions.hint)).toBe(
			'Erscheint am 12.03.2099. Wir melden uns, sobald du es hören kannst.'
		);
	});

	it('says that an announced book has no release day yet', () => {
		const asking = bookActions(situation({ releaseOpen: true }));
		expect(asking.label).toBe('portal.book.requestOnRelease');
		expect(say(asking.hint)).toBe('Angekündigt, noch ohne Erscheinungstermin.');

		const requested = bookActions(
			situation({ standing: standing({ status: 'pending', releaseDate: '2200-01-01' }) })
		);
		expect(say(requested.hint)).toBe(
			'Angekündigt, noch ohne Erscheinungstermin. Wir melden uns, sobald du es hören kannst.'
		);
	});

	it('says when an admin looks at it', () => {
		const actions = bookActions(situation({ standing: standing({ status: 'needs_attention' }) }));
		expect(say(actions.hint)).toBe('Ein Admin schaut sich das an.');
	});

	it('says "Frage an dich" while the words of the question are not loaded yet', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'searching', asksYou: true }), withdrawable: true })
		);
		expect(actions).toMatchObject({
			cta: 'state',
			label: null,
			hint: [],
			save: false,
			withdraw: false,
			fold: false,
			journey: true,
			ask: null
		});
	});

	it('says a problem with withdrawing under the button', () => {
		const actions = bookActions(
			situation({
				standing: standing({ status: 'searching' }),
				withdrawable: true,
				problem: { text: 'Diese Anfrage lässt sich nicht mehr zurückziehen' }
			})
		);
		expect(actions.withdraw).toBe(true);
		expect(say(actions.hint)).toBe('Diese Anfrage lässt sich nicht mehr zurückziehen');
	});
});

describe('bookActions after a "no" that kept the request searching', () => {
	const later = 'Die ungekürzte Fassung gibt es noch nicht.';

	it('says what is still missing in place of "Noch nicht gefunden."', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'not_found' }), withdrawable: true, later })
		);
		expect(actions).toMatchObject({ cta: 'requested', withdraw: true, thanks: null });
		expect(say(actions.hint)).toBe(
			'Die ungekürzte Fassung gibt es noch nicht. Wir suchen jeden Tag weiter, du musst nichts tun.'
		);
	});

	it('says it while the request waits for its search or searches, true to the message switch', () => {
		expect(
			say(bookActions(situation({ standing: standing({ status: 'pending' }), later })).hint)
		).toBe('Die ungekürzte Fassung gibt es noch nicht. Wir melden uns, sobald du es hören kannst.');
		const quiet = bookActions(
			situation({ standing: standing({ status: 'searching' }), notify: false, later })
		);
		expect(say(quiet.hint)).toBe(
			'Die ungekürzte Fassung gibt es noch nicht. Du bekommst dazu keine Nachricht.'
		);
	});

	it('keeps the day of release of a book not out yet', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'pending', releaseDate: '2099-03-12' }), later })
		);
		expect(say(actions.hint)).toBe(
			'Erscheint am 12.03.2099. Wir melden uns, sobald du es hören kannst.'
		);
	});

	it('thanks first while the answer can still change', () => {
		const actions = bookActions(
			situation({
				standing: standing({ status: 'not_found' }),
				question: question({ open: false, answer: 'no', canChange: true }),
				later
			})
		);
		expect(actions).toMatchObject({ hint: [], thanks: 'no', change: true });
	});

	it('gives way to a problem and to a new question', () => {
		const failed = bookActions(
			situation({
				standing: standing({ status: 'not_found' }),
				problem: { key: 'error.network' },
				later
			})
		);
		expect(say(failed.hint)).toBe('AudioARR ist nicht erreichbar.');
		const asked = bookActions(
			situation({
				standing: standing({ status: 'not_found', asksYou: true }),
				question: question(),
				later
			})
		);
		expect(asked).toMatchObject({ cta: 'answer', hint: [] });
	});
});

describe('bookActions for someone else’s request', () => {
	it('shows where it stands, with nothing to do but to keep it in mind', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'searching' }), mine: false, withdrawable: true })
		);
		expect(actions).toMatchObject({
			cta: 'state',
			label: null,
			save: true,
			withdraw: false,
			fold: false,
			journey: true
		});
		expect(say(actions.hint)).toBe('Das hat schon jemand angefragt. Du musst nichts tun.');
	});

	it('offers no saving to someone who may not request', () => {
		const actions = bookActions(
			situation({ standing: standing({ status: 'searching' }), mine: false, mayRequest: false })
		);
		expect(actions).toMatchObject({ cta: 'state', save: false });
	});
});

describe('bookActions for a ready book', () => {
	it('offers "Jetzt hören" into Audiobookshelf', () => {
		const actions = bookActions(situation({ standing: standing({ owned: true }), listen: true }));
		expect(actions).toMatchObject({
			cta: 'listen',
			label: 'portal.listen',
			save: false,
			withdraw: false,
			fold: false,
			journey: true
		});
		expect(say(actions.hint)).toBe('Öffnet die App Audiobookshelf.');
	});

	it('shows the state word where no link is known', () => {
		const actions = bookActions(situation({ standing: standing({ status: 'fulfilled' }) }));
		expect(actions).toMatchObject({ cta: 'state', label: null, hint: [] });
	});

	it('is ready for everyone, also when someone else asked for it', () => {
		const actions = bookActions(
			situation({ standing: standing({ owned: true }), mine: false, listen: true })
		);
		expect(actions.cta).toBe('listen');
	});
});

describe('bookActions for a book the own account does not show yet', () => {
	const locked = (changes: Partial<BookSituation> = {}) =>
		situation({ standing: standing({ owned: true, locked: true }), locked: true, ...changes });

	it('offers "Freischalten" instead of "Jetzt hören"', () => {
		const actions = bookActions(locked({ mine: false }));
		expect(actions).toMatchObject({
			cta: 'unlock',
			label: 'portal.book.unlock',
			save: false,
			withdraw: false,
			fold: false,
			journey: true
		});
		expect(say(actions.hint)).toBe('Dann siehst du es auch in deiner App Audiobookshelf.');
	});

	it('turns the button into a spinner while unlocking is on its way', () => {
		const actions = bookActions(
			locked({ unlocking: true, problem: { key: 'portal.book.failed' } })
		);
		// The words stay under the spinner, so that the button keeps its width.
		expect(actions).toMatchObject({ cta: 'unlocking', label: 'portal.book.unlock' });
		// An old problem goes away with the new attempt.
		expect(say(actions.hint)).toBe('Dann siehst du es auch in deiner App Audiobookshelf.');
	});

	it('says what went wrong instead of the hint, without a second button', () => {
		const actions = bookActions(
			locked({ problem: { text: 'Das Buch ist nicht in der Bibliothek, frag es an' } })
		);
		expect(actions.cta).toBe('unlock');
		expect(say(actions.hint)).toBe('Das Buch ist nicht in der Bibliothek, frag es an');
	});

	it('shows the word to someone who may not request, never a link', () => {
		const actions = bookActions(locked({ mayRequest: false, listen: true }));
		expect(actions).toMatchObject({ cta: 'state', label: null, hint: [], journey: true });
	});

	it('offers "Jetzt hören" once unlocked, with the minute Audiobookshelf may take', () => {
		const actions = bookActions(
			situation({ standing: standing({ owned: true }), listen: true, unlocked: true })
		);
		expect(actions).toMatchObject({ cta: 'listen', label: 'portal.listen' });
		expect(say(actions.hint)).toBe(
			'Öffnet die App Audiobookshelf. Es kann eine Minute dauern, bis es dort erscheint.'
		);
	});

	it('says that it is unlocked where no link is known', () => {
		const actions = bookActions(situation({ standing: standing({ owned: true }), unlocked: true }));
		expect(actions).toMatchObject({ cta: 'state', label: null });
		expect(say(actions.hint)).toBe(
			'Freigeschaltet. Es kann eine Minute dauern, bis es in deiner App Audiobookshelf erscheint.'
		);
	});
});

describe('openStanding', () => {
	it('keeps open states and drops ended ones', () => {
		const waiting = standing({ status: 'awaiting_approval' });
		expect(openStanding(waiting)).toBe(waiting);
		expect(openStanding(standing({ status: 'rejected' }))).toBeNull();
		expect(openStanding(null)).toBeNull();
	});
});

describe('sentenceText', () => {
	it('reads a text of the app with its values, and one in words as it is', () => {
		expect(
			sentenceText({ key: 'portal.book.releaseOn', params: { date: '1. Mai 2027' } }, de)
		).toBe('Erscheint am 1. Mai 2027.');
		expect(sentenceText({ text: 'Das Hörbuch ist schon angefragt.' }, de)).toBe(
			'Das Hörbuch ist schon angefragt.'
		);
	});
});

describe('bookActions with a question to the person', () => {
	const asked = standing({ status: 'searching', asksYou: true });

	it('shows the question with its two answers, and nothing else', () => {
		const actions = bookActions(
			situation({ standing: asked, withdrawable: true, notify: true, question: question() })
		);
		expect(actions).toEqual({
			cta: 'answer',
			label: null,
			hint: [],
			save: false,
			withdraw: false,
			fold: false,
			journey: true,
			ask: { light: 'yes', field: false, busy: null },
			thanks: null,
			change: false,
			offer: true
		});
	});

	it('asks for every reason the same way, an admin asks while the request waits', () => {
		const waiting = standing({ status: 'awaiting_approval', asksYou: true });
		for (const reason of [
			'other_language',
			'not_released',
			'in_library',
			'long_not_found',
			'audio_drama_only',
			'other_narrator',
			'collection_only'
		] as const) {
			const actions = bookActions(situation({ standing: waiting, question: question({ reason }) }));
			expect(actions.cta).toBe('answer');
			expect(actions.ask).toEqual({ light: 'yes', field: false, busy: null });
			expect(actions.journey).toBe(true);
		}
	});

	it('opens a text field for an own question, and sends from the light button', () => {
		const own = question({ reason: 'own_question' });
		expect(bookActions(situation({ standing: asked, question: own })).ask).toEqual({
			light: 'yes',
			field: false,
			busy: null
		});
		expect(bookActions(situation({ standing: asked, question: own, writing: true })).ask).toEqual({
			light: 'send',
			field: true,
			busy: null
		});
		// Only the own question has a text field.
		expect(
			bookActions(situation({ standing: asked, question: question(), writing: true })).ask
		).toEqual({ light: 'yes', field: false, busy: null });
	});

	it('asks over a request that is not possible right now, without the four steps', () => {
		// "Geht gerade nicht": the request ended, the question offers to keep the book in mind.
		const ended = standing({ status: 'rejected', asksYou: true });
		const actions = bookActions(
			situation({ standing: ended, mine: false, question: question({ reason: 'not_possible' }) })
		);
		expect(actions).toMatchObject({
			cta: 'answer',
			ask: { light: 'yes', field: false, busy: null },
			save: false,
			fold: false,
			journey: false
		});
		// Also when the book knows no request at all (the request is not on the book any more).
		expect(bookActions(situation({ question: question({ reason: 'not_possible' }) })).cta).toBe(
			'answer'
		);
	});

	it('waits for an answer on its way, and says what went wrong after it', () => {
		const busy = bookActions(situation({ standing: asked, question: question(), answering: 'no' }));
		expect(busy.ask?.busy).toBe('no');
		expect(busy.hint).toEqual([]);
		const failed = bookActions(
			situation({ standing: asked, question: question(), problem: { key: 'error.network' } })
		);
		expect(failed.cta).toBe('answer');
		expect(say(failed.hint)).toBe('AudioARR ist nicht erreichbar.');
	});

	it('thanks after the answer while it can change, then says where the request stands', () => {
		const answered = question({ open: false, answer: 'yes', canChange: true });
		const going = standing({ status: 'searching' });
		const actions = bookActions(
			situation({ standing: going, withdrawable: true, question: answered })
		);
		expect(actions).toMatchObject({
			cta: 'requested',
			label: 'portal.book.requested',
			hint: [],
			withdraw: true,
			thanks: 'yes',
			change: true,
			ask: null,
			// The request is for what the yes accepted: the facts keep saying what was offered.
			offer: true,
			journey: true
		});
		// Once the answer can no longer change, the request's own sentence comes back.
		const settled = bookActions(
			situation({ standing: going, question: { ...answered, canChange: false } })
		);
		expect(settled).toMatchObject({ thanks: null, change: false });
		expect(say(settled.hint)).toBe('Wir melden uns, sobald du es hören kannst.');
		// After a no the request waits for what it asked for: the book's own facts.
		const declined = bookActions(
			situation({ standing: going, question: { ...answered, answer: 'no' } })
		);
		expect(declined).toMatchObject({ thanks: 'no', offer: false });
	});

	it('thanks for a no that ended the request, and offers to ask again', () => {
		const ended = standing({ status: 'cancelled' });
		const actions = bookActions(
			situation({
				standing: ended,
				question: question({ reason: 'not_released', open: false, answer: 'no', canChange: true })
			})
		);
		expect(actions).toMatchObject({
			cta: 'request',
			save: true,
			fold: true,
			hint: [],
			thanks: 'no',
			change: true
		});
	});

	it('thanks with "Jetzt hören" once the book from the library is taken', () => {
		const actions = bookActions(
			situation({
				standing: standing({ status: 'fulfilled' }),
				listen: true,
				question: question({ reason: 'in_library', open: false, answer: 'yes', canChange: true })
			})
		);
		expect(actions).toMatchObject({
			cta: 'listen',
			label: 'portal.listen',
			hint: [],
			thanks: 'yes',
			change: true
		});
	});

	it('says a problem before the thanks, and drops them once the person asks again', () => {
		const answered = question({ open: false, answer: 'no', canChange: true });
		const failed = bookActions(
			situation({ question: answered, problem: { key: 'portal.book.failed' } })
		);
		expect(failed.thanks).toBeNull();
		expect(say(failed.hint)).toBe('Das hat nicht geklappt. Versuch es gleich noch einmal.');
		expect(bookActions(situation({ question: answered, busy: true }))).toMatchObject({
			cta: 'busy',
			thanks: null,
			change: false
		});
	});
});
