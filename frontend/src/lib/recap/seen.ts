import type { Recap, RecapItem } from '#lib/api/recap.ts';
import { readStored, writeStored } from '#lib/storage.ts';

/*
 * What this browser saw of "Seit deinem letzten Besuch", per login, until the cursor moves
 * (prototype-spec §10.7): the key of each item shown, with the time of its event, so that its
 * circle stays grey on the next visit while the others stay bright. A newer event behind the same
 * key is new again. The cursor on the server (`recap_seen_at`) moves only once the person saw
 * everything; until then the recap starts at the same `since`, and a recap with another `since`
 * (the cursor moved, also on another device) starts afresh. One exception: the server looks back
 * at most 30 days, so a cursor further back gives a `since` of `until` minus 30 days, which moves
 * on with every load while the cursor stays (`capped`).
 */

export interface SeenStorage {
	getItem(key: string): string | null;
	setItem(key: string, value: string): void;
	removeItem(key: string): void;
}

/** `localStorage`, never throwing (private mode, blocked storage). */
export const browserStorage: SeenStorage = {
	getItem: (key) => readStored(key),
	setItem: (key, value) => writeStored(key, value),
	removeItem: (key) => writeStored(key, null)
};

/** The server's recap looks back at most this far (`MAX_AGE` in `core/recap.py`). */
export const RECAP_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;

/** Leeway for the rounding of the two times, which the server takes from the same moment. */
const CAP_LEEWAY_MS = 1000;

/**
 * The recap was cut at 30 days: the cursor lies further back, and `since` is `until` minus 30
 * days, new with every load although the cursor did not move.
 */
export function capped(recap: Pick<Recap, 'since' | 'until'>): boolean {
	const since = Date.parse(recap.since);
	const until = Date.parse(recap.until);
	if (!Number.isFinite(since) || !Number.isFinite(until)) return false;
	return until - since >= RECAP_MAX_AGE_MS - CAP_LEEWAY_MS;
}

/**
 * The recap `next` goes on from the one that started at `since`: the cursor did not move
 * between them. The same start, or a start cut at 30 days, which slides along while the cursor
 * stays where it was (a cursor that moved starts where it moved to, within the 30 days).
 */
export function continues(since: string, next: Pick<Recap, 'since' | 'until'>): boolean {
	return since === next.since || capped(next);
}

/**
 * What of `seen` still matters for the recap that starts at `since` with `items`: the items it
 * has, and events after its start (an item further down the list may come back). The rest slid
 * out of the 30 days.
 */
export function seenWithin(
	seen: ReadonlyMap<string, string>,
	since: string,
	items: readonly Pick<RecapItem, 'key'>[]
): Map<string, string> {
	const keys = new Set(items.map((item) => item.key));
	const start = Date.parse(since);
	return new Map([...seen].filter(([key, at]) => keys.has(key) || Date.parse(at) > start));
}

export function seenStorageKey(login: string): string {
	return `audioarr.recap.seen.${login}`;
}

interface Stored {
	since: string;
	keys: Record<string, string>;
}

function parse(value: string | null): Stored | null {
	if (value === null) return null;
	try {
		const found: unknown = JSON.parse(value);
		if (typeof found !== 'object' || found === null) return null;
		const { since, keys } = found as Partial<Stored>;
		if (typeof since !== 'string' || typeof keys !== 'object' || keys === null) return null;
		return { since, keys };
	} catch {
		return null;
	}
}

function remove(login: string, storage: SeenStorage): void {
	try {
		storage.removeItem(seenStorageKey(login));
	} catch {
		// What cannot be forgotten is dropped at the next read with another `since`.
	}
}

/**
 * What this browser saw of the recap `next`: key → time of the event. Kept for a recap that
 * `next` does not go on from (the cursor moved), it is out of date and goes; a broken value
 * counts as none.
 */
export function readSeen(
	login: string,
	next: Pick<Recap, 'since' | 'until'>,
	storage: SeenStorage = browserStorage
): Map<string, string> {
	let value: string | null;
	try {
		value = storage.getItem(seenStorageKey(login));
	} catch {
		return new Map();
	}
	const stored = parse(value);
	if (stored === null || !continues(stored.since, next)) {
		if (value !== null) remove(login, storage);
		return new Map();
	}
	return new Map(
		Object.entries(stored.keys).filter(
			(entry): entry is [string, string] => typeof entry[1] === 'string'
		)
	);
}

/** Keep what was seen of the recap that starts at `since`. */
export function writeSeen(
	login: string,
	since: string,
	seen: ReadonlyMap<string, string>,
	storage: SeenStorage = browserStorage
): void {
	const value: Stored = { since, keys: Object.fromEntries(seen) };
	try {
		storage.setItem(seenStorageKey(login), JSON.stringify(value));
	} catch {
		// Not being able to remember it shows the circles bright again next time, nothing worse.
	}
}

/** The cursor moved: nothing of the old recap needs keeping. */
export function forgetSeen(login: string, storage: SeenStorage = browserStorage): void {
	remove(login, storage);
}

/** Seen: the same key with the same event. */
export function isSeen(
	seen: ReadonlyMap<string, string>,
	item: Pick<RecapItem, 'key' | 'occurred_at'>
): boolean {
	return seen.get(item.key) === item.occurred_at;
}
