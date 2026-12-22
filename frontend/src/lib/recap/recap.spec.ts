import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Recap, RecapItem } from '#lib/api/recap.ts';
import { forgetWishes, knownWishes, rememberWish, withdrawnHere } from '#lib/book/known.svelte.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { answering, leaveMine } from '#lib/mine/answering.svelte.ts';
import { toast } from '#lib/portal/toast.svelte.ts';
import {
	cardFor,
	cardShown,
	circleSeen,
	dismissOffer,
	forgetRecap,
	holdRecap,
	leftToMine,
	noteQuestion,
	recap,
	reloadRecap,
	requestOffer,
	settleOffers,
	storyEnded,
	summaryReached,
	undoOffer,
	visitRecap
} from './recap.svelte.ts';
import { seenStorageKey } from './seen.ts';

type Answer = () => Response;

function answer(body: unknown, status = 200): Answer {
	return () =>
		new Response(status === 204 ? null : JSON.stringify(body), {
			status,
			headers: { 'Content-Type': 'application/json' }
		});
}

/** The server, by "METHOD path"; something not listed answers 599. */
function serve(routes: Record<string, Answer | Answer[]>) {
	const calls: { key: string; body: unknown }[] = [];
	const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
		const key = `${init.method ?? 'GET'} ${url}`;
		calls.push({ key, body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined });
		const route = routes[key];
		const found = Array.isArray(route) ? route.shift() : route;
		return (found ?? answer({ detail: `unexpected ${key}` }, 599))();
	});
	vi.stubGlobal('fetch', fetchMock);
	return calls;
}

function storage() {
	const values = new Map<string, string>();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => values.get(key) ?? null,
		setItem: (key: string, value: string) => void values.set(key, value),
		removeItem: (key: string) => void values.delete(key)
	});
	return values;
}

const SINCE = '2026-11-20T17:00:00Z';
const UNTIL = '2026-11-26T08:30:00Z';

function item(
	id: number,
	kind: RecapItem['kind'] = 'progress',
	at = '2026-11-25T10:00:00Z'
): RecapItem {
	return {
		key: `${kind}:${id}`,
		kind,
		occurred_at: at,
		title: `Buch ${id}`,
		wish: { id, status: 'searching', mine: true },
		book: null,
		series: null,
		progress: null,
		step: null,
		question: null,
		offer: null
	};
}

function recapOf(items: RecapItem[], since = SINCE, until = UNTIL): Recap {
	return { since, until, items };
}

const keys = () => recap.current?.items.map((entry) => entry.key) ?? null;

/** A recap cut at 30 days, loaded at `until`: its `since` slides along with every load. */
function cutAt(items: RecapItem[], until: string): Recap {
	const since = new Date(Date.parse(until) - 30 * 24 * 60 * 60 * 1000).toISOString();
	return recapOf(items, since, until);
}

let stored: Map<string, string>;

beforeEach(() => {
	stored = storage();
});

afterEach(() => {
	holdRecap(false);
	forgetRecap();
	forgetWishes();
	answering.answered.clear();
	vi.unstubAllGlobals();
});

