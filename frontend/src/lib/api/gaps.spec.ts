import { afterEach, describe, expect, it, vi } from 'vitest';
import { requestMissing } from './gaps';

function stubFetch(): ReturnType<typeof vi.fn> {
	const fetchMock = vi.fn(
		async () =>
			new Response(JSON.stringify({ id: 9 }), {
				status: 201,
				headers: { 'Content-Type': 'application/json' }
			})
	);
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

afterEach(() => {
	vi.unstubAllGlobals();
});

describe('requestMissing', () => {
	it('wishes the series as before for the admin area', async () => {
		const fetchMock = stubFetch();
		await requestMissing(4, ['B0INTHEBOX']);
		const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
		expect(url).toBe('/api/v1/wishes');
		expect(init.method).toBe('POST');
		expect(JSON.parse(String(init.body))).toEqual({ series_id: 4, skip_asins: ['B0INTHEBOX'] });
	});

	it('asks undoably for the request app', async () => {
		const fetchMock = stubFetch();
		await requestMissing(4, [], true);
		const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
		expect(JSON.parse(String(init.body))).toEqual({ series_id: 4, skip_asins: [], undoable: true });
	});
});
