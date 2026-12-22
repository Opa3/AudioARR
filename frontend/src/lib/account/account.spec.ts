import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserInfo } from '#lib/api/auth.ts';

const api = vi.hoisted(() => ({
	getMe: vi.fn(),
	updateMe: vi.fn(() => Promise.resolve({}))
}));

vi.mock('#lib/api/users.ts', () => ({ getMe: api.getMe, updateMe: api.updateMe }));

const { accountSettled, hasSeen, loadAccount, markSeen, whenSettled } =
	await import('./account.svelte.ts');
const { theme } = await import('#lib/theme.svelte.ts');
const { i18n } = await import('#lib/i18n/index.svelte.ts');
const { hintKey } = await import('./hints.ts');

function person(name: string): UserInfo {
	return { name, method: 'oidc', role: 'user', area: 'app', permissions: ['request'] };
}

const mia = person('mia');

let stored: Map<string, string>;

function account(me: Partial<{ theme: string; locale: string; seen: string[] }> = {}) {
	api.getMe.mockResolvedValue({ theme: null, locale: null, seen: [], ...me });
}

beforeEach(async () => {
	api.getMe.mockReset();
	api.updateMe.mockClear();
	await loadAccount(null);
	stored = new Map();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => void stored.set(key, value),
		removeItem: (key: string) => void stored.delete(key)
	});
	account();
});

describe('hintKey', () => {
	it('keeps the keys of before the account kept them, per login', () => {
		expect(hintKey('intro', 'mia')).toBe('audioarr.tour.app.mia');
		expect(hintKey('tour_admin', 'mia')).toBe('audioarr.tour.admin.mia');
		expect(hintKey('tip_news', 'mia')).toBe('audioarr.tip.news.mia');
		expect(hintKey('tip_ask', 'mia')).toBe('audioarr.tip.ask.mia');
		expect(hintKey('tip_mine', 'mia')).toBe('audioarr.tip.mine.mia');
		expect(hintKey('intro', 'tom')).not.toBe(hintKey('intro', 'mia'));
	});
});

describe('what was seen', () => {
	it('is known once the account answered, in any browser', async () => {
		account({ seen: ['intro', 'tip_ask'] });
		expect(accountSettled(mia)).toBe(false);
		await loadAccount(mia);
		expect(accountSettled(mia)).toBe(true);
		expect(hasSeen('intro', mia)).toBe(true);
		expect(hasSeen('tip_ask', mia)).toBe(true);
		expect(hasSeen('tip_news', mia)).toBe(false);
		// This browser keeps a copy, for where the account cannot be reached.
		expect(stored.get('audioarr.tour.app.mia')).toBe('seen');
		expect(stored.get('audioarr.tip.ask.mia')).toBe('seen');
		expect(stored.has('audioarr.tip.news.mia')).toBe(false);
	});

	it('hands on what only this browser knows, once', async () => {
		stored.set('audioarr.tour.app.mia', 'seen');
		stored.set('audioarr.tip.mine.mia', 'seen');
		account({ seen: ['tip_mine'] });
		await loadAccount(mia);
		expect(api.updateMe).toHaveBeenCalledOnce();
		expect(api.updateMe).toHaveBeenCalledWith({ seen: ['intro'] });
		expect(hasSeen('intro', mia)).toBe(true);
	});

	it('asks the account once per login, and again for another login', async () => {
		await Promise.all([loadAccount(mia), loadAccount(mia)]);
		await loadAccount(mia);
		expect(api.getMe).toHaveBeenCalledTimes(1);

		await loadAccount(person('tom'));
		expect(api.getMe).toHaveBeenCalledTimes(2);
		expect(accountSettled(mia)).toBe(false);
	});

	it('goes with the login: nothing is known to nobody', async () => {
		account({ seen: ['intro'] });
		await loadAccount(mia);
		await loadAccount(null);
		expect(accountSettled(mia)).toBe(false);
		expect(hasSeen('intro', null)).toBe(false);
	});

	it('goes to the account when marked, and is seen from then on', async () => {
		await loadAccount(mia);
		markSeen('tip_news', mia);
		expect(api.updateMe).toHaveBeenCalledWith({ seen: ['tip_news'] });
		expect(hasSeen('tip_news', mia)).toBe(true);
		expect(stored.get('audioarr.tip.news.mia')).toBe('seen');
	});

	it('falls back on this browser when the account cannot be reached', async () => {
		api.getMe.mockRejectedValue(new Error('offline'));
		stored.set('audioarr.tour.app.mia', 'seen');
		await loadAccount(mia);
		expect(accountSettled(mia)).toBe(true);
		expect(hasSeen('intro', mia)).toBe(true);
		expect(hasSeen('tip_ask', mia)).toBe(false);
	});

	it('waits for the answer', async () => {
		let answer: (me: unknown) => void = () => {};
		api.getMe.mockReturnValue(new Promise((resolve) => (answer = resolve)));
		const loading = loadAccount(mia);
		let settled = false;
		void whenSettled(mia).then(() => (settled = true));
		await Promise.resolve();
		expect(settled).toBe(false);
		answer({ theme: null, locale: null, seen: [] });
		await loading;
		expect(settled).toBe(true);
	});

	it('does not break when the account has no row to keep it in', async () => {
		api.updateMe.mockRejectedValueOnce(new Error('404'));
		await loadAccount(mia);
		markSeen('intro', mia);
		await Promise.resolve();
		expect(hasSeen('intro', mia)).toBe(true);
	});
});

describe('the look and the language of the app', () => {
	beforeEach(() => {
		theme.adopt('dark');
		i18n.adopt('de');
		stored.clear();
		api.updateMe.mockClear();
	});

	it('are shown as the account has them, and kept here', async () => {
		account({ theme: 'light', locale: 'en' });
		await loadAccount(mia);
		expect(theme.current).toBe('light');
		expect(i18n.locale).toBe('en');
		expect(stored.get('audioarr.theme')).toBe('light');
		expect(stored.get('audioarr.locale')).toBe('en');
		// Adopted, not chosen: nothing goes back.
		expect(api.updateMe).not.toHaveBeenCalled();
	});

	it('go to the account when it has none and this browser has a choice', async () => {
		theme.adopt('system');
		i18n.adopt('en');
		account();
		await loadAccount(mia);
		expect(api.updateMe).toHaveBeenCalledWith({ theme: 'system', locale: 'en' });
	});

	it('go to the account when chosen', async () => {
		await loadAccount(mia);
		theme.current = 'light';
		i18n.locale = 'en';
		expect(api.updateMe).toHaveBeenCalledWith({ theme: 'light' });
		expect(api.updateMe).toHaveBeenCalledWith({ locale: 'en' });
	});

	it('are not overwritten by an answer that comes after the person chose', async () => {
		let answer: (me: unknown) => void = () => {};
		api.getMe.mockReturnValue(new Promise((resolve) => (answer = resolve)));
		const loading = loadAccount(mia);
		theme.current = 'light';
		answer({ theme: 'dark', locale: null, seen: [] });
		await loading;
		expect(theme.current).toBe('light');
		expect(api.updateMe).toHaveBeenLastCalledWith({ theme: 'light' });
	});

	it('count when chosen before logging in (on the login page)', async () => {
		await loadAccount(null);
		i18n.locale = 'en';
		account({ locale: 'de' });
		await loadAccount(mia);
		expect(i18n.locale).toBe('en');
		// Nothing chosen for the look: the browser's (still the same) goes along.
		expect(api.updateMe).toHaveBeenCalledWith({ theme: 'dark', locale: 'en' });
	});
});
