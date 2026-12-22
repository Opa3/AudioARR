import { describe, expect, it } from 'vitest';
import type { AdaptationLinks } from '#lib/api/adaptations.ts';
import { adaptationActions, adaptationName } from './adaptations.ts';

describe('adaptationName', () => {
	it('takes the language of the page, else English, else German', () => {
		const names = { de: 'Dune: Teil Zwei', en: 'Dune: Part Two' };
		expect(adaptationName({ names }, 'de')).toBe('Dune: Teil Zwei');
		expect(adaptationName({ names }, 'en')).toBe('Dune: Part Two');
		expect(adaptationName({ names: { en: 'Dune' } }, 'de')).toBe('Dune');
		expect(adaptationName({ names: { de: 'Dune' } }, 'en')).toBe('Dune');
		expect(adaptationName({ names: {} }, 'de')).toBe('');
	});
});

describe('adaptationActions', () => {
	const links = (changes: Partial<AdaptationLinks>): AdaptationLinks => ({
		known: false,
		available: false,
		watch_url: null,
		request_url: null,
		filmarr_url: null,
		...changes
	});

	it('offers nothing without Filmarr', () => {
		expect(adaptationActions(null)).toEqual({
			watch: null,
			waiting: false,
			request: null,
			filmarr: null
		});
	});

	it('offers to watch what Jellyfin has, and not to ask for it', () => {
		const found = adaptationActions(
			links({
				known: true,
				available: true,
				watch_url: 'https://jf.test/x',
				request_url: 'https://seerr.test/movie/1',
				filmarr_url: 'https://f.test/titles/1'
			})
		);
		expect(found).toEqual({
			watch: 'https://jf.test/x',
			waiting: false,
			request: null,
			filmarr: 'https://f.test/titles/1'
		});
	});

	it('says so when the files are there but Jellyfin has not told where', () => {
		const found = adaptationActions(
			links({ known: true, available: true, request_url: 'https://seerr.test/movie/1' })
		);
		expect(found.waiting).toBe(true);
		expect(found.request).toBeNull();
	});

	it('offers to ask for what there is nothing to watch of', () => {
		const found = adaptationActions(links({ request_url: 'https://seerr.test/movie/1' }));
		expect(found).toEqual({
			watch: null,
			waiting: false,
			request: 'https://seerr.test/movie/1',
			filmarr: null
		});
	});
});
