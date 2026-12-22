import { afterEach, describe, expect, it, vi } from 'vitest';
import type { UserInfo } from '#lib/api/auth.ts';
import { loadWatching, toggleFollow, toggleSave, watching } from './watching.svelte.ts';

function json(body: unknown, status = 200): Response {
	return new Response(status === 204 ? null : JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

const user = (permissions: string[]): UserInfo =>
	({ name: 'anna', role: 'user', method: 'oidc', permissions }) as unknown as UserInfo;

describe('watching', () => {
	afterEach(() => vi.unstubAllGlobals());

	it('asks nothing for people who may not request', async () => {
		const fetchMock = vi.fn(async () => json({ items: {}, series: {} }));
		vi.stubGlobal('fetch', fetchMock);

		await loadWatching(user([]));

		expect(fetchMock).not.toHaveBeenCalled();
		expect(watching.canWatch).toBe(false);
	});

	it('knows what is kept by every edition, and follows and stops following a series', async () => {
		const answers = [
			json({ items: { B0NEW00001: 7, B0NEW0000K: 7 }, series: {} }),
			json({ id: 4 }, 201),
			json({ items: { B0NEW00001: 7, B0NEW0000K: 7 }, series: { B0WOTDE000: 4 } }),
			json(null, 204),
			json({ items: { B0NEW00001: 7, B0NEW0000K: 7 }, series: {} })
		];
		const fetchMock = vi.fn(async () => answers.shift() ?? json({}));
		vi.stubGlobal('fetch', fetchMock);

		await loadWatching(user(['request', 'request_series']));
		expect(watching.canWatch).toBe(true);
		expect(watching.canFollow).toBe(true);
		// One book, two editions: either one says it is kept.
		expect(watching.items.B0NEW0000K).toBe(7);

		await toggleFollow('B0WOTDE000');
		expect(watching.series).toEqual({ B0WOTDE000: 4 });
		await toggleFollow('B0WOTDE000');

		expect(fetchMock).toHaveBeenNthCalledWith(
			2,
			'/api/v1/watchlist/series',
			expect.objectContaining({ method: 'POST', body: '{"series_asin":"B0WOTDE000"}' })
		);
		expect(fetchMock).toHaveBeenNthCalledWith(
			4,
			'/api/v1/watchlist/series/4',
			expect.objectContaining({ method: 'DELETE' })
		);
		expect(watching.series).toEqual({});
		expect(watching.items.B0NEW00001).toBe(7);
	});

	it('saves a book for later without asking for it on its release day', async () => {
		const answers = [
			json({ items: {}, series: {} }),
			json({ id: 9 }, 201),
			json({ items: { B0LATER001: 9, B0LATER00K: 9 }, series: {} }),
			json(null, 204)
		];
		const fetchMock = vi.fn(async () => answers.shift() ?? json({}, 500));
		vi.stubGlobal('fetch', fetchMock);

		await loadWatching(user(['request']));
		expect(await toggleSave('B0LATER001')).toBe(true);
		expect(watching.items.B0LATER00K).toBe(9);
		// Asking again after taking it off fails: what is known here says it all the same.
		expect(await toggleSave('B0LATER00K')).toBe(false);

		expect(fetchMock).toHaveBeenNthCalledWith(
			2,
			'/api/v1/watchlist',
			expect.objectContaining({
				method: 'POST',
				body: '{"edition_asin":"B0LATER001","request_on_release":false}'
			})
		);
		expect(fetchMock).toHaveBeenNthCalledWith(
			4,
			'/api/v1/watchlist/9',
			expect.objectContaining({ method: 'DELETE' })
		);
		expect(watching.items).toEqual({});
	});
});
