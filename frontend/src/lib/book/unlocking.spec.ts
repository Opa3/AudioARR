import { afterEach, describe, expect, it, vi } from 'vitest';
import { problemOf } from '#lib/api/problems.ts';
import { ApiError } from '#lib/api/client.ts';
import {
	forgetUnlocks,
	isLocked,
	libraryUrlOf,
	unlock,
	unlocked,
	unlocking,
	unlockProblem
} from './unlocking.svelte.ts';

function answer(body: unknown, status: number) {
	return () =>
		new Response(JSON.stringify(body), {
			status,
			headers: { 'Content-Type': 'application/json' }
		});
}

function serve(reply: (() => Response) | 'offline') {
	const calls: unknown[] = [];
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: string, init: RequestInit = {}) => {
			calls.push({
				key: `${init.method ?? 'GET'} ${url}`,
				body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined
			});
			if (reply === 'offline') throw new TypeError('Failed to fetch');
			return reply();
		})
	);
	return calls;
}

const link = 'https://hoeren.example.org/item/li_rad_1';

describe('unlocking a book', () => {
	afterEach(() => {
		forgetUnlocks();
		vi.unstubAllGlobals();
	});

	it('unlocks once, also after a second tap, and remembers the link', async () => {
		const calls = serve(answer({ book_id: 3, new: true, library_url: link }, 201));
		const first = unlock(3);
		expect(unlocking.has(3)).toBe(true);
		expect(unlock(3)).toBe(first);

		expect(await first).toEqual({ unlocked: true, libraryUrl: link });
		expect(unlocking.size).toBe(0);
		expect(calls).toEqual([{ key: 'POST /api/v1/unlocks', body: { book_id: 3 } }]);
		expect(unlocked.get(3)).toBe(link);
	});

	it('takes an unlock from before as one', async () => {
		serve(answer({ book_id: 3, new: false, library_url: null }, 200));
		expect(await unlock(3)).toEqual({ unlocked: true, libraryUrl: null });
		expect(unlocked.has(3)).toBe(true);
	});

	it('remembers nothing when it did not go through', async () => {
		serve(answer({ detail: 'Das Buch ist nicht in der Bibliothek, frag es an' }, 409));
		const result = await unlock(3);
		expect(result.unlocked).toBe(false);
		expect(unlocked.has(3)).toBe(false);
		expect(unlocking.size).toBe(0);
	});

	it('holds what was unlocked over data that still says locked', () => {
		const hit = { book_id: 3, locked: true, library_url: null };
		expect(isLocked(hit)).toBe(true);
		expect(libraryUrlOf(hit)).toBeNull();

		unlocked.set(3, link);
		expect(isLocked(hit)).toBe(false);
		expect(libraryUrlOf(hit)).toBe(link);
		// Data that knows already goes first.
		expect(libraryUrlOf({ book_id: 3, locked: false, library_url: `${link}?new` })).toBe(
			`${link}?new`
		);
		expect(isLocked({ book_id: null, locked: false })).toBe(false);
	});
});

describe('unlockProblem', () => {
	it('says in the app’s own words when the book is no longer in the library', () => {
		const conflict = problemOf(
			new ApiError(409, { detail: 'Das Buch ist nicht in der Bibliothek, frag es an' })
		);
		expect(unlockProblem(conflict)).toEqual({ key: 'portal.book.unlockGone' });
		const refused = problemOf(
			new ApiError(403, { detail: 'Freischalten darf nur, wer anfragen darf' })
		);
		expect(unlockProblem(refused)).toEqual({ key: 'portal.book.failed' });
		expect(unlockProblem(problemOf(new TypeError('Failed to fetch')))).toEqual({
			key: 'error.network'
		});
	});
});