describe('loading the recap', () => {
	it('loads once per visit of Entdecken', async () => {
		const calls = serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])) });

		await visitRecap('mara');

		expect(keys()).toEqual(['progress:1', 'progress:2']);
		expect(recap.loadedAt).toBeGreaterThan(0);
		expect(calls.map((call) => call.key)).toEqual(['GET /api/v1/me/recap']);
	});

	it('shows no circles when it fails, and keeps what was there on a later failure', async () => {
		serve({ 'GET /api/v1/me/recap': answer({ detail: 'down' }, 500) });
		await visitRecap('mara');
		expect(recap.current).toBeNull();

		serve({
			'GET /api/v1/me/recap': [answer(recapOf([item(1)])), answer({ detail: 'down' }, 500)]
		});
		await reloadRecap();
		await reloadRecap();
		expect(keys()).toEqual(['progress:1']);
	});

	it('loads nothing without a login', async () => {
		const calls = serve({});
		await visitRecap(null);
		expect(calls).toEqual([]);
		expect(recap.current).toBeNull();
	});

	it('waits with a reload while the story is open, and loads once it closed', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1)])) });
		await visitRecap('mara');
		const calls = serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])) });

		holdRecap(true);
		await reloadRecap();
		await reloadRecap();
		expect(calls).toEqual([]);
		expect(keys()).toEqual(['progress:1']);

		holdRecap(false);
		await vi.waitFor(() => expect(keys()).toEqual(['progress:1', 'progress:2']));
		expect(calls).toHaveLength(1);
	});

	it('keeps the old data when the story opened while a load was on its way', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1)])) });
		await visitRecap('mara');
		const calls = serve({
			'GET /api/v1/me/recap': [answer(recapOf([item(2)])), answer(recapOf([item(3)]))]
		});

		const loading = reloadRecap();
		holdRecap(true);
		await loading;
		expect(keys()).toEqual(['progress:1']);

		holdRecap(false);
		await vi.waitFor(() => expect(keys()).toEqual(['progress:3']));
		expect(calls).toHaveLength(2);
	});

	it('lets the newest load land', async () => {
		let release: () => void = () => {};
		const slow = new Promise<void>((resolve) => (release = resolve));
		const fetchMock = vi
			.fn()
			.mockImplementationOnce(async () => {
				await slow;
				return answer(recapOf([item(1)]))();
			})
			.mockImplementationOnce(async () => answer(recapOf([item(2)]))());
		vi.stubGlobal('fetch', fetchMock);

		const first = visitRecap('mara');
		await reloadRecap();
		release();
		await first;

		expect(keys()).toEqual(['progress:2']);
	});

	it('keeps a request withdrawn in this tab in its place until the cursor moves', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), item(2, 'not_found')])) });
		await visitRecap('mara');
		withdrawnHere.add(1);

		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(2, 'not_found')])) });
		await reloadRecap();
		expect(keys()).toEqual(['progress:1', 'not_found:2']);

		serve({
			'GET /api/v1/me/recap': answer(recapOf([item(2, 'not_found')], UNTIL, '2026-11-27T08:00:00Z'))
		});
		await reloadRecap();
		expect(keys()).toEqual(['not_found:2']);
	});

	it('forgets everything for another login', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1)])) });
		await visitRecap('mara');
		cardShown(item(1));
		storyEnded();
		recap.requested.set('offer:2', { id: 9, status: 'searching', mine: true });

		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1)])) });
		await visitRecap('alex');

		expect(circleSeen(item(1))).toBe(false);
		expect(recap.requested.size).toBe(0);
		expect(stored.has(seenStorageKey('mara'))).toBe(true);
	});
});

describe('seen circles', () => {
	it('turn grey when the story closes, not while it is open', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])) });
		await visitRecap('mara');

		cardShown(item(1));
		expect(circleSeen(item(1))).toBe(false);
		storyEnded();

		expect(circleSeen(item(1))).toBe(true);
		expect(circleSeen(item(2))).toBe(false);
	});

	it('stay grey on the next visit in this browser, until a newer event comes', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])) });
		await visitRecap('mara');
		cardShown(item(1));
		storyEnded();
		expect(JSON.parse(stored.get(seenStorageKey('mara')) ?? '{}')).toEqual({
			since: SINCE,
			keys: { 'progress:1': '2026-11-25T10:00:00Z' }
		});

		// A new tab: nothing in memory, only what the browser kept.
		forgetRecap();
		serve({
			'GET /api/v1/me/recap': answer(
				recapOf([item(1), item(2), item(3, 'progress', '2026-11-26T07:00:00Z')])
			)
		});
		await visitRecap('mara');
		expect(circleSeen(item(1))).toBe(true);
		expect(circleSeen(item(2))).toBe(false);

		serve({
			'GET /api/v1/me/recap': answer(recapOf([item(1, 'progress', '2026-11-26T08:00:00Z')]))
		});
		await reloadRecap();
		expect(circleSeen(recap.current!.items[0])).toBe(false);
	});

	it('stay grey while the recap is cut at 30 days and its start slides from load to load', async () => {
		serve({
			'GET /api/v1/me/recap': answer(cutAt([item(1), item(2)], '2026-11-26T08:30:00.429Z'))
		});
		await visitRecap('mara');
		cardShown(item(1));
		storyEnded();
		withdrawnHere.add(2);

		serve({ 'GET /api/v1/me/recap': answer(cutAt([item(1)], '2026-11-26T08:30:03.867Z')) });
		await reloadRecap();
		expect(circleSeen(item(1))).toBe(true);
		expect(keys()).toEqual(['progress:1', 'progress:2']);

		// A new tab: only what the browser kept.
		forgetRecap();
		serve({
			'GET /api/v1/me/recap': answer(cutAt([item(1), item(3)], '2026-11-26T09:10:00.001Z'))
		});
		await visitRecap('mara');
		expect(circleSeen(item(1))).toBe(true);
		expect(circleSeen(item(3))).toBe(false);
		expect(stored.has(seenStorageKey('mara'))).toBe(true);
	});

	it('start afresh when the cursor moved on another device', async () => {
		stored.set(
			seenStorageKey('mara'),
			JSON.stringify({ since: SINCE, keys: { 'progress:1': '2026-11-25T10:00:00Z' } })
		);
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1)], '2026-11-25T12:00:00Z')) });

		await visitRecap('mara');

		expect(circleSeen(item(1))).toBe(false);
		expect(stored.has(seenStorageKey('mara'))).toBe(false);
	});
});

