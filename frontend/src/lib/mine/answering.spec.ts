import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BookSummary } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import { badge, forgetBadge } from '#lib/app/badge.svelte.ts';
import { loadMe } from '#lib/app/me.svelte.ts';
import { forgetWishes, knownWishes } from '#lib/book/known.svelte.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { toast } from '#lib/portal/toast.svelte.ts';
import {
	answer,
	answering,
	answerProblem,
	ensureQuestions,
	enterMine,
	forgetAnswers,
	leaveMine,
	placeCards,
	questionFor,
	reloadQuestions,
	reopen
} from './answering.svelte.ts';

type Reply = () => Response;

function reply(body: unknown, status = 200): Reply {
	return () =>
		new Response(status === 204 ? null : JSON.stringify(body), {
			status,
			headers: { 'Content-Type': 'application/json' }
		});
}

/** The server, by "METHOD path"; anything else answers 599, `offline` cannot be reached. */
function serve(routes: Record<string, Reply>, offline: string[] = []) {
	const calls: { key: string; body: unknown }[] = [];
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: string, init: RequestInit = {}) => {
			const key = `${init.method ?? 'GET'} ${url}`;
			calls.push({ key, body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined });
			if (offline.includes(key)) throw new TypeError('Failed to fetch');
			return (routes[key] ?? reply({ detail: `unexpected ${key}` }, 599))();
		})
	);
	return calls;
}

function book(id: number, asin: string, title = 'Der Schwarm'): BookSummary {
	return {
		id,
		title,
		subtitle: null,
		language: 'de',
		authors: [],
		series: [],
		cover_url: null,
		asin
	};
}

function question(changes: Partial<Question> = {}): Question {
	return {
		id: 31,
		wish_id: 7,
		request_id: 7,
		reason: 'abridged_only',
		state: 'open',
		asked_by: 'audioarr',
		asked_by_login: null,
		text: null,
		params: { runtime_minutes: 360 },
		title: 'Der Schwarm',
		book: book(70, 'B0SCHWARM1'),
		offer: null,
		offer_edition: null,
		answer: null,
		answer_text: null,
		asked_at: '2026-11-24T08:00:00Z',
		answered_at: null,
		reminded: false,
		undo_until: null,
		can_change: false,
		...changes
	} as Question;
}

function wish(changes: Record<string, unknown> = {}) {
	return {
		id: 7,
		status: 'searching',
		status_message: null,
		language: 'de',
		book: book(70, 'B0SCHWARM1'),
		series: null,
		edition_id: null,
		parent_id: null,
		quality_profile_id: null,
		requested_by: 'mara',
		last_searched_at: null,
		fulfilled_at: null,
		created_at: '2026-11-20T08:00:00Z',
		updated_at: '2026-11-25T08:00:00Z',
		actions: [],
		volumes: [],
		replaces: null,
		question: null,
		...changes
	};
}

const asked = question();
const answeredYes = question({
	state: 'answered',
	answer: 'yes',
	answered_at: '2026-11-26T09:00:00Z',
	undo_until: '2026-11-26T09:00:30Z',
	can_change: true
});

const base = {
	'GET /api/v1/users/me': reply({
		login: 'mara',
		role: 'user',
		default_language: 'de',
		requires_approval: true,
		limits: { max_open_wishes: null, max_wishes_per_week: null },
		usage: { open_wishes: 1, wishes_this_week: 1 },
		quota: null
	}),
	'GET /api/v1/wishes/mine': reply({ open: 1, fresh: 0, questions: 0 }),
	'GET /api/v1/questions?state=open&mine=true': reply([asked])
};

const answerKey = 'POST /api/v1/questions/31/answer';
const undoKey = 'DELETE /api/v1/questions/31/answer';

