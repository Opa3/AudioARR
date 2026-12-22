import { describe, expect, it } from 'vitest';
import { appThemes, areaOf, themeFor, themes } from './theme.svelte.ts';

describe('areaOf', () => {
	it('knows the request app by its path', () => {
		expect(areaOf('/app')).toBe('app');
		expect(areaOf('/app/requests/3')).toBe('app');
		expect(areaOf('/app/login')).toBe('app');
	});

	it('takes everything else for the admin area', () => {
		expect(areaOf('/')).toBe('admin');
		expect(areaOf('/wishes')).toBe('admin');
		expect(areaOf('/login')).toBe('admin');
		expect(areaOf('/application')).toBe('admin');
	});
});

describe('themeFor', () => {
	it('is dark in the request app for someone who never chose', () => {
		expect(themeFor(null, 'app')).toBe('dark');
	});

	it('follows the device in the admin area for someone who never chose', () => {
		expect(themeFor(null, 'admin')).toBe('system');
	});

	it('keeps a choice in both areas, the device included', () => {
		for (const choice of themes) {
			expect(themeFor(choice, 'app')).toBe(choice);
			expect(themeFor(choice, 'admin')).toBe(choice);
		}
	});

	it('ignores what it does not know', () => {
		expect(themeFor('sepia', 'app')).toBe('dark');
		expect(themeFor('', 'admin')).toBe('system');
	});
});

describe('appThemes', () => {
	it('lists dark first and holds every theme once', () => {
		expect(appThemes[0]).toBe('dark');
		expect([...appThemes].sort()).toEqual([...themes].sort());
	});
});
