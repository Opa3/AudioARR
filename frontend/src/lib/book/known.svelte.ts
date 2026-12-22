import type { WishRef } from '#lib/api/catalog.ts';
import { SvelteMap, SvelteSet } from 'svelte/reactivity';

/*
 * The newest request this tab knows for a book, by edition ASIN: written after asking for it,
 * "Rückgängig", withdrawing and restoring, and by every load of the book. A request is for the
 * book, so every edition of it gets the same entry. `null`: no open request. Places that show a
 * book from older data (a row loaded before the request) read it through `wishOf`, so that the
 * view under the sheet says the new state at once; the open book follows its entry too (the
 * toast's "Rückgängig" after the sheet went on to another book).
 */
export const knownWishes = new SvelteMap<string, WishRef | null>();

/**
 * The requests the person withdrew in this tab, by id, until restored. The server leaves
 * withdrawn requests out of "Seit deinem letzten Besuch", so the circles and the story learn it
 * here and say "Zurückgezogen" (`lib/recap/cards.ts`).
 */
export const withdrawnHere = new SvelteSet<number>();

/** Every write counts, so that a load can tell whether something newer came in meanwhile. */
let writes = 0;
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- bookkeeping, nothing renders from it
const writtenAt = new Map<string, number>();

function write(asins: Iterable<string>, wish: WishRef | null, since: number | null): void {
	// Whether a question waits goes along: the covers say "Frage an dich" from it.
	const entry =
		wish === null
			? null
			: { id: wish.id, status: wish.status, mine: wish.mine, asks_you: wish.asks_you };
	for (const asin of new Set(asins)) {
		if (since !== null && (writtenAt.get(asin) ?? 0) > since) continue;
		writtenAt.set(asin, ++writes);
		const known = knownWishes.get(asin);
		// Unchanged entries are left alone, so that nothing reacts to news that is none.
		if (
			known !== undefined &&
			sameWish(known, entry) &&
			known?.mine === entry?.mine &&
			known?.asks_you === entry?.asks_you
		) {
			continue;
		}
		knownWishes.set(asin, entry);
	}
}

/** Remember `wish` for every edition in `asins` (one book): what an action of the person did. */
export function rememberWish(asins: Iterable<string>, wish: WishRef | null): void {
	write(asins, wish, null);
}

/** Take before asking the server for a book, and pass to `rememberLoaded` with its answer. */
export function knownMark(): number {
	return writes;
}

/**
 * Remember what a load says that started at `mark`, except for editions something newer was
 * learnt for meanwhile: an answer asked for before a request went out does not know of it yet.
 */
export function rememberLoaded(asins: Iterable<string>, wish: WishRef | null, mark: number): void {
	write(asins, wish, mark);
}

/** The open request of `hit` as this tab knows it: what a book learnt last, else the hit's. */
export function wishOf(hit: { asin: string; wish: WishRef | null }): WishRef | null {
	const known = knownWishes.get(hit.asin);
	return known === undefined ? hit.wish : known;
}

/** The same request in the same status (or both none). */
export function sameWish(a: WishRef | null, b: WishRef | null): boolean {
	if (a === null || b === null) return a === b;
	return a.id === b.id && a.status === b.status;
}

/** Forget everything (tests, and a change of login). */
export function forgetWishes(): void {
	knownWishes.clear();
	writtenAt.clear();
	withdrawnHere.clear();
}