describe('answering a question', () => {
	beforeEach(async () => {
		i18n.locale = 'de';
		serve(base);
		await loadMe('mara');
		await reloadQuestions();
		placeCards([asked]);
	});

	afterEach(async () => {
		toast.hide();
		forgetAnswers();
		forgetWishes();
		forgetBadge();
		await loadMe(null);
		vi.unstubAllGlobals();
	});

	it('answers once, turns the card into its thanks and says so in a toast', async () => {
		const calls = serve({ ...base, [answerKey]: reply({ question: answeredYes, wish: wish() }) });
		const changes = answering.changes;

		const sent = answer(asked, 'yes');
		expect(answering.busy.get(31)).toBe('yes');
		// A second tap while the first is on its way sends nothing more.
		expect(answer(asked, 'yes')).toBe(sent);
		expect(await sent).not.toBeNull();

		expect(calls.filter((call) => call.key === answerKey)).toEqual([
			{ key: answerKey, body: { answer: 'yes', text: null } }
		]);
		expect(answering.busy.size).toBe(0);
		expect(answering.answered.get(31)?.answer).toBe('yes');
		expect(answering.cards).toEqual([answeredYes]);
		expect(answering.open).toEqual([]);
		expect(answering.changes).toBe(changes + 1);
		expect(toast.current).toMatchObject({ title: 'Antwort gespeichert', text: 'Der Schwarm' });
		expect(toast.current?.undo).toBeTypeOf('function');
		// The covers of the book no longer say "Frage an dich".
		expect(knownWishes.get('B0SCHWARM1')).toEqual({
			id: 7,
			status: 'searching',
			mine: true,
			asks_you: false
		});
		await vi.waitFor(() =>
			expect(calls.map((call) => call.key)).toContain('GET /api/v1/wishes/mine')
		);
	});

	it('keeps the thank-you card where it stood through a reload, until the tab is left', async () => {
		serve({ ...base, [answerKey]: reply({ question: answeredYes, wish: wish() }) });
		const other = question({ id: 32, wish_id: 8, request_id: 8, title: 'Tschick' });
		placeCards([asked, other]);

		await answer(asked, 'yes');
		// The list no longer has the answered question; a new one came.
		const third = question({ id: 33, wish_id: 9, request_id: 9, title: 'Dune' });
		placeCards([other, third]);

		expect(answering.cards?.map((card) => [card.id, card.state])).toEqual([
			[31, 'answered'],
			[32, 'open'],
			[33, 'open']
		]);

		leaveMine();
		expect(answering.cards).toBeNull();
		expect(answering.answered.size).toBe(0);
	});

	it('sends the own words of "Antworten", and asks for them first when there are none', async () => {
		const own = question({ reason: 'own_question', text: 'Helle oder dunkle Edition?' });
		const calls = serve({ ...base, [answerKey]: reply({ question: answeredYes, wish: wish() }) });

		expect(await answer(own, 'yes', { text: '   ' })).toBeNull();
		expect(answering.problems.get(31)).toEqual({ key: 'portal.question.empty' });
		expect(calls).toEqual([]);

		await answer(own, 'yes', { text: '  Die helle, bitte. ' });
		expect(calls.find((call) => call.key === answerKey)?.body).toEqual({
			answer: 'yes',
			text: 'Die helle, bitte.'
		});
		expect(answering.problems.has(31)).toBe(false);
	});

	it('says offline that AudioARR cannot be reached, and leaves the question open', async () => {
		serve(base, [answerKey]);

		expect(await answer(asked, 'no')).toBeNull();

		expect(answering.problems.get(31)).toEqual({ key: 'error.network' });
		expect(answering.answered.size).toBe(0);
		expect(answering.cards).toEqual([asked]);
		expect(toast.current).toBeNull();
	});

	it('says in a toast that a question on a card settled meanwhile, and loads again', async () => {
		const calls = serve({
			...base,
			[answerKey]: reply({ detail: 'Die Frage ist nicht mehr offen' }, 409),
			'GET /api/v1/questions?state=open&mine=true': reply([])
		});
		const changes = answering.changes;

		expect(await answer(asked, 'yes')).toBeNull();

		expect(toast.current).toMatchObject({
			title: 'Die Frage hat sich inzwischen erledigt.',
			text: 'Der Schwarm'
		});
		expect(toast.current?.undo).toBeUndefined();
		expect(answering.changes).toBe(changes + 1);
		await vi.waitFor(() => expect(answering.open).toEqual([]));
		expect(calls.map((call) => call.key)).toContain('GET /api/v1/questions?state=open&mine=true');
	});

	it('says it in place where the place that answered stays (the book)', async () => {
		serve({ ...base, [answerKey]: reply({ detail: 'Die Frage ist nicht mehr offen' }, 409) });

		await answer(asked, 'yes', { stays: () => true });

		expect(answering.problems.get(31)).toEqual({ key: 'portal.question.gone' });
		expect(toast.current).toBeNull();
	});

	it('takes the answer back from the toast: the question is open again', async () => {
		const calls = serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish() }),
			[undoKey]: reply({ question: asked, wish: wish({ question: asked }) })
		});
		await answer(asked, 'yes');

		expect(toast.undo()).not.toBeNull();

		await vi.waitFor(() => expect(answering.answered.has(31)).toBe(false));
		expect(calls.map((call) => call.key)).toContain(undoKey);
		expect(answering.cards).toEqual([asked]);
		expect(answering.open).toEqual([asked]);
		expect(knownWishes.get('B0SCHWARM1')?.asks_you).toBe(true);
	});

	it('takes the toast away when "Antwort ändern" takes the answer back', async () => {
		serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish() }),
			[undoKey]: reply({ question: asked, wish: wish({ question: asked }) })
		});
		await answer(asked, 'yes');

		const reopened = reopen(answeredYes);
		expect(answering.reopening.has(31)).toBe(true);
		expect(await reopened).toEqual(asked);

		expect(toast.current).toBeNull();
		expect(answering.reopening.size).toBe(0);
		expect(questionFor({ asins: ['B0SCHWARM1'], bookId: null, wishId: null })).toEqual(asked);
	});

	it('keeps the answer once it can no longer change, and says so', async () => {
		const calls = serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish() }),
			[undoKey]: reply({ detail: 'Das lässt sich nicht mehr ändern' }, 409),
			'GET /api/v1/questions/31': reply({ ...answeredYes, can_change: false }),
			'GET /api/v1/wishes/7': reply(wish({ status: 'downloading' }))
		});
		await answer(asked, 'yes');
		const changes = answering.changes;

		expect(await reopen(answeredYes)).toBeNull();

		// It looked at what is true now, and the book loads its request again.
		expect(calls.map((call) => call.key)).toContain('GET /api/v1/questions/31');
		expect(answering.changes).toBe(changes + 1);
		expect(answering.problems.get(31)).toEqual({ key: 'portal.question.fixed' });
		expect(answering.answered.get(31)?.can_change).toBe(false);
		expect(answering.cards?.[0]?.can_change).toBe(false);
	});

	it('keeps "Antwort ändern" while AudioARR searches with the answer', async () => {
		serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish({ status: 'pending' }) }),
			[undoKey]: reply({ detail: 'AudioARR sucht gerade danach, gleich geht es wieder' }, 409),
			// While the search runs the server says the answer cannot change; in a moment it can.
			'GET /api/v1/questions/31': reply({ ...answeredYes, can_change: false }),
			'GET /api/v1/wishes/7': reply(wish({ status: 'searching' }))
		});
		await answer(asked, 'yes');

		expect(await reopen(answeredYes)).toBeNull();

		expect(answering.problems.get(31)).toEqual({ key: 'portal.question.searching' });
		expect(answering.answered.get(31)?.can_change).toBe(true);
		expect(answering.cards).toEqual([answeredYes]);
	});

	it('says in a toast that "Rückgängig" has to wait for the search', async () => {
		serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish({ status: 'pending' }) }),
			[undoKey]: reply({ detail: 'AudioARR sucht gerade danach, gleich geht es wieder' }, 409),
			'GET /api/v1/questions/31': reply({ ...answeredYes, can_change: false }),
			'GET /api/v1/wishes/7': reply(wish({ status: 'searching' }))
		});
		await answer(asked, 'yes');

		expect(await reopen(answeredYes, { fromToast: true })).toBeNull();

		expect(toast.current).toMatchObject({
			title: 'AudioARR sucht gerade danach. Versuch es gleich noch einmal.',
			text: 'Der Schwarm'
		});
		expect(answering.answered.get(31)?.can_change).toBe(true);
	});

	it('takes a question that was opened again elsewhere as open', async () => {
		serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish() }),
			[undoKey]: reply({ detail: 'Die Frage ist nicht beantwortet' }, 409),
			'GET /api/v1/questions/31': reply(asked),
			'GET /api/v1/wishes/7': reply(wish({ question: asked }))
		});
		await answer(asked, 'yes');

		expect(await reopen(answeredYes)).toEqual(asked);

		expect(answering.answered.has(31)).toBe(false);
		expect(answering.problems.has(31)).toBe(false);
		expect(answering.cards).toEqual([asked]);
	});

	it('leaves the book it was about without a request when "Ja, jetzt hören" took another', async () => {
		const library = book(90, 'B0ENGLISH1', 'The Swarm');
		const inLibrary = question({ reason: 'in_library', offer: library });
		serve({
			...base,
			[answerKey]: reply({
				// As the server says it: the answered question is about the request as it is now.
				question: {
					...inLibrary,
					state: 'answered',
					answer: 'yes',
					can_change: true,
					book: library
				},
				wish: wish({ status: 'fulfilled', book: library })
			})
		});

		await answer(inLibrary, 'yes', { editions: ['B0SCHWARM2'] });

		expect(knownWishes.get('B0SCHWARM1')).toBeNull();
		expect(knownWishes.get('B0SCHWARM2')).toBeNull();
		expect(knownWishes.get('B0ENGLISH1')).toMatchObject({ id: 7, status: 'fulfilled' });
		// The book it asked about, which no longer has the request, still finds its answer.
		for (const keys of [
			{ asins: ['B0SCHWARM1'], bookId: null, wishId: null },
			{ asins: ['B0SCHWARM2'], bookId: null, wishId: null },
			{ asins: [], bookId: 70, wishId: null }
		]) {
			expect(questionFor(keys)).toMatchObject({ id: 31, state: 'answered', answer: 'yes' });
		}
		expect(questionFor({ asins: ['B0OTHER001'], bookId: 1, wishId: null })).toBeNull();

		leaveMine();
		expect(questionFor({ asins: ['B0SCHWARM1'], bookId: 70, wishId: null })).toBeNull();
	});

	it('looks up the watchlist again after "Für später merken"', async () => {
		const later = question({ reason: 'not_possible' });
		const calls = serve({
			...base,
			[answerKey]: reply({
				question: { ...later, state: 'answered', answer: 'yes', can_change: true },
				wish: wish({ status: 'rejected' })
			}),
			'GET /api/v1/watchlist/keys': reply({ items: { B0SCHWARM1: 4 }, series: {} })
		});

		await answer(later, 'yes');

		await vi.waitFor(() =>
			expect(calls.map((call) => call.key)).toContain('GET /api/v1/watchlist/keys')
		);
		expect(knownWishes.get('B0SCHWARM1')).toBeNull();
	});

	it('refreshes the badge after an answer', async () => {
		serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish() }),
			'GET /api/v1/wishes/mine': reply({ open: 1, fresh: 2, questions: 0 })
		});

		await answer(asked, 'yes');

		await vi.waitFor(() => expect(badge.count).toBe(2));
	});

	it('answers without a toast where the place says its thanks itself', async () => {
		serve({
			...base,
			[answerKey]: reply({ question: answeredYes, wish: wish() }),
			'GET /api/v1/wishes/mine': reply({ open: 0, fresh: 1, questions: 0 })
		});

		expect(await answer(asked, 'yes', { quiet: true })).not.toBeNull();

		expect(toast.current).toBeNull();
		expect(answering.answered.get(31)?.answer).toBe('yes');
		// The badge follows all the same.
		await vi.waitFor(() => expect(badge.count).toBe(1));
	});
});

