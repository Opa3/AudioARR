import { problemOf, type Problem } from '#lib/api/problems.ts';
import {
	answerQuestion,
	getQuestion,
	listQuestions,
	undoAnswer,
	type Answered,
	type Question,
	type QuestionAnswer
} from '#lib/api/questions.ts';
import { getWish, isOpen, type Wish } from '#lib/api/wishes.ts';
import { refreshBadge } from '#lib/app/badge.svelte.ts';
import { refreshMe } from '#lib/app/me.svelte.ts';
import { sentenceText, type Sentence } from '#lib/book/actions.ts';
import { rememberWish } from '#lib/book/known.svelte.ts';
import { askedWish } from '#lib/book/question.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { wishAsks } from '#lib/portal/state.ts';
import { announce, toast } from '#lib/portal/toast.svelte.ts';
import { reloadWatching } from '#lib/watchlist/watching.svelte.ts';
import { SvelteMap, SvelteSet } from 'svelte/reactivity';
import { questionCards } from './groups.ts';

/*
 * Answering the questions AudioARR or an admin asks about the person's own requests
 * (prototype-spec §7, docs/oberflaeche.md#request-app-nutzer), from "Meine Hörbücher" and from
 * the book alike: one place, so that a card and a book never disagree. An answer shows the toast
 * "Antwort gespeichert" with "Rückgängig"; "Rückgängig" and "Antwort ändern" both take the
 * answer back (`undoAnswer`), and the question is open again. The server allows that while
 * `can_change` says so, not only for the 6 seconds of the toast. The badge on "Meine Hörbücher",
 * the room left and the covers follow every answer.
 */

class Answering {
	/** The open own questions as last loaded (`listQuestions`); null before the first load. */
	open = $state.raw<Question[] | null>(null);
	/**
	 * The cards of "Fragen an dich" in their order: each the newest version known here, open or
	 * answered in this visit (a thank-you card). Null outside "Meine Hörbücher".
	 */
	cards = $state.raw<Question[] | null>(null);
	/** Answered in this visit of "Meine Hörbücher" or on a book: id → the answered question. */
	readonly answered = new SvelteMap<number, Question>();
	/** The answer on its way, by question id. */
	readonly busy = new SvelteMap<number, QuestionAnswer>();
	/** "Antwort ändern" or "Rückgängig" on its way, by question id. */
	readonly reopening = new SvelteSet<number>();
	/** What went wrong the last time, by question id: a sentence in the request app's words. */
	readonly problems = new SvelteMap<number, Sentence>();
	/** Counts every answer and every answer taken back: "Meine Hörbücher" loads again then. */
	changes = $state(0);
}

export const answering = new Answering();

/** Every answer counts, so that a list asked for before it cannot bring back what it changed. */
let turn = 0;
let loading: Promise<void> | null = null;
/** "Meine Hörbücher" is being visited: thank-you cards stay until the person leaves the tab. */
let visiting = false;
/** The toast of the newest answer, by question id: "Antwort ändern" takes it away. */
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- bookkeeping, nothing renders from it
const toasts = new Map<number, number>();
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- the answers on their way; `busy` is what renders
const pendingAnswers = new Map<number, Promise<Answered | null>>();
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- the undos on their way; `reopening` is what renders
const pendingReopens = new Map<number, Promise<Question | null>>();
/**
 * Where each question answered here was asked, by id: its book before the answer and the
 * editions it was answered on. The server's answered question is about the request as it is
 * now, and "Ja, jetzt hören" moves the request to the book of the library: the book it asked
 * about still finds its answer (`questionFor`). Read together with `answered`, which renders.
 */
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- bookkeeping beside `answered`
const askedAbout = new Map<number, BookKeys>();

/** Load the open own questions again. What was known stays when it fails. */
export async function reloadQuestions(): Promise<void> {
	const mine = ++turn;
	try {
		const found = await listQuestions({ state: 'open', mine: true });
		if (mine === turn) answering.open = found;
	} catch {
		// The next load asks again.
	}
}

