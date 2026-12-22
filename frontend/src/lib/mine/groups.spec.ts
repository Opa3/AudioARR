import { describe, expect, it } from 'vitest';
import type { WishStatus } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import type { WatchlistItem } from '#lib/api/watchlist.ts';
import type { RequestProgress, Wish } from '#lib/api/wishes.ts';
import { translate } from '#lib/i18n/translate.ts';
import { arrivedAt, mineGroups, questionCards, READY_DAYS, type MineInput } from './groups.ts';

const NOW = Date.parse('2026-11-26T12:00:00Z');
const daysAgo = (days: number): string => new Date(NOW - days * 86_400_000).toISOString();

function wish(id: number, status: WishStatus, changes: Partial<Wish> = {}): Wish {
	return {
		id,
		status,
		status_message: null,
		language: 'de',
		book: null,
		series: null,
		edition_id: null,
		parent_id: null,
		quality_profile_id: null,
		requested_by: 'mia',
		last_searched_at: null,
		fulfilled_at: null,
		created_at: daysAgo(40 - id),
		updated_at: daysAgo(1),
		actions: [],
		volumes: [],
		replaces: null,
		progress: null,
		question: null,
		...changes
	} as Wish;
}

function question(id: number, requestId: number, changes: Partial<Question> = {}): Question {
	return {
		id,
		wish_id: requestId,
		request_id: requestId,
		reason: 'abridged_only',
		state: 'open',
		asked_by: 'audioarr',
		asked_by_login: null,
		text: null,
		params: {},
		title: `Buch ${requestId}`,
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: daysAgo(2),
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: false,
		...changes
	};
}

function bookmark(id: number, changes: Partial<WatchlistItem> = {}): WatchlistItem {
	return {
		id,
		book: {
			id,
			title: `Gemerkt ${id}`,
			authors: [],
			language: 'de',
			release_date: null,
			asin: `B0SAVED00${id}`,
			cover_url: null,
			series: null,
			position: null
		},
		state: 'released',
		request_on_release: false,
		wish_id: null,
		from_series: null,
		added_at: daysAgo(id),
		outcome: null,
		...changes
	};
}

function groups(changes: Partial<MineInput>) {
	return mineGroups({
		wishes: [],
		questions: [],
		bookmarks: [],
		now: NOW,
		locale: 'de',
		approval: true,
		...changes
	});
}

const ids = (items: { wish: Wish }[]): number[] => items.map((item) => item.wish.id);