describe('the question of a book', () => {
	afterEach(() => {
		forgetAnswers();
		vi.unstubAllGlobals();
	});

	it('is found by an edition, by the book or by the request, once loaded', async () => {
		const volume = question({ id: 40, wish_id: 12, request_id: 11, book: book(80, 'B0RAD00002') });
		serve({ 'GET /api/v1/questions?state=open&mine=true': reply([asked, volume]) });

		expect(questionFor({ asins: ['B0SCHWARM1'], bookId: null, wishId: null })).toBeNull();
		await ensureQuestions();

		expect(questionFor({ asins: ['B0SCHWARM1'], bookId: null, wishId: null })?.id).toBe(31);
		expect(questionFor({ asins: [], bookId: 80, wishId: null })?.id).toBe(40);
		expect(questionFor({ asins: [], bookId: null, wishId: 11 })?.id).toBe(40);
		expect(questionFor({ asins: ['B0OTHER001'], bookId: 1, wishId: 2 })).toBeNull();
	});

	it('loads the questions once', async () => {
		const calls = serve({ 'GET /api/v1/questions?state=open&mine=true': reply([asked]) });

		await Promise.all([ensureQuestions(), ensureQuestions()]);
		await ensureQuestions();

		expect(calls).toHaveLength(1);
	});
});

describe('a visit of "Meine Hörbücher"', () => {
	afterEach(() => forgetAnswers());

	it('starts once, and again after the person left the tab', () => {
		expect(enterMine()).toBe(true);
		// Back from a book's page: the same visit.
		expect(enterMine()).toBe(false);
		leaveMine();
		expect(enterMine()).toBe(true);
	});
});

describe('answerProblem', () => {
	it('words what went wrong for the person', () => {
		const abridged = { reason: 'abridged_only' } as const;
		const own = { reason: 'own_question' } as const;
		expect(answerProblem({ status: null }, abridged, 'answer')).toEqual({ key: 'error.network' });
		expect(answerProblem({ status: 409 }, abridged, 'answer')).toEqual({
			key: 'portal.question.gone'
		});
		expect(answerProblem({ status: 409 }, abridged, 'reopen')).toEqual({
			key: 'portal.question.fixed'
		});
		expect(answerProblem({ status: 422 }, own, 'answer')).toEqual({ key: 'portal.question.empty' });
		expect(answerProblem({ status: 422 }, abridged, 'answer')).toEqual({
			key: 'portal.book.failed'
		});
		expect(answerProblem({ status: 500 }, own, 'reopen')).toEqual({ key: 'portal.book.failed' });
	});
});
