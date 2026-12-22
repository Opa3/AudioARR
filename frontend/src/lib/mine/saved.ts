/**
 * "Gemerkt" in "Meine Hörbücher" (prototype-spec §8): the bookmarked books as the covers of
 * Entdecken (`CoverTile`), which take a catalog hit. The watchlist knows less than a hit: the
 * request for a book is known here only when it is the person's own.
 */
import type { Language, WishRef } from '#lib/api/catalog.ts';
import type { DiscoverHit } from '#lib/api/discover.ts';
import type { WatchlistItem } from '#lib/api/watchlist.ts';
import type { Wish } from '#lib/api/wishes.ts';
import { wishAsks } from '#lib/portal/state.ts';

function language(code: string): Language | null {
	return code === 'de' || code === 'en' ? code : null;
}

/** The own requests and their volumes, by id. */
function ownById(wishes: readonly Wish[]): Map<number, Wish> {
	const byId = new Map<number, Wish>();
	for (const wish of wishes) {
		byId.set(wish.id, wish);
		for (const volume of wish.volumes) byId.set(volume.id, volume);
	}
	return byId;
}

/**
 * The bookmarked books (`mineGroups().saved`, each with an ASIN) as cover tiles. The own open
 * request for one says where it stands; someone else's says nothing, as its state is not known
 * here (the book says it once opened). A book in the library says "In der Bibliothek", as the
 * Merkliste does: the watchlist does not tell whether the own account in Audiobookshelf shows
 * it, and "Bereit zum Hören" would promise that.
 */
export function savedHits(items: readonly WatchlistItem[], wishes: readonly Wish[]): DiscoverHit[] {
	const own = ownById(wishes);
	const hits: DiscoverHit[] = [];
	for (const item of items) {
		const { book } = item;
		if (book.asin === null) continue;
		const request = item.wish_id !== null ? own.get(item.wish_id) : undefined;
		const wish: WishRef | null = request
			? { id: request.id, status: request.status, mine: true, asks_you: wishAsks(request) }
			: null;
		const owned = item.state === 'owned';
		hits.push({
			asin: book.asin,
			title: book.title,
			subtitle: null,
			authors: book.authors,
			narrators: [],
			series: book.series ? [{ name: book.series, position: book.position, asin: null }] : [],
			language: language(book.language),
			abridged: null,
			kind: null,
			runtime_minutes: null,
			release_date: book.release_date,
			cover_url: book.cover_url,
			book_id: book.id,
			wish,
			owned,
			locked: owned,
			source: 'audible'
		});
	}
	return hits;
}