describe('Meine Hörbücher', () => {
	it('is empty without requests, questions and bookmarks', () => {
		expect(groups({})).toMatchObject({
			questions: [],
			ready: [],
			way: [],
			saved: [],
			earlier: [],
			empty: true
		});
		expect(groups({ bookmarks: [bookmark(1)] }).empty).toBe(false);
	});

	it('puts what arrived in the last 30 days first, newest first; older under "Früher"', () => {
		const fresh = wish(1, 'fulfilled', { fulfilled_at: daysAgo(2), updated_at: daysAgo(2) });
		// The import does not set the arrival yet: the last change stands in for it.
		const imported = wish(2, 'fulfilled', { updated_at: daysAgo(1) });
		const old = wish(3, 'fulfilled', { updated_at: daysAgo(READY_DAYS + 1) });
		const found = groups({ wishes: [fresh, old, imported] });
		expect(ids(found.ready)).toEqual([2, 1]);
		expect(ids(found.earlier)).toEqual([3]);
		expect(found.ready[0].standing.state).toBe('ready');
	});

	it('counts the arrival from fulfilled_at before the last change', () => {
		expect(
			arrivedAt({ fulfilled_at: '2026-01-01T00:00:00Z', updated_at: '2026-11-01T00:00:00Z' })
		).toBe('2026-01-01T00:00:00Z');
		expect(arrivedAt({ fulfilled_at: null, updated_at: '2026-11-01T00:00:00Z' })).toBe(
			'2026-11-01T00:00:00Z'
		);
		const arrivedLongAgo = wish(1, 'fulfilled', {
			fulfilled_at: daysAgo(READY_DAYS + 5),
			updated_at: daysAgo(0)
		});
		expect(ids(groups({ wishes: [arrivedLongAgo] }).earlier)).toEqual([1]);
	});

	it('is ready also while the request arrived as a whole series', () => {
		const progress = { stage: 'available', hint: null } as RequestProgress;
		const series = wish(4, 'searching', {
			series: { id: 9, name: 'Känguru', language: 'de' },
			progress
		});
		expect(ids(groups({ wishes: [series] }).ready)).toEqual([4]);
	});

	it('lists what is on its way with its step, newest request first', () => {
		const waiting = wish(1, 'awaiting_approval');
		const loading = wish(2, 'downloading');
		const missing = wish(3, 'not_found');
		const found = groups({ wishes: [waiting, loading, missing] });
		expect(ids(found.way)).toEqual([3, 2, 1]);
		const words = found.way.map((item) => {
			const text = translate('de', item.line.text, item.line.params);
			return translate('de', 'portal.mine.step', { n: item.line.step, text });
		});
		expect(words).toEqual([
			'Schritt 3 von 4: Noch nicht gefunden, wir suchen jeden Tag weiter',
			'Schritt 3 von 4: Wird besorgt',
			'Schritt 2 von 4: Wartet auf Freigabe'
		]);
		expect(found.way[2].line.parts).toEqual(['done', 'now', 'todo', 'todo']);
	});

	it('shows a request that asks the person as its question only', () => {
		const asked = wish(1, 'searching');
		const going = wish(2, 'searching');
		const found = groups({ wishes: [asked, going], questions: [question(10, 1)] });
		expect(found.questions.map((item) => item.id)).toEqual([10]);
		expect(ids(found.way)).toEqual([2]);
	});

	it('asks about a series for a question about one of its volumes', () => {
		const series = wish(1, 'searching', {
			series: { id: 9, name: 'Känguru', language: 'de' },
			volumes: [wish(5, 'searching', { parent_id: 1 })]
		});
		const found = groups({
			wishes: [series],
			questions: [question(10, 1, { wish_id: 5 })]
		});
		expect(found.way).toEqual([]);
		expect(found.questions).toHaveLength(1);
	});

	it('takes the open question a request carries when the list does not have it yet', () => {
		const carried = question(11, 1);
		const onVolume = question(12, 2, { wish_id: 6 });
		const asked = wish(1, 'searching', { question: carried });
		const series = wish(2, 'searching', {
			volumes: [wish(6, 'searching', { parent_id: 2, question: onVolume })]
		});
		const found = groups({ wishes: [asked, series], questions: [question(10, 3)] });
		expect(found.questions.map((item) => item.id)).toEqual([10, 11, 12]);
		expect(found.way).toEqual([]);
	});

	it('does not ask with a question already answered, whose answer can still change', () => {
		const answered = question(11, 1, { state: 'answered', answer: 'yes', can_change: true });
		const going = wish(1, 'searching', { question: answered });
		const found = groups({ wishes: [going], questions: [answered] });
		expect(found.questions).toEqual([]);
		expect(ids(found.way)).toEqual([1]);
	});

	it('keeps "Geht gerade nicht" with an open question out of "Früher"', () => {
		const notPossible = wish(1, 'rejected');
		const withdrawn = wish(2, 'cancelled', { updated_at: daysAgo(3) });
		const legacy = wish(3, 'rejected', { updated_at: daysAgo(5) });
		const found = groups({
			wishes: [notPossible, withdrawn, legacy],
			questions: [question(10, 1, { reason: 'not_possible' })]
		});
		expect(found.questions.map((item) => item.id)).toEqual([10]);
		expect(ids(found.earlier)).toEqual([2, 3]);
		expect(found.earlier.map((item) => item.standing?.state)).toEqual([
			'cancelled',
			'not_possible'
		]);
	});

	it('leaves out volumes and upgrades', () => {
		const volume = wish(1, 'searching', { parent_id: 7 });
		const upgrade = wish(2, 'searching', {
			replaces: { library_item_id: 3, path: '/x', quality: 'MP3' }
		});
		expect(groups({ wishes: [volume, upgrade] }).empty).toBe(true);
	});

	it('shows the bookmarked books, newest first, not the books of followed series', () => {
		const found = groups({
			bookmarks: [
				bookmark(3),
				bookmark(1),
				bookmark(2, { from_series: 'Die Känguru-Werke' }),
				bookmark(4, { book: { ...bookmark(4).book, asin: null } })
			]
		});
		expect(found.saved.map((item) => item.id)).toEqual([1, 3]);
	});
});

describe('questionCards', () => {
	const open = (id: number) => question(id, id);
	const answered = (id: number) =>
		question(id, id, { state: 'answered', answer: 'yes', can_change: true });

	it('keeps the order of the cards, and adds new questions at the end', () => {
		const cards = questionCards([open(1), open(2)], [open(3), open(2), open(1)], new Map());
		expect(cards.map((card) => card.id)).toEqual([1, 2, 3]);
	});

	it('keeps a thank-you card where its question stood, after the list lost it', () => {
		const thanks = answered(1);
		const cards = questionCards([open(1), open(2)], [open(2)], new Map([[1, thanks]]));
		expect(cards).toEqual([thanks, open(2)]);
	});

	it('drops a question that went away without an answer here', () => {
		expect(questionCards([open(1), open(2)], [open(2)], new Map())).toEqual([open(2)]);
	});

	it('shows a question asked again (answer taken back) as open in its place', () => {
		const again = open(1);
		expect(questionCards([answered(1), open(2)], [again, open(2)], new Map())).toEqual([
			again,
			open(2)
		]);
	});
});