/** The open own questions, loaded once (the book asks for "Geht gerade nicht"). */
export function ensureQuestions(): Promise<void> {
	if (answering.open !== null) return Promise.resolve();
	loading ??= reloadQuestions().finally(() => {
		loading = null;
	});
	return loading;
}

/** Where a book is: its editions, its id, the own request for it. */
export interface BookKeys {
	asins: readonly string[];
	bookId: number | null;
	wishId: number | null;
}

function about(question: Question, book: BookKeys): boolean {
	const asin = question.book?.asin ?? null;
	const asked = askedAbout.get(question.id);
	return (
		(asin !== null && book.asins.includes(asin)) ||
		(book.bookId !== null && question.book?.id === book.bookId) ||
		(book.wishId !== null &&
			(question.wish_id === book.wishId || question.request_id === book.wishId)) ||
		(asked !== undefined &&
			(asked.asins.some((edition) => book.asins.includes(edition)) ||
				(book.bookId !== null && asked.bookId === book.bookId)))
	);
}

/**
 * The own question about a book as this tab knows it: an open one (in its answered version once
 * answered here), else the newest answered here. "Geht gerade nicht" ended the request, so the
 * book finds its question only here.
 */
export function questionFor(book: BookKeys): Question | null {
	for (const question of answering.open ?? []) {
		if (about(question, book)) return answering.answered.get(question.id) ?? question;
	}
	let found: Question | null = null;
	for (const question of answering.answered.values()) {
		if (about(question, book)) found = question;
	}
	return found;
}

/**
 * The cards of "Fragen an dich" after "Meine Hörbücher" loaded `open` (`mineGroups().questions`):
 * the order stays, thank-you cards stay where they were (`questionCards`).
 */
export function placeCards(open: readonly Question[]): void {
	answering.cards = questionCards(answering.cards ?? [], open, answering.answered);
}

function replaceCard(question: Question): void {
	const cards = answering.cards;
	if (cards) answering.cards = cards.map((card) => (card.id === question.id ? question : card));
}

/**
 * The covers follow: the wish asked about (the request, or the volume of a series request) for
 * its book, while it is open or ready. A request that moved to another book (`in_library`: the
 * one in the library) leaves the book it was about without one.
 */
function remember(wish: Wish, question: Question, editions: readonly string[]): void {
	const asked =
		wish.id === question.wish_id
			? wish
			: wish.volumes.find((volume) => volume.id === question.wish_id);
	if (!asked) return;
	const entry =
		isOpen(asked.status) || asked.status === 'fulfilled'
			? { id: asked.id, status: asked.status, mine: true, asks_you: wishAsks(asked) }
			: null;
	const before = [question.book?.asin, ...editions].filter((asin): asin is string => !!asin);
	const moved = question.book !== null && asked.book !== null && asked.book.id !== question.book.id;
	if (moved) {
		rememberWish(before, null);
		if (asked.book?.asin) rememberWish([asked.book.asin], entry);
		return;
	}
	rememberWish([...before, ...(asked.book?.asin ? [asked.book.asin] : [])], entry);
}

/** The badge and the room left follow every answer. */
function refreshCounts(): void {
	void refreshBadge();
	void refreshMe();
}

/**
 * Why an answer (`answer`) or taking it back (`reopen`) did not go through, in the request app's
 * words: offline; the question settled meanwhile (409 on an answer); the answer can no longer
 * change (409 on taking it back); no text for "Antworten"; anything else.
 */
export function answerProblem(
	problem: Pick<Problem, 'status'>,
	question: Pick<Question, 'reason'>,
	kind: 'answer' | 'reopen'
): Sentence {
	if (problem.status === null) return { key: 'error.network' };
	if (problem.status === 409) {
		return { key: kind === 'answer' ? 'portal.question.gone' : 'portal.question.fixed' };
	}
	if (problem.status === 422 && kind === 'answer' && question.reason === 'own_question') {
		return { key: 'portal.question.empty' };
	}
	return { key: 'portal.book.failed' };
}

function say(id: number, sentence: Sentence): void {
	answering.problems.set(id, sentence);
	announce(sentenceText(sentence, t));
}

