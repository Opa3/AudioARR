import { describe, expect, it, vi } from 'vitest';
import { setAbsLink, updateUser } from './users';

describe('users API', () => {
	it('sends only the changed limits, null falls back to the default', async () => {
		const fetchMock = vi.fn(
			async () =>
				new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })
		);
		vi.stubGlobal('fetch', fetchMock);
		try {
			await updateUser(3, { max_open_wishes: null, skip_approval: true });
		} finally {
			vi.unstubAllGlobals();
		}

		expect(fetchMock).toHaveBeenCalledWith(
			'/api/v1/users/3',
			expect.objectContaining({
				method: 'PATCH',
				body: '{"max_open_wishes":null,"skip_approval":true}'
			})
		);
	});

	it('links an Audiobookshelf account by hand or hands it back to the rules', async () => {
		const fetchMock = vi.fn(
			async () =>
				new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })
		);
		vi.stubGlobal('fetch', fetchMock);
		try {
			await setAbsLink(3, { abs_user_id: 'abs-anna' });
			await setAbsLink(3, { automatic: true });
		} finally {
			vi.unstubAllGlobals();
		}

		expect(fetchMock).toHaveBeenNthCalledWith(
			1,
			'/api/v1/users/3/abs-link',
			expect.objectContaining({ method: 'PUT', body: '{"abs_user_id":"abs-anna"}' })
		);
		expect(fetchMock).toHaveBeenNthCalledWith(
			2,
			'/api/v1/users/3/abs-link',
			expect.objectContaining({ method: 'PUT', body: '{"automatic":true}' })
		);
	});
});
