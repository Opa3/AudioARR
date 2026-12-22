import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './client';
import { fieldErrors, testConnection, updateSection } from './settings';

describe('settings API', () => {
	it('maps validation errors to field names', () => {
		const error = new ApiError(422, {
			detail: [
				{ type: 'value_error', loc: ['body', 'url'], msg: 'must start with http://' },
				{ type: 'missing', loc: ['body', 'path_mappings', 0, 'remote'], msg: 'Field required' },
				{ type: 'value_error', loc: ['body', 'url'], msg: 'second error for url' }
			]
		});

		expect(fieldErrors(error)).toEqual({
			url: 'must start with http://',
			'path_mappings.0.remote': 'Field required'
		});
	});

	it('finds no field errors in other failures', () => {
		expect(fieldErrors(new ApiError(500, { detail: 'boom' }))).toEqual({});
		expect(fieldErrors(new ApiError(422, { detail: 'not a list' }))).toEqual({});
		expect(fieldErrors(new Error('x'))).toEqual({});
	});

	it('sends changes as JSON', async () => {
		const fetchMock = vi.fn(
			async () =>
				new Response(JSON.stringify({ url: 'http://prowlarr:9696', api_key_set: true }), {
					status: 200,
					headers: { 'Content-Type': 'application/json' }
				})
		);
		vi.stubGlobal('fetch', fetchMock);
		try {
			await updateSection('prowlarr', { api_key: 'key' });
			await testConnection('prowlarr');
		} finally {
			vi.unstubAllGlobals();
		}

		expect(fetchMock).toHaveBeenNthCalledWith(
			1,
			'/api/v1/settings/prowlarr',
			expect.objectContaining({ method: 'PATCH', body: '{"api_key":"key"}' })
		);
		expect(fetchMock).toHaveBeenNthCalledWith(
			2,
			'/api/v1/settings/prowlarr/test',
			expect.objectContaining({ method: 'POST', body: '{}' })
		);
	});
});
