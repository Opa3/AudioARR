import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { loadMe, me } from '#lib/app/me.svelte.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { toast } from '#lib/portal/toast.svelte.ts';
import { watching } from '#lib/watchlist/watching.svelte.ts';
import { armTabFlight, takeTabFlight } from './fly.ts';
import { forgetWishes, knownWishes, rememberWish, wishOf, withdrawnHere } from './known.svelte.ts';
import {
	outcomeSentence,
	requestBook,
	requesting,
	restoreRequest,
	seriesRequested,
	undoRequest,
	withdrawRequest
} from './requesting.svelte.ts';

type Answer = () => Response;

function answer(body: unknown, status = 200): Answer {
	return () =>
		new Response(status === 204 ? null : JSON.stringify(body), {
			status,
			headers: { 'Content-Type': 'application/json' }
		});
}

const conflict = (detail: Record<string, unknown>) => answer({ detail }, 409);

function wish(changes: Record<string, unknown> = {}) {
	return {
		id: 7,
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
		created_at: '2026-11-25T08:00:00Z',
		updated_at: '2026-11-25T08:00:00Z',
		actions: ['cancel'],
		volumes: [],
		replaces: null,
		notify_me: true,
		...changes
	};
}

function mara(remaining: number) {
	return {
		login: 'mara',
		role: 'user',
		default_language: 'de',
		requires_approval: true,
		limits: { max_open_wishes: null, max_wishes_per_week: 7 },
		usage: { open_wishes: 0, wishes_this_week: 7 - remaining },
		quota: { remaining, limited_by: 'week', next_free_at: null }
	};
}

/**
 * The server, by "METHOD path". Something not listed answers 599, so that it cannot pass for
 * "offline"; `offline` lists what cannot be reached.
 */
function serve(routes: Record<string, Answer>, offline: string[] = []) {
	const calls: { key: string; body: unknown }[] = [];
	const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
		const key = `${init.method ?? 'GET'} ${url}`;
		calls.push({ key, body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined });
		if (offline.includes(key)) throw new TypeError('Failed to fetch');
		return (routes[key] ?? answer({ detail: `unexpected ${key}` }, 599))();
	});
	vi.stubGlobal('fetch', fetchMock);
	return calls;
}

const base = {
	'GET /api/v1/users/me': answer(mara(5)),
	'GET /api/v1/wishes/mine': answer({ open: 1, fresh: 0, questions: 0 })
};

const marsianer = {
	asin: 'B0DE000001',
	editions: ['B0DE000001', 'B0DE000002'],
	title: 'Der Marsianer',
	wish: { edition_asin: 'B0DE000001', undoable: true }
};

