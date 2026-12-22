/**
 * What "Meine Hörbücher" shows, and in which group (prototype-spec §8, docs/oberflaeche.md
 * #request-app-nutzer): the questions to the person, what arrived in the last 30 days, what is
 * on its way, the bookmarked books, and everything older or ended under "Früher". Every own
 * request stands in one group only; one that asks the person shows as its question.
 */
import type { Question } from '#lib/api/questions.ts';
import type { WatchlistItem } from '#lib/api/watchlist.ts';
import type { Wish } from '#lib/api/wishes.ts';
import { wayLine, type WayLine } from '#lib/book/journey.ts';
import { portalState, type Standing } from '#lib/portal/state.ts';

/** "Bereit zum Hören" holds what arrived in these last days; older is under "Früher". */
export const READY_DAYS = 30;

const DAY_MS = 24 * 60 * 60 * 1000;

export interface MineInput {
	/** The person's own requests, books and series without their volumes (`listWishes`). */
	wishes: readonly Wish[];
	/** The open questions about them (`listQuestions({ state: 'open', mine: true })`). */
	questions: readonly Question[];
	/** The watchlist (`listWatchlist`). */
	bookmarks: readonly WatchlistItem[];
	/** Now, in milliseconds. */
	now: number;
	locale: string;
	/** New requests of the person wait for an admin (`Me.requires_approval`), for the steps. */
	approval: boolean;
}

export interface ReadyItem {
	wish: Wish;
	standing: Standing;
}

export interface WayItem {
	wish: Wish;
	standing: Standing;
	/** "Schritt {n} von 4: {Text}" and the four-part bar. */
	line: WayLine;
}

export interface EarlierItem {
	wish: Wish;
	/** Its word ("Bereit zum Hören", "Nicht mehr angefragt", "Geht gerade nicht"). */
	standing: Standing | null;
}

export interface Mine {
	/**
	 * "Fragen an dich": the open questions in the server's order, joined by open ones that only a
	 * request carries so far (`WishOut.question` of it or of a volume).
	 */
	questions: Question[];
	/** "Bereit zum Hören": ready, arrived in the last `READY_DAYS` days, newest first. */
	ready: ReadyItem[];
	/** "Unterwegs": open, not ready, no question waiting, newest request first. */
	way: WayItem[];
	/** "Gemerkt": bookmarked books, not the books of followed series, newest first. */
	saved: WatchlistItem[];
	/** "Früher": ready longer ago, and requests that ended, newest first. */
	earlier: EarlierItem[];
	/** Nothing at all to show. */
	empty: boolean;
}

/**
 * When a request arrived: `fulfilled_at` (set on arrival since PR #132; older requests have
 * none), else the last change. Only for order and groups; never printed, as the last change may
 * be wrong by days. The card's line takes `fulfilled_at` alone (`arrivalLine`).
 */
export function arrivedAt(wish: Pick<Wish, 'fulfilled_at' | 'updated_at'>): string {
	return wish.fulfilled_at ?? wish.updated_at;
}

function time(iso: string | null | undefined): number {
	const ms = iso ? Date.parse(iso) : Number.NaN;
	return Number.isNaN(ms) ? 0 : ms;
}

function newestArrival(a: { wish: Wish }, b: { wish: Wish }): number {
	return time(arrivedAt(b.wish)) - time(arrivedAt(a.wish));
}

/** The open questions, joined by open ones the requests carry that the list does not have. */
function openQuestions(questions: readonly Question[], wishes: readonly Wish[]): Question[] {
	const byId = new Map<number, Question>();
	for (const question of questions) byId.set(question.id, question);
	for (const wish of wishes) {
		for (const question of [wish.question, ...wish.volumes.map((volume) => volume.question)]) {
			if (question?.state === 'open' && !byId.has(question.id)) byId.set(question.id, question);
		}
	}
	return [...byId.values()].filter((question) => question.state === 'open');
}

/** The groups of "Meine Hörbücher". */
export function mineGroups(input: MineInput): Mine {
	// Upgrades look for a better release of a book in the library: nothing the person asked for.
	const own = input.wishes.filter((wish) => wish.parent_id === null && wish.replaces === null);
	const questions = openQuestions(input.questions, own);
	const asking = new Set(questions.map((question) => question.request_id));
	const since = input.now - READY_DAYS * DAY_MS;

	const ready: ReadyItem[] = [];
	const way: WayItem[] = [];
	const earlier: EarlierItem[] = [];
	for (const wish of own) {
		// Asks the person: its question card says it all (and "Geht gerade nicht" is no end yet).
		if (asking.has(wish.id)) continue;
		const standing = portalState(
			{ status: wish.status, progress: wish.progress ?? null },
			input.locale
		);
		if (standing?.state === 'ready') {
			if (time(arrivedAt(wish)) >= since) ready.push({ wish, standing });
			else earlier.push({ wish, standing });
		} else if (standing !== null && standing.step !== null) {
			way.push({ wish, standing, line: wayLine(standing, { approval: input.approval }) });
		} else {
			earlier.push({ wish, standing });
		}
	}
	ready.sort(newestArrival);
	way.sort((a, b) => time(b.wish.created_at) - time(a.wish.created_at));
	earlier.sort(newestArrival);

	const saved = input.bookmarks
		.filter((item) => item.from_series === null && item.book.asin !== null)
		.sort((a, b) => time(b.added_at) - time(a.added_at));

	return {
		questions,
		ready,
		way,
		saved,
		earlier,
		empty: questions.length + ready.length + way.length + saved.length + earlier.length === 0
	};
}

/**
 * The cards of "Fragen an dich" after a load (prototype-spec §7.4): the earlier order stays; a
 * question answered in this visit stays where it was as its thank-you card (`answered`); new
 * open questions come at the end; one that is gone and was not answered here goes.
 */
export function questionCards(
	previous: readonly Question[],
	open: readonly Question[],
	answered: ReadonlyMap<number, Question>
): Question[] {
	const fresh = new Map(open.map((question) => [question.id, question]));
	const cards: Question[] = [];
	const shown = new Set<number>();
	for (const card of previous) {
		const now = answered.get(card.id) ?? fresh.get(card.id);
		if (!now || shown.has(now.id)) continue;
		cards.push(now);
		shown.add(now.id);
	}
	for (const question of open) {
		if (shown.has(question.id)) continue;
		cards.push(question);
		shown.add(question.id);
	}
	return cards;
}