export interface AnswerOptions {
	/** `own_question`: the person's own words ("Antworten"). */
	text?: string | null;
	/** Every edition of the book asked about, so that all its covers follow. */
	editions?: readonly string[];
	/** Where the focus goes after "Rückgängig" in the toast. */
	focusAfterUndo?: () => HTMLElement | null | undefined;
	/**
	 * The place that answered stays on screen once the question settled meanwhile (the book), and
	 * says so where its hint stands. Else (a card, which goes with its question) the toast says it.
	 */
	stays?: () => boolean;
	/**
	 * No toast "Antwort gespeichert": the place that answered says "Danke! …" itself and offers
	 * "Antwort ändern" (the story "Seit deinem letzten Besuch"). Failures are said as before.
	 */
	quiet?: boolean;
}

/**
 * Answer a question with its first (`yes`) or second button (`no`). A second tap while the
 * answer is on its way gets the same. Null when it did not go through: `answering.problems`
 * says why.
 */
export function answer(
	question: Question,
	choice: QuestionAnswer,
	options: AnswerOptions = {}
): Promise<Answered | null> {
	const running = pendingAnswers.get(question.id);
	if (running) return running;
	const text = options.text?.trim() || null;
	if (question.reason === 'own_question' && choice === 'yes' && text === null) {
		say(question.id, { key: 'portal.question.empty' });
		return Promise.resolve(null);
	}
	answering.problems.delete(question.id);
	answering.busy.set(question.id, choice);
	const result = sendAnswer(question, choice, text, options).finally(() => {
		pendingAnswers.delete(question.id);
		answering.busy.delete(question.id);
	});
	pendingAnswers.set(question.id, result);
	return result;
}

async function sendAnswer(
	question: Question,
	choice: QuestionAnswer,
	text: string | null,
	options: AnswerOptions
): Promise<Answered | null> {
	let done: Answered;
	try {
		done = await answerQuestion(question.id, choice, text);
	} catch (error) {
		const problem = problemOf(error);
		const sentence = answerProblem(problem, question, 'answer');
		if (problem.status === 409) {
			// Answered elsewhere, withdrawn or no longer asked: what is true now shows.
			void reloadQuestions();
			answering.changes++;
			if (!(options.stays?.() ?? false)) {
				toast.show({ title: sentenceText(sentence, t), text: question.title });
				return null;
			}
		}
		say(question.id, sentence);
		return null;
	}
	const answered = done.question;
	turn++;
	askedAbout.set(answered.id, {
		asins: [question.book?.asin, ...(options.editions ?? [])].filter(
			(asin): asin is string => !!asin
		),
		bookId: question.book?.id ?? null,
		wishId: null
	});
	answering.answered.set(answered.id, answered);
	if (answering.open) answering.open = answering.open.filter((open) => open.id !== answered.id);
	replaceCard(answered);
	remember(done.wish, question, options.editions ?? []);
	answering.changes++;
	refreshCounts();
	// "Für später merken": the server put it on the watchlist, and "Gemerkt" says so.
	if (question.reason === 'not_possible' && choice === 'yes') void reloadWatching().catch(() => {});
	if (options.quiet) return done;
	toast.show({
		title: t('portal.toast.answered'),
		text: question.title,
		undo: () => reopen(answered, { fromToast: true, editions: options.editions }),
		focusAfterUndo: options.focusAfterUndo
	});
	if (toast.current) toasts.set(answered.id, toast.current.id);
	return done;
}

export interface ReopenOptions {
	/** "Rückgängig" in the toast, which is gone by then: a failure comes as a toast of its own. */
	fromToast?: boolean;
	/** Every edition of the book asked about. */
	editions?: readonly string[];
}

/**
 * "Antwort ändern" and "Rückgängig": take the answer back, the request is as before and the
 * question open again. The open question, or null when it did not go through.
 */
export function reopen(question: Question, options: ReopenOptions = {}): Promise<Question | null> {
	const running = pendingReopens.get(question.id);
	if (running) return running;
	answering.problems.delete(question.id);
	answering.reopening.add(question.id);
	const result = sendReopen(question, options).finally(() => {
		pendingReopens.delete(question.id);
		answering.reopening.delete(question.id);
	});
	pendingReopens.set(question.id, result);
	return result;
}

