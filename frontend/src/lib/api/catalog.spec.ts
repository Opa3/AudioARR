import { afterEach, describe, expect, it, vi } from 'vitest';
import { suggestSearch } from './catalog';

function stubFetch(body: unknown): ReturnType<typeof vi.fn> {
	const fetchMock = vi.fn(
		async () =>
			new Response(JSON.stringify(body), {
				status: 200,
				headers: { 'Content-Type': 'application/json' }
			})
	);
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

afterEach(() => {
	vi.unstubAllGlobals();
});

describe('suggestSearch', () => {
	it('asks the catalog for a name close to the query', async () => {
		const fetchMock = stubFetch({ suggestion: 'Das Rad der Zeit' });
		expect(await suggestSearch('Rad der Zet')).toBe('Das Rad der Zeit');
		const [url] = fetchMock.mock.calls[0] as [string];
		expect(url).toBe('/api/v1/catalog/suggest?q=Rad+der+Zet');
	});

	it('gives null when there is nothing to suggest', async () => {
		stubFetch({ suggestion: null });
		expect(await suggestSearch('xyz')).toBeNull();
	});
});