describe('requesting a book', () => {
	beforeEach(async () => {
		i18n.locale = 'de';
		serve(base);
		await loadMe('mara');
	});

	afterEach(async () => {
		toast.hide();
		forgetWishes();
		await loadMe(null);
		vi.unstubAllGlobals();
	});

	it('asks once, undoably, and says so in a toast', async () => {
		const calls = serve({ ...base, 'POST /api/v1/wishes': answer(wish(), 201) });
		const onwish = vi.fn();

		const asked = requestBook({ ...marsianer, onwish });
		expect(requesting.has('B0DE000001')).toBe(true);
		// A second tap while the first is on its way asks nothing more.
		expect(requestBook({ ...marsianer, onwish })).toBe(asked);

		const result = await asked;
		expect(result.outcome).toBe('requested');
		expect(onwish).toHaveBeenCalledTimes(1);
		expect(requesting.size).toBe(0);
		expect(calls.filter((call) => call.key === 'POST /api/v1/wishes')).toEqual([
			{ key: 'POST /api/v1/wishes', body: { edition_asin: 'B0DE000001', undoable: true } }
		]);
		expect(knownWishes.get('B0DE000002')).toEqual({
			id: 7,
			status: 'awaiting_approval',
			mine: true
		});
		expect(toast.current).toMatchObject({ title: 'Angefragt', text: 'Der Marsianer' });
		expect(toast.current?.undo).toBeTypeOf('function');
		await vi.waitFor(() => expect(calls.map((call) => call.key)).toContain('GET /api/v1/users/me'));
	});

	it('shows the new request on the covers loaded before it, of every edition', async () => {
		serve({ ...base, 'POST /api/v1/wishes': answer(wish(), 201) });
		// Rows under the sheet loaded these covers when nobody had asked for the book yet.
		const covers = [
			{ asin: 'B0DE000001', wish: null },
			{ asin: 'B0DE000002', wish: null }
		];

		await requestBook(marsianer);

		for (const cover of covers) {
			expect(wishOf(cover)).toEqual({ id: 7, status: 'awaiting_approval', mine: true });
		}
		expect(wishOf({ asin: 'B0OTHER001', wish: null })).toBeNull();
	});

	it('asks without a toast where the place offers "Rückgängig" itself', async () => {
		serve({ ...base, 'POST /api/v1/wishes': answer(wish(), 201) });

		const result = await requestBook({ ...marsianer, quiet: true });

		expect(result.outcome).toBe('requested');
		expect(toast.current).toBeNull();
		expect(knownWishes.get('B0DE000001')).toEqual({
			id: 7,
			status: 'awaiting_approval',
			mine: true
		});
	});

	it('undoes it from the toast', async () => {
		const calls = serve({
			...base,
			'POST /api/v1/wishes': answer(wish(), 201),
			'POST /api/v1/wishes/7/undo': answer(null, 204)
		});
		await requestBook(marsianer);

		expect(toast.undo()).not.toBeNull();

		expect(toast.current).toBeNull();
		await vi.waitFor(() => expect(knownWishes.get('B0DE000001')).toBeNull());
		expect(knownWishes.get('B0DE000002')).toBeNull();
		expect(calls.map((call) => call.key)).toContain('POST /api/v1/wishes/7/undo');
	});

	it('sends no cover to "Meine Hörbücher" once undone', async () => {
		serve({
			...base,
			'POST /api/v1/wishes': answer(wish(), 201),
			'POST /api/v1/wishes/7/undo': answer(null, 204)
		});
		// The book asked while it was shown (`BookView`).
		await requestBook({ ...marsianer, onwish: () => armTabFlight('B0DE000001') });

		const undone = toast.current?.undo?.();

		// At once, before the server answered: an undo during the flight takes the cover away.
		expect(takeTabFlight('B0DE000001')).toBe(false);
		await undone;
		expect(takeTabFlight('B0DE000001')).toBe(false);
	});

	it('still sends the cover when undoing is too late and the book is open', async () => {
		serve({
			...base,
			'POST /api/v1/wishes/7/undo': conflict({ message: 'Das lässt sich nicht mehr zurücknehmen.' })
		});
		armTabFlight('B0DE000001');

		const undone = await undoRequest({
			asin: 'B0DE000001',
			id: 7,
			title: 'Der Marsianer',
			shown: () => true
		});

		expect(undone).toBe(false);
		expect(takeTabFlight('B0DE000001')).toBe(true);
	});

	it('sends no cover later when undoing was too late after the book closed', async () => {
		serve({
			...base,
			'POST /api/v1/wishes': answer(wish(), 201),
			'POST /api/v1/wishes/7/undo': conflict({ message: 'Das lässt sich nicht mehr zurücknehmen.' })
		});
		let open = true;
		await requestBook({
			...marsianer,
			shown: () => open,
			onwish: () => armTabFlight('B0DE000001')
		});

		// "Rückgängig" while the book is open; it closes before the server says no.
		const undone = toast.current?.undo?.();
		open = false;
		await undone;

		expect(takeTabFlight('B0DE000001')).toBe(false);
	});

	it('says in the server’s words when undoing is too late', async () => {
		serve({
			...base,
			'POST /api/v1/wishes/7/undo': conflict({ message: 'Das lässt sich nicht mehr zurücknehmen.' })
		});
		rememberWish(['B0DE000001'], { id: 7, status: 'searching', mine: true });

		const undone = await undoRequest({ asin: 'B0DE000001', id: 7, title: 'Der Marsianer' });

		expect(undone).toBe(false);
		expect(toast.current).toMatchObject({
			title: 'Das lässt sich nicht mehr zurücknehmen.',
			text: 'Der Marsianer'
		});
		expect(toast.current?.undo).toBeUndefined();
		expect(knownWishes.get('B0DE000001')?.id).toBe(7);
	});

	it('says how much room is left once a limit is reached', async () => {
		serve({
			'GET /api/v1/users/me': answer(mara(0)),
			'POST /api/v1/wishes': conflict({ message: 'Limit erreicht.', limit_reached: true })
		});

		const result = await requestBook({ ...marsianer, shown: () => true });

		expect(result.outcome).toBe('limit');
		expect(me.current?.quota?.remaining).toBe(0);
		expect(outcomeSentence('limit')).toEqual({
			text: 'Du kannst diese Woche keine Hörbücher mehr anfragen.'
		});
		// The book says it under its button.
		expect(toast.current).toBeNull();
		expect(knownWishes.size).toBe(0);
	});

	it('says a failure in a toast once the book is closed', async () => {
		serve({ ...base, 'POST /api/v1/wishes': answer({ detail: 'Fehler' }, 500) });

		const result = await requestBook({ ...marsianer, shown: () => false });

		expect(result.outcome).toBe('failed');
		expect(toast.current).toMatchObject({
			title: 'Das hat nicht geklappt. Versuch es gleich noch einmal.',
			text: 'Der Marsianer'
		});
	});

	it('knows when the server cannot be reached', async () => {
		serve(base, ['POST /api/v1/wishes']);

		const result = await requestBook({ ...marsianer, shown: () => true });

		expect(result.outcome).toBe('offline');
		expect(outcomeSentence(result.outcome)).toEqual({ key: 'error.network' });
		expect(toast.current).toBeNull();
	});

	it('leaves a book in the library or asked for already to the book', async () => {
		serve({
			...base,
			'POST /api/v1/wishes': conflict({ message: 'Schon da.', library_item_id: 3 })
		});
		const owned = await requestBook({ ...marsianer, shown: () => false });

		serve({
			...base,
			'POST /api/v1/wishes': conflict({ message: 'Schon angefragt.', wish_id: 9 })
		});
		const exists = await requestBook({ ...marsianer, shown: () => false });

		expect(owned.outcome).toBe('owned');
		expect(exists.outcome).toBe('exists');
		expect(outcomeSentence('owned')).toBeNull();
		expect(outcomeSentence('exists')).toBeNull();
		expect(toast.current).toBeNull();
		// No error and no request of this tab on its covers: the book loads again and says it.
		expect(knownWishes.size).toBe(0);
	});
});