describe('the cursor', () => {
	it('moves once the summary shows and every item was seen', async () => {
		const calls = serve({
			'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])),
			'POST /api/v1/me/recap/seen': answer(null, 204)
		});
		await visitRecap('mara');

		cardShown(item(2));
		await summaryReached();
		expect(calls.map((call) => call.key)).not.toContain('POST /api/v1/me/recap/seen');

		cardShown(item(1));
		await summaryReached();
		await summaryReached();
		await leftToMine();
		const marks = calls.filter((call) => call.key === 'POST /api/v1/me/recap/seen');
		expect(marks).toEqual([{ key: 'POST /api/v1/me/recap/seen', body: { until: UNTIL } }]);

		storyEnded();
		expect(stored.has(seenStorageKey('mara'))).toBe(false);
		// Grey until the next load, which starts at the new cursor.
		expect(circleSeen(item(1))).toBe(true);
	});

	it('counts what an earlier story showed in this browser', async () => {
		const calls = serve({
			'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])),
			'POST /api/v1/me/recap/seen': answer(null, 204)
		});
		await visitRecap('mara');
		cardShown(item(1));
		storyEnded();

		cardShown(item(2));
		await summaryReached();

		expect(calls.map((call) => call.key)).toContain('POST /api/v1/me/recap/seen');
	});

	it('moves on “Zu meinen Hörbüchern” whatever was seen', async () => {
		const calls = serve({
			'GET /api/v1/me/recap': answer(recapOf([item(1), item(2)])),
			'POST /api/v1/me/recap/seen': answer(null, 204)
		});
		await visitRecap('mara');

		await leftToMine();

		expect(calls.map((call) => call.key)).toContain('POST /api/v1/me/recap/seen');
	});

	it('keeps the seen keys when it does not move, and tries again later', async () => {
		const calls = serve({
			'GET /api/v1/me/recap': answer(recapOf([item(1)])),
			'POST /api/v1/me/recap/seen': [answer({ detail: 'down' }, 500), answer(null, 204)]
		});
		await visitRecap('mara');
		cardShown(item(1));
		await summaryReached();
		storyEnded();
		expect(stored.has(seenStorageKey('mara'))).toBe(true);

		await leftToMine();

		expect(calls.filter((call) => call.key === 'POST /api/v1/me/recap/seen')).toHaveLength(2);
		expect(stored.has(seenStorageKey('mara'))).toBe(false);
	});
});

