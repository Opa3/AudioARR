import { beforeEach, describe, expect, it } from 'vitest';
import type { WishRef } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import type { RecapItem } from '#lib/api/recap.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { translate, type Locale } from '#lib/i18n/translate.ts';
import {
	cardTiming,
	isWithdrawn,
	mergeItems,
	offerRequest,
	storyCard,
	type CardInput
} from './cards.ts';

// Thursday, 26 November 2026, 09:30 in Berlin.
const NOW = Date.parse('2026-11-26T08:30:00Z');

function book(id: number, title: string, author: string | null = 'Marc-Uwe Kling') {
	return {
		id,
		title,
		subtitle: null,
		language: 'de' as const,
		authors: author ? [{ id: 1, name: author }] : [],
		series: [],
		cover_url: `/covers/${id}.jpg`,
		asin: `B0DE00000${id}`
	};
}

function item(change: Partial<RecapItem> & Pick<RecapItem, 'kind'>): RecapItem {
	return {
		key: `${change.kind}:7`,
		occurred_at: '2026-11-26T06:00:00Z',
		title: 'Die Känguru-Chroniken',
		wish: { id: 7, status: 'searching', mine: true },
		book: book(1, 'Die Känguru-Chroniken'),
		series: null,
		progress: null,
		step: null,
		question: null,
		offer: null,
		...change
	};
}

function question(change: Partial<Question> = {}): Question {
	return {
		id: 3,
		wish_id: 7,
		request_id: 7,
		reason: 'abridged_only',
		state: 'open',
		asked_by: 'audioarr',
		asked_by_login: null,
		text: null,
		params: { runtime_minutes: 360 },
		title: 'Die Känguru-Chroniken',
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-26T06:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: false,
		...change
	};
}

const progress = {
	stage: 'downloading' as const,
	hint: null,
	percent: 40,
	eta_seconds: null,
	next_search_at: null,
	release_date: null,
	library_url: null,
	volumes: null
};

function input(change: Partial<CardInput> & Pick<CardInput, 'item'>, locale: Locale = 'de') {
	return {
		question: change.item.question,
		requested: null,
		justRequested: false,
		withdrawn: false,
		approval: true,
		now: NOW,
		locale,
		translate: (key: Parameters<typeof translate>[1], params?: Parameters<typeof translate>[2]) =>
			translate(locale, key, params),
		timeZone: 'Europe/Berlin',
		...change
	} satisfies CardInput;
}

const offer = item({
	kind: 'offer',
	key: 'offer:2',
	title: 'Die Känguru-Apokryphen',
	wish: null,
	book: book(2, 'Die Känguru-Apokryphen'),
	offer: {
		series: {
			id: 4,
			name: 'Die Känguru-Werke',
			language: 'de',
			position: '4',
			is_primary: true
		},
		position: '4',
		requested: 'Die Känguru-Chroniken'
	}
});

beforeEach(() => {
	i18n.locale = 'de';
});

describe('a book that arrived', () => {
	it('says since when it is in Audiobookshelf and links to it', () => {
		const card = storyCard(
			input({
				item: item({
					kind: 'ready',
					wish: { id: 7, status: 'fulfilled', mine: true },
					progress: { ...progress, stage: 'available', library_url: 'https://abs.example/item/1' }
				})
			})
		);
		expect(card).toMatchObject({
			kind: 'ready',
			caption: 'Bereit zum Hören',
			word: 'Bereit zum Hören',
			dot: 'ok',
			title: 'Die Känguru-Chroniken',
			cover: '/covers/1.jpg',
			text: { lead: null, text: 'Seit heute in Audiobookshelf. Viel Spaß beim Hören.' },
			actions: [{ kind: 'listen', href: 'https://abs.example/item/1' }],
			bar: null,
			asks: false
		});
	});

	it('offers no button without a link, also for a request someone else made', () => {
		const card = storyCard(
			input({
				item: item({
					kind: 'ready',
					occurred_at: '2026-11-23T08:00:00Z',
					wish: { id: 7, status: 'fulfilled', mine: false }
				})
			})
		);
		expect(card.actions).toEqual([]);
		expect(card.text.text).toBe('Seit Montag in Audiobookshelf. Viel Spaß beim Hören.');
	});
});

