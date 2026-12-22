import { afterEach, describe, expect, it, vi } from 'vitest';
import { loadMe, me, refreshMe } from './me.svelte.ts';

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

const mara = (remaining: number) => ({
	login: 'mara',
	role: 'user',
	default_language: 'de',
	requires_approval: false,
	limits: { max_open_wishes: null, max_wishes_per_week: 7 },
	usage: { open_wishes: 0, wishes_this_week: 7 - remaining },
	quota: { remaining, limited_by: 'week', next_free_at: null }
});

describe('me', () => {
	afterEach(async () => {
		vi.unstubAllGlobals();
		await loadMe(null);
	});

	it('loads once per login', async () => {
		const fetchMock = vi.fn(async () => json(mara(6)));
		vi.stubGlobal('fetch', fetchMock);

		await Promise.all([loadMe('mara'), loadMe('mara')]);
		await loadMe('mara');

		expect(fetchMock).toHaveBeenCalledTimes(1);
		expect(fetchMock).toHaveBeenCalledWith('/api/v1/users/me', expect.anything());
		expect(me.current?.requires_approval).toBe(false);
		expect(me.current?.quota?.remaining).toBe(6);
	});

	it('forgets the person on logout', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => json(mara(6)))
		);
		await loadMe('mara');

		await loadMe(null);

		expect(me.current).toBeNull();
	});

	it('asks again after a change and keeps what it knew when that fails', async () => {
		const answers = [json(mara(6)), json(mara(5)), json({ detail: 'kaputt' }, 500)];
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => answers.shift() ?? json({}, 500))
		);
		await loadMe('mara');

		await refreshMe();
		expect(me.current?.quota?.remaining).toBe(5);
		await refreshMe();
		expect(me.current?.quota?.remaining).toBe(5);
	});

	it('tries again when the first load failed', async () => {
		const answers = [json({ detail: 'kaputt' }, 500), json(mara(6))];
		const fetchMock = vi.fn(async () => answers.shift() ?? json({}, 500));
		vi.stubGlobal('fetch', fetchMock);

		await loadMe('mara');
		expect(me.current).toBeNull();
		await loadMe('mara');

		expect(fetchMock).toHaveBeenCalledTimes(2);
		expect(me.current?.login).toBe('mara');
	});
});