describe('withdrawing a request', () => {
	const request = {
		asin: 'B0DE000001',
		editions: ['B0DE000001', 'B0DE000002'],
		id: 7,
		title: 'Der Marsianer'
	};

	beforeEach(async () => {
		i18n.locale = 'de';
		serve(base);
		await loadMe('mara');
		rememberWish(request.editions, { id: 7, status: 'searching', mine: true });
	});

	afterEach(async () => {
		toast.hide();
		forgetWishes();
		await loadMe(null);
		vi.unstubAllGlobals();
	});

	it('acts at once and restores from the toast', async () => {
		const calls = serve({
			...base,
			'DELETE /api/v1/wishes/7': answer(wish({ status: 'cancelled', actions: [] })),
			'POST /api/v1/wishes/7/restore': answer(wish({ status: 'searching' }))
		});

		expect(await withdrawRequest(request)).toBeNull();
		expect(knownWishes.get('B0DE000002')).toBeNull();
		expect(withdrawnHere.has(7)).toBe(true);
		expect(toast.current).toMatchObject({ title: 'Anfrage zurückgezogen', text: 'Der Marsianer' });

		toast.undo();

		await vi.waitFor(() =>
			expect(knownWishes.get('B0DE000002')).toEqual({ id: 7, status: 'searching', mine: true })
		);
		expect(withdrawnHere.has(7)).toBe(false);
		expect(calls.map((call) => call.key)).toContain('POST /api/v1/wishes/7/restore');
	});

	it('sends no cover to "Meine Hörbücher" once withdrawn', async () => {
		serve({ ...base, 'DELETE /api/v1/wishes/7': answer(wish({ status: 'cancelled' })) });
		armTabFlight('B0DE000001');

		expect(await withdrawRequest(request)).toBeNull();

		expect(takeTabFlight('B0DE000001')).toBe(false);
	});

	it('tells a list both ways, also for a request without an edition', async () => {
		serve({
			...base,
			'DELETE /api/v1/wishes/8': answer(wish({ id: 8, status: 'cancelled', actions: [] })),
			'POST /api/v1/wishes/8/restore': answer(wish({ id: 8, status: 'pending' }))
		});
		const onchange = vi.fn();
		const row = () => null;
		const series = { asin: null, id: 8, title: 'The Expanse', onchange, focusAfterUndo: row };

		expect(await withdrawRequest(series)).toBeNull();

		expect(onchange).toHaveBeenLastCalledWith(
			expect.objectContaining({ id: 8, status: 'cancelled' })
		);
		expect(toast.current).toMatchObject({ title: 'Anfrage zurückgezogen', text: 'The Expanse' });
		expect(toast.current?.focusAfterUndo).toBe(row);
		// Without an edition no cover changes.
		expect(knownWishes.get('B0DE000001')?.id).toBe(7);

		toast.undo();

		await vi.waitFor(() =>
			expect(onchange).toHaveBeenLastCalledWith(
				expect.objectContaining({ id: 8, status: 'pending' })
			)
		);
		expect(knownWishes.size).toBe(2);
	});

	it('gives the reason when it does not go through', async () => {
		serve({
			...base,
			'DELETE /api/v1/wishes/7': conflict({ message: 'Das wird schon geladen.' })
		});

		const problem = await withdrawRequest(request);

		expect(problem?.message).toBe('Das wird schon geladen.');
		expect(knownWishes.get('B0DE000001')?.id).toBe(7);
		expect(withdrawnHere.has(7)).toBe(false);
		expect(toast.current).toBeNull();
	});

	it('restores only while there is room', async () => {
		serve({
			'GET /api/v1/users/me': answer(mara(0)),
			'POST /api/v1/wishes/7/restore': conflict({ message: 'Limit.', limit_reached: true })
		});
		rememberWish(request.editions, null);

		const restored = await restoreRequest(request);

		expect(restored).toBe(false);
		expect(toast.current).toMatchObject({
			title: 'Du kannst diese Woche keine Hörbücher mehr anfragen.',
			text: 'Der Marsianer'
		});
		expect(knownWishes.get('B0DE000001')).toBeNull();
	});
});

