import type { CatalogHit } from '#lib/api/catalog.ts';
import { COVERS_MAX, ebookCovers, type CoversAnswer, type CoversQuery } from '#lib/api/ebooks.ts';
import { SvelteMap } from 'svelte/reactivity';

/*
 * The upright covers of the e-books on the shelf (docs/ebooks.md). The catalog only has the
 * square cover of the audiobook; the server looks for the other one, a few per minute. So the
 * page asks for the books it shows, shows what is known, and asks again for the rest.
 */

type Book = Pick<CatalogHit, 'asin' | 'title' | 'authors' | 'series'>;

/** The pause before the next question, and how many of them a page asks. */
const AGAIN_MS = 4_000;
const TRIES = 30;

/** By ASIN; `null`: there is none. Kept while the tab lives. */
const known = new SvelteMap<string, string | null>();
/** Pictures that arrived (`true`) or could not be loaded (`false`), by address. */
const pictures = new SvelteMap<string, boolean>();

export const portraits = {
	of(asin: string): string | null {
		return known.get(asin) ?? null;
	},
	/** The same, but only once its picture is there: nothing half-loaded on a book. */
	shown(asin: string): string | null {
		const url = known.get(asin) ?? null;
		return url !== null && pictures.get(url) === true ? url : null;
	}
};

/** Loads the picture, so that `portraits.shown` can name it. */
export function loadPicture(url: string): void {
	if (pictures.has(url)) return;
	const picture = new Image();
	picture.referrerPolicy = 'no-referrer';
	picture.onload = () => pictures.set(url, true);
	picture.onerror = () => pictures.set(url, false);
	picture.src = url;
}

export interface Wanted {
	books: readonly Book[];
	language: CoversQuery['language'];
	/** The search that found them. */
	query?: string | null;
}

type Ask = (wanted: CoversQuery) => Promise<CoversAnswer>;

/**
 * Asks for the upright covers of `books` until all are settled or nothing more comes. Returns
 * the function that stops asking, for the page that no longer shows them.
 */
export function seekPortraits(
	{ books, language, query }: Wanted,
	ask: Ask = ebookCovers
): () => void {
	let timer: ReturnType<typeof setTimeout> | undefined;
	let stopped = false;

	async function look(tries: number): Promise<void> {
		const open = books.filter((book) => !known.has(book.asin)).slice(0, COVERS_MAX);
		if (open.length === 0) return;
		const answer = await ask({
			language,
			query: query || undefined,
			books: open.map((book) => ({
				title: book.title,
				authors: book.authors,
				series: book.series[0]?.name
			}))
		});
		open.forEach((book, index) => {
			const url = answer.covers[index] ?? null;
			// While the server still looks, "none" only means "not yet".
			if (url !== null || !answer.pending) known.set(book.asin, url);
		});
		const more = answer.pending || open.length === COVERS_MAX;
		if (!stopped && more && tries > 1) {
			timer = setTimeout(() => void look(tries - 1).catch(() => {}), AGAIN_MS);
		}
	}

	// Without an answer the books keep their square covers.
	void look(TRIES).catch(() => {});
	return () => {
		stopped = true;
		clearTimeout(timer);
	};
}

/** For tests: nothing is known any more. */
export function forgetPortraits(): void {
	known.clear();
	pictures.clear();
}
