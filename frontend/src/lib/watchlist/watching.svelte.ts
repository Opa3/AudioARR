import { can, type UserInfo } from '#lib/api/auth.ts';
import {
	followSeries,
	getWatchKeys,
	unfollowSeries,
	unwatchBook,
	watchBook
} from '#lib/api/watchlist.ts';

/**
 * What the logged-in person watches (AP-182), shared by every "Für später merken" and "Serie
 * folgen" button. Loaded once by the request app's layout.
 */
export const watching = $state({
	/** Edition ASIN → watchlist item. */
	items: {} as Record<string, number>,
	/** Series ASIN → follow. */
	series: {} as Record<string, number>,
	/** May put books on the watchlist (`request`). */
	canWatch: false,
	/** May follow series (`request_series`, like asking for a whole one). */
	canFollow: false
});

export async function loadWatching(user: UserInfo | null | undefined): Promise<void> {
	watching.canWatch = can(user, 'request');
	watching.canFollow = can(user, 'request_series');
	if (!watching.canWatch) {
		watching.items = {};
		watching.series = {};
		return;
	}
	try {
		const keys = await getWatchKeys();
		watching.items = keys.items;
		watching.series = keys.series;
	} catch {
		// The buttons show "Merken" then; pressing one loads again.
	}
}

/** Ask again what is watched and followed, after something else changed it. */
export async function reloadWatching(): Promise<void> {
	const keys = await getWatchKeys();
	watching.items = keys.items;
	watching.series = keys.series;
}

/**
 * "Für später merken" on a book (request app): keep it in mind only, so that its release day
 * asks for nothing (`request_on_release: false`), or take it off again. True when it is kept
 * now. What is known here follows at once; asking again afterwards may fail without harm.
 */
export async function toggleSave(asin: string): Promise<boolean> {
	const item = watching.items[asin];
	if (item === undefined) {
		const saved = await watchBook(asin, false);
		watching.items = { ...watching.items, [asin]: saved.id };
	} else {
		await unwatchBook(item);
		watching.items = Object.fromEntries(
			Object.entries(watching.items).filter(([, id]) => id !== item)
		);
	}
	try {
		await reloadWatching();
	} catch {
		// The next load of the frame asks again.
	}
	return watching.items[asin] !== undefined;
}

/** Follow the series of `asin`, or stop. */
export async function toggleFollow(asin: string): Promise<void> {
	const follow = watching.series[asin];
	if (follow === undefined) await followSeries(asin);
	else await unfollowSeries(follow);
	await reloadWatching();
}
