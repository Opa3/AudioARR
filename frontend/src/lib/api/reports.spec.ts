import { afterEach, describe, expect, it, vi } from 'vitest';
import { createReport, listReports, resolveReport } from './reports';

function stubFetch(): ReturnType<typeof vi.fn> {
	const fetchMock = vi.fn(
		async () => new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } })
	);
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

describe('reports API', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('asks for what the list shows', async () => {
		const fetchMock = stubFetch();
		await listReports({ status: 'open', bookId: 7, mine: true });
		await listReports();

		expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
			'/api/v1/reports?limit=100&status=open&book_id=7&mine=true',
			'/api/v1/reports?limit=100'
		]);
	});

	it('sends a report and a last message', async () => {
		const fetchMock = stubFetch();
		await createReport({ book_id: 3, wish_id: 5, reason: 'chapters', text: 'Kapitel 3 fehlt' });
		await resolveReport(9);

		expect(fetchMock).toHaveBeenNthCalledWith(
			1,
			'/api/v1/reports',
			expect.objectContaining({
				method: 'POST',
				body: '{"book_id":3,"wish_id":5,"reason":"chapters","text":"Kapitel 3 fehlt"}'
			})
		);
		expect(fetchMock).toHaveBeenNthCalledWith(
			2,
			'/api/v1/reports/9/resolve',
			expect.objectContaining({ method: 'POST', body: '{"text":""}' })
		);
	});
});