describe('a question', () => {
	it('asks and offers both answers, waiting for them', () => {
		const card = storyCard(input({ item: item({ kind: 'question', question: question() }) }));
		expect(card).toMatchObject({
			kind: 'question',
			caption: 'Frage an dich',
			word: 'Frage an dich',
			dot: 'warn',
			text: {
				lead: null,
				text: 'Ungekürzt gibt es das Hörbuch noch nicht. Ist die gekürzte Fassung (6 Std.) auch okay?'
			},
			actions: [
				{ kind: 'yes', label: 'Ja, gekürzt' },
				{ kind: 'no', label: 'Nein, lieber warten' }
			],
			asks: true
		});
		expect(card.question?.id).toBe(3);
		expect(cardTiming(card)).toEqual({ summary: false, asks: true });
	});

	it('thanks after an answer given in this tab, and lets it change while it can', () => {
		const open = item({ kind: 'question', question: question() });
		const answered = question({ state: 'answered', answer: 'no', can_change: true });
		const card = storyCard(input({ item: open, question: answered }));
		expect(card).toMatchObject({
			kind: 'answered',
			caption: 'Beantwortet',
			word: 'Beantwortet',
			dot: 'info',
			text: {
				lead: 'Danke!',
				text: 'Wir warten auf die ungekürzte Fassung und sagen dir Bescheid.'
			},
			actions: [{ kind: 'change' }],
			asks: false
		});
		const fixed = storyCard(input({ item: open, question: { ...answered, can_change: false } }));
		expect(fixed.actions).toEqual([]);
	});

	it('does not say "Danke!" twice', () => {
		const own = question({ reason: 'own_question', asked_by: 'admin', text: 'Auch gekürzt?' });
		const card = storyCard(
			input({
				item: item({ kind: 'question', question: own }),
				question: { ...own, state: 'answered', answer: 'no' }
			})
		);
		expect(card.text).toEqual({ lead: null, text: 'Danke, der Admin entscheidet.' });
	});

	it('words the button of an admin’s own question as “Antworten”', () => {
		const own = question({ reason: 'own_question', asked_by: 'admin', text: 'Auch gekürzt?' });
		const card = storyCard(input({ item: item({ kind: 'question', question: own }) }));
		expect(card.actions).toEqual([
			{ kind: 'yes', label: 'Antworten' },
			{ kind: 'no', label: 'Ist mir egal' }
		]);
	});
});

describe('a request on its way', () => {
	it('says an admin approved it only where an admin approves', () => {
		const moving = item({ kind: 'progress', wish: { id: 7, status: 'downloading' }, progress });
		const approved = storyCard(input({ item: moving }));
		expect(approved).toMatchObject({
			kind: 'progress',
			caption: 'Wird besorgt',
			word: 'Wird besorgt',
			dot: 'info',
			text: { lead: null, text: 'Ein Admin hat freigegeben. AudioARR besorgt es gerade.' },
			actions: [],
			bar: ['done', 'done', 'now', 'todo']
		});
		expect(storyCard(input({ item: moving, approval: false })).text.text).toBe(
			'AudioARR besorgt es gerade.'
		);
	});

	it('says the search goes on every day while nothing was found', () => {
		const lost = item({
			kind: 'not_found',
			wish: { id: 7, status: 'not_found' },
			progress: { ...progress, stage: 'searching', hint: 'not_found' }
		});
		const card = storyCard(input({ item: lost }));
		expect(card).toMatchObject({
			kind: 'not_found',
			caption: 'Noch nicht gefunden',
			dot: 'info',
			text: {
				text: 'Wir haben es noch nirgends gefunden und suchen jeden Tag weiter. Du musst nichts tun.'
			},
			bar: ['done', 'done', 'now', 'todo']
		});
		const later = storyCard(
			input({ item: lost, question: question({ state: 'answered', answer: 'no' }) })
		);
		expect(later.text.text).toBe(
			'Die ungekürzte Fassung gibt es noch nicht. Wir suchen jeden Tag weiter, du musst nichts tun.'
		);
	});

	it('says it was withdrawn in this tab, before anything else', () => {
		const moving = item({ kind: 'progress', wish: { id: 7, status: 'downloading' }, progress });
		const card = storyCard(input({ item: moving, withdrawn: true }));
		expect(card).toMatchObject({
			kind: 'withdrawn',
			caption: 'Zurückgezogen',
			word: 'Zurückgezogen',
			dot: 'paper',
			text: { lead: null, text: 'Du hast die Anfrage zurückgezogen.' },
			actions: [],
			bar: null,
			asks: false
		});
		expect(isWithdrawn(moving, new Set([7]))).toBe(true);
		expect(isWithdrawn(offer, new Set([7]))).toBe(false);
	});
});

