import { describe, expect, it } from 'vitest';
import type { UserInfo } from '#lib/api/auth.ts';
import { dictionaries } from '#lib/i18n/translate.ts';
import { samePage, seenKey, startPage, stepsFor } from './steps';

const admin: UserInfo = { name: 'alex', method: 'local', role: 'admin', area: 'admin' };

function user(permissions: UserInfo['permissions'], area: UserInfo['area'] = 'app'): UserInfo {
	return { name: 'mia', method: 'oidc', role: 'user', area, permissions };
}

const ids = (steps: { id: string }[]): string[] => steps.map((step) => step.id);

describe('the tour through the admin area', () => {
	it('walks an admin through every part', () => {
		expect(ids(stepsFor('admin', admin))).toEqual([
			'welcome',
			'overview',
			'settings',
			'library',
			'review',
			'wishes',
			'activity',
			'users',
			'system',
			'more',
			'request-app',
			'done'
		]);
	});

	it('begins with language and look for everyone, and asks nothing else', () => {
		for (const who of [admin, user(['manage_requests'], 'admin')]) {
			const withForm = stepsFor('admin', who).filter((step) => step.form);
			expect(withForm.map((step) => [step.id, step.form])).toEqual([['welcome', 'look']]);
		}
	});

	it('shows someone who approves only the pages they can open', () => {
		const steps = stepsFor('admin', user(['manage_requests'], 'admin'));
		expect(ids(steps)).toEqual(['welcome', 'wishes-approve', 'request-app', 'done']);
		expect(steps.every((step) => step.route === undefined || step.route === '/wishes')).toBe(true);
	});

	it('shows someone who manages users the user list', () => {
		expect(ids(stepsFor('admin', user(['manage_users'], 'admin')))).toEqual([
			'welcome',
			'users',
			'request-app',
			'done'
		]);
	});
});

describe('texts', () => {
	it('has every text of the tour in both languages', () => {
		// Every step, also those a single person never gets together.
		const steps = [
			...stepsFor('admin', admin),
			...stepsFor('admin', user([])),
			...stepsFor('admin', user(['manage_requests'], 'admin'))
		];
		for (const step of steps) {
			for (const locale of ['de', 'en'] as const) {
				expect(dictionaries[locale][step.title], `${locale} ${step.title}`).toBeTruthy();
				expect(dictionaries[locale][step.text], `${locale} ${step.text}`).toBeTruthy();
			}
		}
	});
});

describe('startPage', () => {
	it('is where the login leads to', () => {
		expect(startPage(admin)).toBe('/');
		expect(startPage(user(['manage_requests'], 'admin'))).toBe('/wishes');
		expect(startPage(user(['manage_users'], 'admin'))).toBe('/users');
	});
});

describe('samePage', () => {
	it('ignores a slash at the end', () => {
		expect(samePage('/app/', '/app')).toBe(true);
		expect(samePage('/', '/')).toBe(true);
	});

	it('does not take a page below for the page', () => {
		expect(samePage('/app/search', '/app')).toBe(false);
		expect(samePage('/library/review', '/')).toBe(false);
	});
});

describe('seenKey', () => {
	it('keeps the tour, the introduction of the request app and the logins apart', () => {
		// The introduction keeps the key of the tour it replaced: who saw that tour is not asked again.
		expect(seenKey('app', admin)).toBe('audioarr.tour.app.alex');
		expect(seenKey('admin', admin)).not.toBe(seenKey('app', admin));
		expect(seenKey('app', user([]))).not.toBe(seenKey('app', admin));
	});
});
