/** Own requests in the request app (AP-190). */
import { resolve } from '$app/paths';
import type { ResolvedPathname } from '$app/types';
import type { WishStatus } from '#lib/api/catalog.ts';
import type { Wish } from '#lib/api/wishes.ts';
import { bookHref } from '#lib/discover/links.ts';
import type { LiveEvent } from '#lib/live.ts';

/** Nothing is downloaded yet (`core.wishes.WITHDRAWABLE`): the request can be taken back. */
const withdrawableStatuses: readonly WishStatus[] = [
	'awaiting_approval',
	'pending',
	'searching',
	'not_found'
];

/**
 * The person may withdraw the request here, and "Rückgängig" can put it back: a book or series
 * request (not a volume) that the server lets go and that stands, with every volume, where
 * nothing is downloaded yet (`core.wishes.withdrawable`). Someone who manages requests may
 * cancel more on the server; the request app offers them only what it can undo.
 */
export function mayWithdraw(
	wish: Pick<Wish, 'actions' | 'parent_id' | 'status' | 'volumes'>
): boolean {
	return (
		wish.actions.includes('cancel') &&
		wish.parent_id === null &&
		withdrawableStatuses.includes(wish.status) &&
		wish.volumes.every((volume) => withdrawableStatuses.includes(volume.status))
	);
}

/** Only what the person may do with their own request: withdraw it while it waits. */
export function ownActions(wish: Wish): Wish {
	const withdraw = mayWithdraw(wish);
	return { ...wish, actions: wish.actions.filter((action) => action === 'cancel' && withdraw) };
}

/** The event is about this request or one of its volumes. */
export function concerns(
	wish: Pick<Wish, 'id' | 'volumes'>,
	event: Pick<LiveEvent, 'wish_id'>
): boolean {
	const id = event.wish_id;
	if (id === null) return false;
	return id === wish.id || wish.volumes.some((volume) => volume.id === id);
}

/**
 * The edition whose book shows this request: the book says most about it (portal "Buch als
 * Bühne"). Null for a whole series and for a book without an ASIN, which keep the request's own
 * page.
 */
export function requestBookAsin(wish: Pick<Wish, 'series' | 'book'>): string | null {
	return wish.series ? null : (wish.book?.asin ?? null);
}

/** Where an own request opens: its book, else the request's own page. */
export function requestHref(wish: Pick<Wish, 'id' | 'series' | 'book'>): ResolvedPathname {
	const asin = requestBookAsin(wish);
	return asin ? bookHref(asin) : resolve('/app/requests/[id]', { id: String(wish.id) });
}