describe('a new volume of a series', () => {
	it('offers it by its number, waiting for an answer', () => {
		const card = storyCard(input({ item: offer }));
		expect(card).toMatchObject({
			kind: 'offer',
			caption: 'Neu für dich',
			word: 'Neu von Marc-Uwe Kling',
			dot: 'paper',
			title: 'Die Känguru-Apokryphen',
			text: {
				lead: null,
				text: 'Du hast „Die Känguru-Chroniken“ angefragt. Möchtest du auch Band 4?'
			},
			actions: [{ kind: 'request' }, { kind: 'dismiss' }],
			asks: true
		});
	});

	it('offers it by its title without a number, and without an author', () => {
		const card = storyCard(
			input({
				item: {
					...offer,
					book: book(2, 'Die Känguru-Apokryphen', null),
					offer: offer.offer && { ...offer.offer, position: null }
				}
			})
		);
		expect(card.word).toBe('Neu für dich');
		expect(card.text.text).toBe(
			'Du hast „Die Känguru-Chroniken“ angefragt. Möchtest du auch „Die Känguru-Apokryphen“?'
		);
	});

	it('says it was requested, with “Rückgängig” right after', () => {
		const requested: WishRef = { id: 9, status: 'awaiting_approval', mine: true };
		const card = storyCard(input({ item: offer, requested, justRequested: true }));
		expect(card).toMatchObject({
			kind: 'requested',
			caption: 'Neu für dich',
			word: 'Neu von Marc-Uwe Kling',
			text: { lead: 'Angefragt.', text: 'Ein Admin gibt es frei.' },
			actions: [{ kind: 'undo' }],
			bar: ['done', 'now', 'todo', 'todo'],
			asks: false,
			requested
		});
	});

	it('says it was requested before, without an admin where none approves', () => {
		const card = storyCard(
			input({
				item: offer,
				requested: { id: 9, status: 'searching', mine: true },
				approval: false
			})
		);
		expect(card.text).toEqual({
			lead: 'Schon angefragt.',
			text: 'Du bekommst eine Nachricht, sobald du es hören kannst.'
		});
		expect(card.actions).toEqual([]);
		expect(card.bar).toEqual(['done', 'done', 'now', 'todo']);
	});

	it('finds the request made from its card, else one this tab knows of the book', () => {
		const made = new Map([['offer:2', { id: 9, status: 'awaiting_approval' as const }]]);
		const known = new Map<string, WishRef | null>([
			['B0DE000002', { id: 10, status: 'searching', mine: true }]
		]);
		expect(offerRequest(offer, made, known)).toEqual({
			requested: { id: 9, status: 'awaiting_approval' },
			justRequested: true
		});
		expect(offerRequest(offer, new Map(), known)).toEqual({
			requested: { id: 10, status: 'searching', mine: true },
			justRequested: false
		});
		for (const wish of [
			null,
			{ id: 10, status: 'searching' as const, mine: false },
			{ id: 10, status: 'cancelled' as const, mine: true },
			{ id: 10, status: 'fulfilled' as const, mine: true }
		]) {
			const other = new Map<string, WishRef | null>([['B0DE000002', wish]]);
			expect(offerRequest(offer, new Map(), other).requested).toBeNull();
		}
		expect(offerRequest({ ...offer, book: null }, new Map(), known).requested).toBeNull();
	});

	it('reads in English too', () => {
		const card = storyCard(input({ item: offer }, 'en'));
		expect(card.word).toBe('New from Marc-Uwe Kling');
		expect(card.text.text).toBe(
			'You requested “Die Känguru-Chroniken”. Would you like volume 4 too?'
		);
	});
});