async function sendReopen(question: Question, options: ReopenOptions): Promise<Question | null> {
	// "Antwort ändern" while the toast of that answer still shows: its "Rückgängig" is moot.
	const shown = toasts.get(question.id);
	if (!options.fromToast && shown !== undefined && toast.current?.id === shown) toast.hide();
	toasts.delete(question.id);
	let done: Answered;
	try {
		done = await undoAnswer(question.id);
	} catch (error) {
		const problem = problemOf(error);
		const refused = problem.status === 409 ? await refusedUndo(question, options) : null;
		if (refused?.open) return refused.open;
		const sentence = refused?.sentence ?? answerProblem(problem, question, 'reopen');
		if (options.fromToast) toast.show({ title: sentenceText(sentence, t), text: question.title });
		else say(question.id, sentence);
		return null;
	}
	return reopened(question, done.question, done.wish, options);
}

/** The answer is taken back: the question is open again, and everything follows. */
function reopened(
	question: Question,
	open: Question,
	wish: Wish | null,
	options: ReopenOptions
): Question {
	turn++;
	answering.answered.delete(open.id);
	askedAbout.delete(open.id);
	if (answering.open && !answering.open.some((known) => known.id === open.id)) {
		answering.open = [...answering.open, open];
	}
	replaceCard(open);
	if (wish) remember(wish, open, options.editions ?? []);
	answering.changes++;
	refreshCounts();
	// "Für später merken" taken back: the server took the book off the watchlist again.
	if (question.reason === 'not_possible' && question.answer === 'yes') {
		void reloadWatching().catch(() => {});
	}
	return open;
}

/**
 * The server would not take the answer back (409): look at what is true now. While AudioARR
 * searches with the answer, it cannot change for a moment ("gleich geht es wieder"): "Antwort
 * ändern" stays, and the person tries again. Taken back meanwhile (another tab): the question is
 * open, as asked. Otherwise the answer stands as the server says now, "Antwort ändern" goes
 * where it can no longer change, and the book loads its request again.
 */
async function refusedUndo(
	question: Question,
	options: ReopenOptions
): Promise<{ open?: Question; sentence?: Sentence }> {
	const [now, request] = await Promise.all([
		getQuestion(question.id).catch(() => null),
		getWish(question.request_id).catch(() => null)
	]);
	const asked = request ? askedWish(request, question) : null;
	if (now?.state === 'open') return { open: reopened(question, now, request, options) };
	if (now?.state === 'answered' && asked?.status === 'searching') {
		return { sentence: { key: 'portal.question.searching' } };
	}
	answering.changes++;
	if (now !== null && now.state !== 'answered') {
		// Withdrawn, or no longer asked: the card goes with it.
		answering.answered.delete(now.id);
		askedAbout.delete(now.id);
		if (answering.cards) answering.cards = answering.cards.filter((card) => card.id !== now.id);
		void reloadQuestions();
		return { sentence: { key: 'portal.question.gone' } };
	}
	const known = answering.answered.get(question.id);
	const stands = now ?? (known ? { ...known, can_change: false } : null);
	if (stands) {
		if (answering.answered.has(stands.id)) answering.answered.set(stands.id, stands);
		replaceCard(stands);
	}
	return {
		sentence: { key: stands?.can_change ? 'portal.book.failed' : 'portal.question.fixed' }
	};
}

/**
 * "Meine Hörbücher" shows. True when this starts a visit (it counts what arrived as seen then),
 * false when the person comes back to it from a book's page within the same visit.
 */
export function enterMine(): boolean {
	if (visiting) return false;
	visiting = true;
	return true;
}

/** The person went to another tab: the thank-you cards go, the answered questions are gone. */
export function leaveMine(): void {
	visiting = false;
	answering.answered.clear();
	askedAbout.clear();
	answering.cards = null;
}

/** After logging out or in as someone else: nothing of the person before. */
export function forgetAnswers(): void {
	leaveMine();
	turn++;
	answering.open = null;
	answering.busy.clear();
	answering.reopening.clear();
	answering.problems.clear();
	pendingAnswers.clear();
	pendingReopens.clear();
	toasts.clear();
}
