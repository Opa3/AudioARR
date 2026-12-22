import type { CatalogHit, Language, WishRef, WishStatus } from '#lib/api/catalog.ts';
import type { Question } from '#lib/api/questions.ts';
import type { Wish } from '#lib/api/wishes.ts';
import { wishAsks } from '#lib/portal/state.ts';
import type { BookQuestion } from './actions.ts';

/*
 * The question on a book (prototype-spec §7.3, §7.5; docs/oberflaeche.md#request-app-nutzer):
 * which one the book shows, the facts of what it offers, and what the covers learn from it. The
 * answers themselves go through the answering store (`lib/mine/answering.svelte.ts`), the same
 * as on "Meine Hörbücher".
 */

/** The server takes at most this many characters for the own words (`core/questions.py`). */
export const ANSWER_MAX_LENGTH = 1000;

/** A question the book shows: open, or answered while the answer can still change. */
function shown(question: Question | null | undefined): Question | null {
	if (!question) return null;
	if (question.state === 'open') return question;
	return question.state === 'answered' && question.can_change ? question : null;
}

export interface QuestionSources {
	/** The own open request for the book as loaded (`getWish`); null when there is none. */
	own: Pick<Wish, 'id' | 'question'> | null;
	/** What the answering store knows about the book (`questionFor`). */
	stored: Question | null;
	/** The own request was loaded after the last answer or undo in this tab. */
	ownFresh: boolean;
}

/**
 * The question the book shows. While the book has an open own request, its question
 * (`WishOut.question`), unless an answer or an undo in this tab came after the request was
 * loaded: then what the store knows about that request is newer, until the request is loaded
 * again. Without an own request (it ended, it took another book, "Geht gerade nicht" turned it
 * down) only the store knows the question.
 */
export function bookQuestion({ own, stored, ownFresh }: QuestionSources): Question | null {
	if (own === null) return shown(stored);
	const newer =
		!ownFresh && stored !== null && (stored.wish_id === own.id || stored.request_id === own.id);
	return shown(newer ? stored : own.question);
}

/** What `bookActions` needs to know about the question. */
export function asBookQuestion(question: Question): BookQuestion {
	return {
		reason: question.reason,
		open: question.state === 'open',
		answer: question.answer,
		canChange: question.can_change
	};
}

/** The facts the pills under the names show. */
export type FactSource = Pick<CatalogHit, 'runtime_minutes' | 'language' | 'abridged' | 'kind'>;

function spoken(code: unknown): Language | null {
	return code === 'de' || code === 'en' ? code : null;
}

/**
 * The facts of what an open question offers, for the pills (prototype: "6 Std. · Deutsch ·
 * Gekürzt" while it asks about the abridged version): the offered edition where the question
 * names one, else what its reason changes; a fact the question does not tell stays out rather
 * than showing the book's own, which would describe something else.
 */
export function offerFacts(
	question: Pick<Question, 'reason' | 'params' | 'offer' | 'offer_edition'>,
	book: FactSource
): FactSource {
	const edition = question.offer_edition;
	if (edition) {
		return {
			runtime_minutes: edition.runtime_minutes,
			language: edition.language,
			abridged: edition.abridged,
			kind: edition.kind
		};
	}
	const { params } = question;
	const minutes = typeof params.runtime_minutes === 'number' ? params.runtime_minutes : null;
	switch (question.reason) {
		case 'abridged_only':
			return { runtime_minutes: minutes, language: book.language, abridged: true, kind: book.kind };
		case 'other_language':
			return {
				runtime_minutes: null,
				language: spoken(params.language) ?? book.language,
				abridged: book.abridged,
				kind: book.kind
			};
		case 'in_library':
			// Another book: only its language is known here.
			return {
				runtime_minutes: null,
				language: spoken(params.language) ?? question.offer?.language ?? book.language,
				abridged: null,
				kind: null
			};
		case 'audio_drama_only':
			return {
				runtime_minutes: null,
				language: book.language,
				abridged: null,
				kind: 'audio_drama'
			};
		default:
			return book;
	}
}

/** The wish an answer was about, in the request the answer gives back (a volume of a series). */
export function askedWish(request: Wish, question: Pick<Question, 'wish_id'>): Wish | null {
	if (request.id === question.wish_id) return request;
	return request.volumes.find((volume) => volume.id === question.wish_id) ?? null;
}

/**
 * Whether a question waits on the own request, for the covers, after it was loaded again: its
 * own question or a volume's, and for a volume also one about its series, which only the hit
 * of the book knows (`asks_you`).
 */
export function asksAbout(
	found: Pick<Wish, 'question' | 'volumes' | 'parent_id'>,
	before: Pick<WishRef, 'asks_you'> | null
): boolean {
	return wishAsks(found) || (found.parent_id !== null && (before?.asks_you ?? false));
}

/**
 * The statuses in which a request searches on, where a "no" may have kept it searching: waiting
 * for the next search, searching, not found yet.
 */
const SEARCHING_ON: ReadonlySet<WishStatus> = new Set<WishStatus>([
	'pending',
	'searching',
	'not_found'
]);

/** The request as far as the sentence after a "no" needs it. */
export type SearchingRequest = Pick<Wish, 'id' | 'status' | 'question'>;

/**
 * Whether the book asks for the answered questions of its own request
 * (`listQuestions({ wish_id, state: 'answered', mine: true })`): it searches on, no question waits
 * on it, and it does not bring its newest answer along, as `WishOut.question` does only while
 * the answer can change or a search runs.
 */
export function asksForAnswers(own: SearchingRequest | null): boolean {
	return own !== null && SEARCHING_ON.has(own.status) && own.question === null;
}

/** The newest answered question about the request itself, among `questions`. */
export function newestAnswer(questions: readonly Question[], wishId: number): Question | null {
	let newest: Question | null = null;
	for (const found of questions) {
		if (found.wish_id !== wishId || found.state !== 'answered' || found.answer === null) continue;
		if (newest === null || found.id > newest.id) newest = found;
	}
	return newest;
}

/**
 * The answer the hint speaks of after a "no" (`laterWords`, "Die ungekürzte Fassung gibt es noch
 * nicht."): the newest answer about the own request while it searches on and no question waits,
 * if that answer was "no". `known`: the newest answer the book learnt before, from the request or
 * from asking (`asksForAnswers`); the newer of the two counts.
 */
export function answerBefore(
	own: SearchingRequest | null,
	known: Question | null
): Question | null {
	if (own === null || !SEARCHING_ON.has(own.status) || own.question?.state === 'open') return null;
	let newest: Question | null = null;
	for (const found of [own.question, known]) {
		if (!found || found.wish_id !== own.id || found.state !== 'answered') continue;
		if (newest === null || found.id > newest.id) newest = found;
	}
	return newest?.answer === 'no' ? newest : null;
}