describe('the summary for the clock', () => {
	it('is the card without an item', () => {
		expect(cardTiming(null)).toEqual({ summary: true, asks: false });
	});
});

describe('the items after a reload', () => {
	const ready = item({ kind: 'ready', key: 'ready:1', wish: { id: 1, status: 'fulfilled' } });
	const moving = item({
		kind: 'progress',
		key: 'progress:7',
		wish: { id: 7, status: 'searching' }
	});
	const lost = item({
		kind: 'not_found',
		key: 'not_found:8',
		wish: { id: 8, status: 'not_found' }
	});
	const asked = item({
		kind: 'question',
		key: 'question:3',
		wish: { id: 7, status: 'searching' },
		question: question()
	});
	const answered = { ...asked, question: question({ state: 'answered', answer: 'yes' }) };
	const none = { withdrawn: new Set<number>(), requestOf: () => null };
	const withdrawn = (...ids: number[]) => ({ ...none, withdrawn: new Set(ids) });
	const keysOf = (items: RecapItem[]) => items.map((entry) => entry.key);

	it('keep a request withdrawn here in its place', () => {
		const merged = mergeItems([ready, moving, lost, offer], [ready, lost, offer], withdrawn(7));
		expect(keysOf(merged)).toEqual(['ready:1', 'progress:7', 'not_found:8', 'offer:2']);
	});

	it('are the server’s otherwise', () => {
		expect(keysOf(mergeItems([ready, moving], [ready], none))).toEqual(['ready:1']);
		expect(mergeItems([], [lost, offer], withdrawn(7))).toEqual([lost, offer]);
		// An open question the server no longer sends was answered elsewhere: it goes.
		expect(keysOf(mergeItems([asked], [lost], none))).toEqual(['not_found:8']);
	});

	it('take what the server says when it sends the request again', () => {
		const again = { ...moving, key: 'question:5', kind: 'question' as const };
		expect(keysOf(mergeItems([moving], [again], withdrawn(7)))).toEqual(['question:5']);
	});

	it('go to the end when no later kind follows', () => {
		expect(keysOf(mergeItems([lost], [ready], withdrawn(8)))).toEqual(['ready:1', 'not_found:8']);
	});

	it('keep a question answered here in its place of the request the server now sends otherwise', () => {
		const behind = item({
			kind: 'not_found',
			key: 'not_found:7',
			wish: { id: 7, status: 'searching' }
		});
		const merged = mergeItems([ready, answered, lost], [ready, lost, behind], none);
		expect(keysOf(merged)).toEqual(['ready:1', 'question:3', 'not_found:8']);
		expect(merged[1]).toBe(answered);
	});

	it('let news of the same request go before a question answered here', () => {
		const arrived = item({ kind: 'ready', key: 'ready:7', wish: { id: 7, status: 'fulfilled' } });
		const another = { ...asked, key: 'question:9', question: question({ id: 9 }) };
		expect(keysOf(mergeItems([answered], [arrived], none))).toEqual(['ready:7']);
		expect(keysOf(mergeItems([answered], [another], none))).toEqual(['question:9']);
		// The same question open again (the answer was taken back): the server's.
		expect(mergeItems([answered], [asked], none)).toEqual([asked]);
	});

	it('keep an offer whose book was requested here, without the request under its own key', () => {
		const made = { id: 12, status: 'searching' as const, mine: true };
		const fetching = item({ kind: 'progress', key: 'progress:12', wish: made });
		const requested = {
			...none,
			requestOf: (entry: RecapItem) => (entry.key === 'offer:2' ? made : null)
		};
		expect(keysOf(mergeItems([ready, offer], [ready, fetching], requested))).toEqual([
			'ready:1',
			'offer:2'
		]);
		// Not requested here: the book was taken otherwise, and the offer goes.
		expect(keysOf(mergeItems([ready, offer], [ready], none))).toEqual(['ready:1']);
	});
});