describe('what the person did here', () => {
	const NOW = Date.parse(UNTIL);
	const open = {
		id: 3,
		wish_id: 1,
		request_id: 1,
		reason: 'abridged_only' as const,
		state: 'open' as const,
		asked_by: 'audioarr' as const,
		asked_by_login: null,
		text: null,
		params: {},
		title: 'Buch 1',
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-25T10:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: true
	};
	const answered = { ...open, state: 'answered' as const, answer: 'yes' as const };
	const asking: RecapItem = { ...item(1, 'question'), key: 'question:3', question: open };
	/** The server sends the request otherwise once its question is answered. */
	const behind = item(1, 'not_found');

	beforeEach(() => {
		i18n.locale = 'de';
	});

	it('keeps an answered question in its circle, grey, after the reload and another tab', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([asking, item(2)])) });
		await visitRecap('mara');
		cardShown(asking);
		answering.answered.set(3, answered);
		noteQuestion(answered);
		storyEnded();

		serve({ 'GET /api/v1/me/recap': answer(recapOf([behind, item(2)])) });
		await reloadRecap();
		expect(keys()).toEqual(['question:3', 'progress:2']);
		expect(circleSeen(recap.current!.items[0])).toBe(true);

		// "Meine Hörbücher" and back: the answers of this tab are gone, the circle keeps its word.
		leaveMine();
		await reloadRecap();
		expect(keys()).toEqual(['question:3', 'progress:2']);
		expect(cardFor(recap.current!.items[0], NOW)).toMatchObject({
			kind: 'answered',
			caption: 'Beantwortet'
		});
	});

	it('keeps a question answered elsewhere in this tab, as the reload finds it', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([asking])) });
		await visitRecap('mara');
		answering.answered.set(3, answered);

		serve({ 'GET /api/v1/me/recap': answer(recapOf([behind])) });
		await reloadRecap();

		expect(keys()).toEqual(['question:3']);
	});

	it('asks again once the answer was taken back in the story', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([asking])) });
		await visitRecap('mara');
		noteQuestion(answered);
		expect(recap.current!.items[0].question?.answer).toBe('yes');

		noteQuestion(open);

		expect(recap.current!.items[0].question?.answer).toBeNull();
		serve({ 'GET /api/v1/me/recap': answer(recapOf([behind])) });
		await reloadRecap();
		expect(keys()).toEqual(['not_found:1']);
	});

	it('keeps an offer requested here, not the request under its own key', async () => {
		const offered: RecapItem = {
			...item(4, 'offer'),
			wish: null,
			book: {
				id: 40,
				title: 'Die Känguru-Apokryphen',
				subtitle: null,
				language: 'de',
				authors: [],
				series: [],
				cover_url: null,
				asin: 'B0KANGURU4'
			}
		};
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), offered])) });
		await visitRecap('mara');
		rememberWish(['B0KANGURU4'], { id: 12, status: 'searching', mine: true });

		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), item(12)])) });
		await reloadRecap();

		expect(keys()).toEqual(['progress:1', 'offer:4']);
		expect(cardFor(recap.current!.items[1], NOW).text.lead).toBe('Schon angefragt.');
	});
});

describe('the card of an item', () => {
	const NOW = Date.parse(UNTIL);
	const question = {
		id: 3,
		wish_id: 1,
		request_id: 1,
		reason: 'abridged_only' as const,
		state: 'open' as const,
		asked_by: 'audioarr' as const,
		asked_by_login: null,
		text: null,
		params: {},
		title: 'Buch 1',
		book: null,
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-25T10:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: true
	};

	beforeEach(() => {
		i18n.locale = 'de';
	});

	it('follows an answer given in this tab', () => {
		const asking = { ...item(1, 'question'), question };
		expect(cardFor(asking, NOW).kind).toBe('question');

		answering.answered.set(3, { ...question, state: 'answered', answer: 'yes' });

		expect(cardFor(asking, NOW)).toMatchObject({ kind: 'answered', caption: 'Beantwortet' });
	});

	it('follows a request withdrawn here, and one made for the book of an offer', () => {
		withdrawnHere.add(1);
		expect(cardFor(item(1), NOW).caption).toBe('Zurückgezogen');

		const offered: RecapItem = {
			...item(2, 'offer'),
			wish: null,
			book: {
				id: 2,
				title: 'Buch 2',
				subtitle: null,
				language: 'de',
				authors: [],
				series: [],
				cover_url: null,
				asin: 'B0DE000002'
			}
		};
		expect(cardFor(offered, NOW).kind).toBe('offer');
		rememberWish(['B0DE000002'], { id: 9, status: 'searching', mine: true });
		expect(cardFor(offered, NOW).text.lead).toBe('Schon angefragt.');
		recap.requested.set('offer:2', { id: 9, status: 'awaiting_approval', mine: true });
		expect(cardFor(offered, NOW)).toMatchObject({
			kind: 'requested',
			text: { lead: 'Angefragt.', text: 'Ein Admin gibt es frei.' }
		});
	});
});

