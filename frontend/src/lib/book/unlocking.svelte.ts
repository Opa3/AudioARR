import { problemOf, type Problem } from '#lib/api/problems.ts';
import { unlockBook } from '#lib/api/unlocks.ts';
import { SvelteMap, SvelteSet } from 'svelte/reactivity';
import type { Sentence } from './actions.ts';

/*
 * "Freischalten" on a book (docs/oberflaeche.md#ein-hörbuch): while each person sees only their
 * own books in Audiobookshelf (docs/bibliothek.md#jede-person-sieht-nur-ihre-bücher), a book of
 * the library that the own account does not show carries `locked`, and one tap unlocks it
 * there. There is no toast and no "Rückgängig": nothing takes an unlock back. The work lives
 * here and not in the book, so that closing the sheet during the spinner still unlocks, and
 * what was unlocked holds for every place of this tab, also where a list loaded before still
 * says `locked`.
 */

/** Books (by `book_id`) whose "Freischalten" is on its way. */
export const unlocking = new SvelteSet<number>();

/**
 * Books (by `book_id`) unlocked in this tab, with the link the server gave (`null`: none
 * known). They stay: an unlock is never taken back, and data loaded before it, or a reload
 * that started before it, still says `locked`.
 */
export const unlocked = new SvelteMap<number, string | null>();

export type UnlockResult =
	{ unlocked: true; libraryUrl: string | null } | { unlocked: false; problem: Problem };

// eslint-disable-next-line svelte/prefer-svelte-reactivity -- the unlocks on their way; `unlocking` is what renders
const pending = new Map<number, Promise<UnlockResult>>();

/** "Freischalten": unlock the book once; a second tap while it is on its way gets the same. */
export function unlock(bookId: number): Promise<UnlockResult> {
	const running = pending.get(bookId);
	if (running) return running;
	const result = send(bookId).finally(() => {
		pending.delete(bookId);
		unlocking.delete(bookId);
	});
	pending.set(bookId, result);
	unlocking.add(bookId);
	return result;
}

async function send(bookId: number): Promise<UnlockResult> {
	try {
		const answer = await unlockBook(bookId);
		unlocked.set(bookId, answer.library_url);
		return { unlocked: true, libraryUrl: answer.library_url };
	} catch (error) {
		return { unlocked: false, problem: problemOf(error) };
	}
}

/**
 * What the book says where its sentence stands after unlocking failed: that the book is no
 * longer in the library (409, it can be requested then; the server's own sentence is German
 * only), else that it did not work, or the sentence about the missing connection.
 */
export function unlockProblem(problem: Problem): Sentence {
	if (problem.status === null) return { key: 'error.network' };
	if (problem.status === 409) return { key: 'portal.book.unlockGone' };
	return { key: 'portal.book.failed' };
}

type Hit = { book_id: number | null; locked?: boolean };

/** The book is there, but the own account in Audiobookshelf does not show it, as this tab knows. */
export function isLocked(hit: Hit): boolean {
	return hit.locked === true && !(hit.book_id !== null && unlocked.has(hit.book_id));
}

/** The link to the book in Audiobookshelf, as this tab knows it; none while it is locked. */
export function libraryUrlOf(hit: Hit & { library_url?: string | null }): string | null {
	if (isLocked(hit)) return null;
	return hit.library_url ?? (hit.book_id !== null ? (unlocked.get(hit.book_id) ?? null) : null);
}

/** Forget what was unlocked (tests). */
export function forgetUnlocks(): void {
	unlocked.clear();
}
