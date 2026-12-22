import { describe, expect, it } from 'vitest';
import {
	capped,
	continues,
	forgetSeen,
	isSeen,
	readSeen,
	seenStorageKey,
	seenWithin,
	writeSeen,
	type SeenStorage
} from './seen.ts';

const SINCE = '2026-11-20T17:00:00Z';
const UNTIL = '2026-11-26T08:30:00Z';
const RECAP = { since: SINCE, until: UNTIL };

/** A recap cut at 30 days, loaded at `until`: its `since` slides along with every load. */
function cut(until: string) {
	return { since: new Date(Date.parse(until) - 30 * 24 * 60 * 60 * 1000).toISOString(), until };
}

function memory(): SeenStorage & { values: Map<string, string> } {
	const values = new Map<string, string>();
	return {
		values,
		getItem: (key) => values.get(key) ?? null,
		setItem: (key, value) => void values.set(key, value),
		removeItem: (key) => void values.delete(key)
	};
}

const broken: SeenStorage = {
	getItem: () => {
		throw new Error('blocked');
	},
	setItem: () => {
		throw new Error('blocked');
	},
	removeItem: () => {
		throw new Error('blocked');
	}
};

describe('what this browser saw', () => {
	it('is kept per login for the recap that starts at the same time', () => {
		const storage = memory();
		writeSeen('mara', SINCE, new Map([['ready:7', '2026-11-25T10:00:00Z']]), storage);

		expect(storage.values.has(seenStorageKey('mara'))).toBe(true);
		expect(readSeen('mara', RECAP, storage)).toEqual(
			new Map([['ready:7', '2026-11-25T10:00:00Z']])
		);
		expect(readSeen('alex', RECAP, storage).size).toBe(0);
	});

	it('goes once the recap starts elsewhere: the cursor moved', () => {
		const storage = memory();
		writeSeen('mara', SINCE, new Map([['ready:7', '2026-11-25T10:00:00Z']]), storage);

		expect(readSeen('mara', { since: '2026-11-26T08:00:00Z', until: UNTIL }, storage).size).toBe(0);
		expect(storage.values.size).toBe(0);
	});

	it('stays while the recap is cut at 30 days and its start slides from load to load', () => {
		const storage = memory();
		const first = cut('2026-11-26T08:30:00.429Z');
		writeSeen('mara', first.since, new Map([['ready:7', '2026-11-25T10:00:00Z']]), storage);

		expect(readSeen('mara', cut('2026-11-26T08:30:03.867Z'), storage)).toEqual(
			new Map([['ready:7', '2026-11-25T10:00:00Z']])
		);
		// The cursor moved meanwhile: the recap starts there, within the 30 days.
		expect(
			readSeen('mara', { since: '2026-11-26T08:31:00Z', until: '2026-11-26T09:00:00Z' }, storage)
				.size
		).toBe(0);
		expect(storage.values.size).toBe(0);
	});

	it('goes when the cursor moved here', () => {
		const storage = memory();
		writeSeen('mara', SINCE, new Map([['ready:7', '2026-11-25T10:00:00Z']]), storage);

		forgetSeen('mara', storage);

		expect(readSeen('mara', RECAP, storage).size).toBe(0);
	});

	it('counts a broken value as none', () => {
		const storage = memory();
		for (const value of ['{', 'null', '"text"', '{"since":1}', `{"since":"${SINCE}"}`]) {
			storage.values.set(seenStorageKey('mara'), value);
			expect(readSeen('mara', RECAP, storage).size).toBe(0);
		}
		storage.values.set(
			seenStorageKey('mara'),
			JSON.stringify({ since: SINCE, keys: { 'ready:7': 3, 'offer:2': '2026-11-24T00:00:00Z' } })
		);
		expect(readSeen('mara', RECAP, storage)).toEqual(
			new Map([['offer:2', '2026-11-24T00:00:00Z']])
		);
	});

	it('never throws when the browser keeps nothing', () => {
		expect(() => writeSeen('mara', SINCE, new Map([['ready:7', 'x']]), broken)).not.toThrow();
		expect(readSeen('mara', RECAP, broken).size).toBe(0);
		expect(() => forgetSeen('mara', broken)).not.toThrow();
	});
});

describe('a recap cut at 30 days', () => {
	it('starts 30 days before it was loaded', () => {
		expect(capped(cut('2026-11-26T08:30:00.429Z'))).toBe(true);
		expect(
			capped({ since: '2026-10-27T08:30:00.429372Z', until: '2026-11-26T08:30:00.429372Z' })
		).toBe(true);
		expect(capped(RECAP)).toBe(false);
		expect(capped({ since: 'later', until: UNTIL })).toBe(false);
	});

	it('goes on from the one before, as one with the same start does', () => {
		expect(continues(SINCE, RECAP)).toBe(true);
		expect(continues(cut(UNTIL).since, cut('2026-11-26T09:00:00Z'))).toBe(true);
		// A cursor further back that slid out of the 30 days.
		expect(continues('2026-10-01T00:00:00Z', cut(UNTIL))).toBe(true);
		expect(continues(SINCE, { since: '2026-11-25T12:00:00Z', until: UNTIL })).toBe(false);
	});

	it('keeps what was seen of its items and of what came after its start', () => {
		const seen = new Map([
			['question:3', '2026-10-01T10:00:00Z'],
			['ready:7', '2026-11-25T10:00:00Z'],
			['progress:8', '2026-10-20T10:00:00Z']
		]);
		expect(seenWithin(seen, '2026-10-27T08:30:00Z', [{ key: 'question:3' }])).toEqual(
			new Map([
				['question:3', '2026-10-01T10:00:00Z'],
				['ready:7', '2026-11-25T10:00:00Z']
			])
		);
	});
});

describe('a seen item', () => {
	it('is the same key with the same event; a newer event is new again', () => {
		const seen = new Map([['progress:7', '2026-11-25T10:00:00Z']]);
		expect(isSeen(seen, { key: 'progress:7', occurred_at: '2026-11-25T10:00:00Z' })).toBe(true);
		expect(isSeen(seen, { key: 'progress:7', occurred_at: '2026-11-26T07:00:00Z' })).toBe(false);
		expect(isSeen(seen, { key: 'ready:8', occurred_at: '2026-11-25T10:00:00Z' })).toBe(false);
	});
});