describe('the offer of a new volume', () => {
	const NOW = Date.parse(UNTIL);
	const offered: RecapItem = {
		...item(4, 'offer'),
		wish: null,
		book: {
			id: 40,
			title: 'Die Känguru-Apokryphen',
			subtitle: null,
			language: 'de',
			authors: [{ id: 1, name: 'Marc-Uwe Kling' }],
			series: [],
			cover_url: null,
			asin: 'B0KANGURU4'
		}
	};
	const made = {
		id: 12,
		status: 'awaiting_approval',
		status_message: null,
		language: 'de',
		book: null,
		series: null,
		edition_id: null,
		parent_id: null,
		quality_profile_id: null,
		requested_by: 'mara',
		last_searched_at: null,
		fulfilled_at: null,
		created_at: UNTIL,
		updated_at: UNTIL,
		actions: ['cancel'],
		volumes: [],
		replaces: null,
		notify_me: true
	};

	beforeEach(() => {
		i18n.locale = 'de';
	});

	afterEach(() => toast.hide());

	it('asks for the book undoably, without a toast, and offers "Rückgängig" on the card', async () => {
		const calls = serve({
			'POST /api/v1/wishes': answer(made, 201),
			'GET /api/v1/users/me': answer({ detail: 'later' }, 503),
			'GET /api/v1/wishes/mine': answer({ open: 1, fresh: 0, questions: 0 })
		});

		const result = await requestOffer(offered, { shown: () => true });

		expect(result?.outcome).toBe('requested');
		expect(calls.find((call) => call.key === 'POST /api/v1/wishes')?.body).toEqual({
			edition_asin: 'B0KANGURU4',
			undoable: true
		});
		expect(toast.current).toBeNull();
		expect(cardFor(offered, NOW)).toMatchObject({
			kind: 'requested',
			text: { lead: 'Angefragt.', text: 'Ein Admin gibt es frei.' },
			actions: [{ kind: 'undo' }]
		});
	});

	it('reads "Schon angefragt." once the card was left', async () => {
		serve({
			'POST /api/v1/wishes': answer(made, 201),
			'GET /api/v1/users/me': answer({ detail: 'later' }, 503),
			'GET /api/v1/wishes/mine': answer({ open: 1, fresh: 0, questions: 0 })
		});
		await requestOffer(offered, { shown: () => true });

		settleOffers();

		expect(cardFor(offered, NOW)).toMatchObject({
			kind: 'requested',
			text: { lead: 'Schon angefragt.' },
			actions: []
		});
	});

	it('takes the request back, and the card asks again', async () => {
		const calls = serve({
			'POST /api/v1/wishes': answer(made, 201),
			'POST /api/v1/wishes/12/undo': answer(null, 204),
			'GET /api/v1/users/me': answer({ detail: 'later' }, 503),
			'GET /api/v1/wishes/mine': answer({ open: 0, fresh: 0, questions: 0 })
		});
		await requestOffer(offered, { shown: () => true });

		expect(await undoOffer(offered)).toBe(true);

		expect(calls.map((call) => call.key)).toContain('POST /api/v1/wishes/12/undo');
		expect(recap.requested.size).toBe(0);
		expect(knownWishes.get('B0KANGURU4')).toBeNull();
		expect(cardFor(offered, NOW).kind).toBe('offer');
	});

	it('asks for nothing without an offered book', () => {
		expect(requestOffer({ ...offered, book: null }, { shown: () => true })).toBeNull();
		expect(requestOffer(item(5), { shown: () => true })).toBeNull();
	});

	it('keeps "Nein, danke" on the server, and its circle goes at once', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([item(1), offered])) });
		await visitRecap('mara');
		const calls = serve({ 'POST /api/v1/me/recap/offers/40/dismiss': answer(null, 204) });

		const dismissing = dismissOffer(offered);
		expect(recap.items.map((entry) => entry.key)).toEqual(['progress:1']);
		await dismissing;

		expect(calls.map((call) => call.key)).toEqual(['POST /api/v1/me/recap/offers/40/dismiss']);
		expect(recap.items.map((entry) => entry.key)).toEqual(['progress:1']);
		// The story it was declined in keeps its card: the loaded items keep it.
		expect(keys()).toEqual(['progress:1', 'offer:4']);
	});

	it('brings the offer back when "Nein, danke" fails, without a word', async () => {
		serve({ 'GET /api/v1/me/recap': answer(recapOf([offered])) });
		await visitRecap('mara');
		serve({ 'POST /api/v1/me/recap/offers/40/dismiss': answer({ detail: 'down' }, 500) });

		await expect(dismissOffer(offered)).resolves.toBeUndefined();

		expect(recap.items.map((entry) => entry.key)).toEqual(['offer:4']);
		expect(toast.current).toBeNull();
	});
});