describe('requesting a whole series', () => {
	beforeEach(() => {
		i18n.locale = 'de';
	});

	afterEach(() => {
		toast.hide();
		watching.items = {};
		watching.series = {};
		vi.unstubAllGlobals();
	});

	it('offers to undo it with the name of the series', async () => {
		const calls = serve({ ...base, 'POST /api/v1/wishes/12/undo': answer(null, 204) });
		const onundo = vi.fn();

		seriesRequested({ wish: wish({ id: 12 }) as never, name: 'Die Känguru-Werke', onundo });

		expect(toast.current).toMatchObject({ title: 'Angefragt', text: 'Die Känguru-Werke' });
		expect(onundo).not.toHaveBeenCalled();

		toast.undo();

		await vi.waitFor(() => expect(onundo).toHaveBeenCalledTimes(1));
		expect(calls.map((call) => call.key)).toContain('POST /api/v1/wishes/12/undo');
	});

	it('forgets the follow and the bookmarks the undone request started', async () => {
		// Asked for with "Neue Bände automatisch anfragen": the series is followed, its announced
		// volume is on the watchlist. The server takes both back with the request.
		watching.series = { B0WOTDE000: 1 };
		watching.items = { B0RAD00004: 3 };
		const calls = serve({
			...base,
			'POST /api/v1/wishes/9/undo': answer(null, 204),
			'GET /api/v1/watchlist/keys': answer({ items: {}, series: {} })
		});
		const onundo = vi.fn();

		seriesRequested({ wish: wish({ id: 9 }) as never, name: 'Das Rad der Zeit', onundo });
		toast.undo();

		await vi.waitFor(() => expect(onundo).toHaveBeenCalledTimes(1));
		expect(calls.map((call) => call.key)).toContain('GET /api/v1/watchlist/keys');
		expect(watching.series).toEqual({});
		expect(watching.items).toEqual({});
	});

	it('keeps what is followed when undoing is too late', async () => {
		watching.series = { B0WOTDE000: 1 };
		const calls = serve({
			...base,
			'POST /api/v1/wishes/9/undo': conflict({
				message: 'Das lässt sich nicht mehr rückgängig machen'
			})
		});

		const onundo = vi.fn();

		seriesRequested({ wish: wish({ id: 9 }) as never, name: 'Das Rad der Zeit', onundo });
		toast.undo();

		await vi.waitFor(() =>
			expect(toast.current).toMatchObject({
				title: 'Das lässt sich nicht mehr rückgängig machen',
				text: 'Das Rad der Zeit'
			})
		);
		expect(calls.map((call) => call.key)).not.toContain('GET /api/v1/watchlist/keys');
		expect(watching.series).toEqual({ B0WOTDE000: 1 });
		expect(onundo).not.toHaveBeenCalled();
	});
});
