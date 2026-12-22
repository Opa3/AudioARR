import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiRequest, readCookie, setUnauthorizedHandler } from './client';

function respond(status: number, body?: unknown): typeof fetch {
	return vi.fn(async () =>
		body === undefined
			? new Response(null, { status })
			: new Response(JSON.stringify(body), {
					status,
					headers: { 'Content-Type': 'application/json' }
				})
	) as unknown as typeof fetch;
}

describe('apiRequest', () => {
	it('requests below /api/v1 and returns the parsed body', async () => {
		const fetchMock = respond(200, { version: '1.0.0' });

		const result = await apiRequest<{ version: string }>('/system/status', { fetch: fetchMock });

		expect(result).toEqual({ version: '1.0.0' });
		expect(fetchMock).toHaveBeenCalledWith('/api/v1/system/status', expect.anything());
	});

	it('throws an ApiError with status and detail on HTTP errors', async () => {
		const error = await apiRequest('/x', { fetch: respond(404, { detail: 'Not Found' }) }).catch(
			(e: unknown) => e
		);

		expect(error).toBeInstanceOf(ApiError);
		expect((error as ApiError).status).toBe(404);
		expect((error as ApiError).detail).toEqual({ detail: 'Not Found' });
	});

	it('reports an unreachable server as ApiError without status', async () => {
		const failing = vi.fn(async () => {
			throw new TypeError('fetch failed');
		}) as unknown as typeof fetch;

		const error = await apiRequest('/x', { fetch: failing }).catch((e: unknown) => e);

		expect(error).toBeInstanceOf(ApiError);
		expect((error as ApiError).status).toBeNull();
	});

	it('returns undefined for 204 No Content', async () => {
		await expect(apiRequest('/x', { fetch: respond(204) })).resolves.toBeUndefined();
	});
});

describe('session handling', () => {
	afterEach(() => setUnauthorizedHandler(null));

	it('sends a JSON body with the content type', async () => {
		const fetchMock = respond(200, {});

		await apiRequest('/x', { method: 'POST', json: { a: 1 }, fetch: fetchMock });

		const init = vi.mocked(fetchMock).mock.calls[0][1] as RequestInit;
		expect(init.body).toBe('{"a":1}');
		expect(init.headers).toMatchObject({ 'Content-Type': 'application/json' });
	});

	it('calls the unauthorized handler on 401', async () => {
		const handler = vi.fn();
		setUnauthorizedHandler(handler);

		await apiRequest('/x', { fetch: respond(401, { detail: 'not logged in' }) }).catch(() => {});

		expect(handler).toHaveBeenCalledOnce();
	});

	it('leaves 401 alone where it means a wrong password', async () => {
		const handler = vi.fn();
		setUnauthorizedHandler(handler);

		const error = await apiRequest('/auth/login', {
			method: 'POST',
			handleUnauthorized: false,
			fetch: respond(401, { detail: { code: 'invalid_credentials', message: '...' } })
		}).catch((e: unknown) => e);

		expect(handler).not.toHaveBeenCalled();
		expect((error as ApiError).code).toBe('invalid_credentials');
	});

	it('reads cookies by name', () => {
		expect(readCookie('audioarr_csrf', 'theme=dark; audioarr_csrf=abc%3D%3D; x=1')).toBe('abc==');
		expect(readCookie('missing', 'theme=dark')).toBeNull();
	});
});
