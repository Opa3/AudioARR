import { describe, expect, it } from 'vitest';
import { tabOf } from './tabs.ts';

describe('the tab of a page', () => {
	it('is Entdecken for the start and what it leads to', () => {
		for (const path of [
			'/app',
			'/app/',
			'/app/search',
			'/app/series/B0SERIES01',
			'/app/authors/Kling',
			'/app/narrators/Kling'
		]) {
			expect(tabOf(path), path).toBe('discover');
		}
	});

	it('is "Meine Hörbücher" for it and for the page of one request', () => {
		expect(tabOf('/app/mine')).toBe('mine');
		expect(tabOf('/app/requests')).toBe('mine');
		expect(tabOf('/app/requests/12')).toBe('mine');
	});

	it('is the profile for the profile and what its "Mehr" opens', () => {
		for (const path of [
			'/app/profile',
			'/app/profile/lists/3',
			'/app/profile/notifications',
			'/app/watchlist',
			'/app/calendar',
			'/app/gaps',
			'/app/reports/4'
		]) {
			expect(tabOf(path), path).toBe('profile');
		}
	});

	it('is none for the page of a book and outside the app', () => {
		expect(tabOf('/app/books/B0BOOK0001')).toBeNull();
		expect(tabOf('/apple')).toBeNull();
		expect(tabOf('/wishes')).toBeNull();
		expect(tabOf('/app/mineral')).toBeNull();
	});
});
