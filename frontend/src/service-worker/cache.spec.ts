import { describe, expect, it } from 'vitest';
import { overflow, strategy, type Paths } from './cache';

const origin = 'https://audioarr.example.org';
const paths: Paths = {
	base: '',
	assets: new Set(['/_app/immutable/entry/start.js', '/manifest.webmanifest'])
};

function request(url: string, init: { mode?: RequestMode; destination?: string; method?: string }) {
	// `Request` cannot be built with mode "navigate" or a destination; the worker only reads them.
	return {
		url,
		method: init.method ?? 'GET',
		mode: init.mode ?? 'cors',
		destination: init.destination ?? ''
	} as unknown as Request;
}

describe('strategy', () => {
	it('serves the files of this version from the cache', () => {
		expect(strategy(request(`${origin}/_app/immutable/entry/start.js`, {}), origin, paths)).toBe(
			'shell'
		);
	});

	it('loads pages from the network with the shell as fallback', () => {
		expect(strategy(request(`${origin}/app/books/B0X`, { mode: 'navigate' }), origin, paths)).toBe(
			'page'
		);
	});

	it('never touches the API', () => {
		expect(strategy(request(`${origin}/api/v1/discover/rows`, {}), origin, paths)).toBeNull();
		expect(
			strategy(request(`${origin}/api/v1/auth/oidc/callback`, { mode: 'navigate' }), origin, paths)
		).toBeNull();
		expect(
			strategy(
				request(`${origin}/_app/immutable/entry/start.js`, { method: 'POST' }),
				origin,
				paths
			)
		).toBeNull();
	});

	it('caches covers from other hosts, nothing else from there', () => {
		const cover = 'https://m.media-amazon.com/images/I/cover.jpg';
		expect(strategy(request(cover, { destination: 'image' }), origin, paths)).toBe('cover');
		expect(strategy(request('https://cdn.example.org/lib.js', {}), origin, paths)).toBeNull();
	});
});

describe('overflow', () => {
	it('drops the oldest entries beyond the limit', () => {
		expect(overflow(['a', 'b', 'c', 'd'], 2)).toEqual(['a', 'b']);
		expect(overflow(['a'], 2)).toEqual([]);
	});
});
