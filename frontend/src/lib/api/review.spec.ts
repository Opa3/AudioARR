import { afterEach, describe, expect, it, vi } from 'vitest';
import { changedParts, listReview, reviewParams, setIgnored } from './review';

function stubFetch(body: unknown = {}): ReturnType<typeof vi.fn> {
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

describe('review filter', () => {
	it('leaves out what is not set', () => {
		expect(reviewParams({}).toString()).toBe('');
		expect(reviewParams({ q: '  ', offset: 0 }).toString()).toBe('');
	});

	it('names every set filter', () => {
		const params = reviewParams({
			status: 'misplaced',
			code: 'language_suffix',
			newOnly: true,
			sure: true,
			q: ' Rad ',
			limit: 100,
			offset: 200
		});
		expect(Object.fromEntries(params)).toEqual({
			status: 'misplaced',
			code: 'language_suffix',
			new: 'true',
			sure: 'true',
			q: 'Rad',
			limit: '100',
			offset: '200'
		});
	});

	it('asks the review endpoint', async () => {
		const fetchMock = stubFetch({ summary: {}, items: [], total: 0 });
		await listReview({ status: 'ok' });
		expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/library/review?status=ok');
	});

	it('sends whether a book is left as it is', async () => {
		const fetchMock = stubFetch();
		await setIgnored(7, true);
		const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
		expect(url).toBe('/api/v1/library/review/7/ignore');
		expect(init.method).toBe('POST');
		expect(JSON.parse(String(init.body))).toEqual({ ignored: true });
	});
});

describe('changed parts', () => {
	it('marks only the folders that change', () => {
		expect(
			changedParts(
				'Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten',
				'Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten'
			).map((piece) => piece.changed)
		).toEqual([false, true, false]);
	});

	it('compares the book folder with the book folder', () => {
		expect(
			changedParts('Ein Einzelband', 'Anna Autorin/Ein Einzelband').map((piece) => piece.changed)
		).toEqual([true, false]);
	});
});
