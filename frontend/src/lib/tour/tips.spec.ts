import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserInfo } from '#lib/api/auth.ts';
import { dictionaries } from '#lib/i18n/translate.ts';

const api = vi.hoisted(() => ({ seen: [] as string[], updateMe: vi.fn() }));

vi.mock('#lib/api/users.ts', () => ({
	getMe: () => Promise.resolve({ seen: api.seen, theme: null, locale: null }),
	updateMe: (changes: unknown) => {
		api.updateMe(changes);
		return Promise.resolve({});
	}
}));

const { loadAccount } = await import('#lib/account/account.svelte.ts');
const { claimTip, newsTipText, placeTip, TIP_EDGE, TIP_GAP, tipKey, tips, tipUnseen } =
	await import('./tips.svelte.ts');

const mia: UserInfo = { name: 'mia', method: 'oidc', role: 'user', area: 'app' };
const tom: UserInfo = { name: 'tom', method: 'oidc', role: 'user', area: 'app' };

const phone = { width: 390, height: 844 };
const desktop = { width: 1440, height: 900 };
const tip = { width: 260, height: 120 };

let stored: Map<string, string>;

beforeEach(async () => {
	api.seen = [];
	api.updateMe.mockClear();
	await loadAccount(null);
	stored = new Map();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => void stored.set(key, value),
		removeItem: (key: string) => void stored.delete(key)
	});
});

describe('claimTip', () => {
	it('lets each tip show once per login', async () => {
		await loadAccount(mia);
		expect(claimTip('ask', mia)).toBe(true);
		expect(claimTip('ask', mia)).toBe(false);
		expect(stored.get(tipKey('ask', mia))).toBe('seen');
		expect(tipUnseen('mine', mia)).toBe(true);
		expect(tipUnseen('ask', tom)).toBe(false); // tom's account was not read
		await loadAccount(tom);
		expect(tipUnseen('ask', tom)).toBe(true);
	});

	it('tells the account, which keeps it for every browser', async () => {
		await loadAccount(mia);
		expect(claimTip('news', mia)).toBe(true);
		expect(api.updateMe).toHaveBeenCalledWith({ seen: ['tip_news'] });
	});

	it('does not show what the account says the person saw, in whichever browser', async () => {
		api.seen = ['tip_mine'];
		await loadAccount(mia);
		expect(claimTip('mine', mia)).toBe(false);
		expect(claimTip('news', mia)).toBe(true);
	});

	it('waits for the account before it shows anything', () => {
		expect(tipUnseen('news', mia)).toBe(false);
		expect(claimTip('news', mia)).toBe(false);
		expect(stored.size).toBe(0);
	});

	it('shows nothing to nobody', async () => {
		await loadAccount(null);
		expect(claimTip('news', null)).toBe(false);
	});

	it('keeps the tips and the logins apart', () => {
		expect(tipKey('news', mia)).toBe('audioarr.tip.news.mia');
		expect(tipKey('news', mia)).not.toBe(tipKey('mine', mia));
		expect(tipKey('news', mia)).not.toBe(tipKey('news', tom));
	});
});

describe('newsTipText', () => {
	it('says tap or click and how to go on, as the story takes it', () => {
		expect(newsTipText('touch', false)).toEqual([
			'tip.news.touch',
			'tip.news.runs',
			'tip.news.turnTouch'
		]);
		expect(newsTipText('arrows', false)).toEqual([
			'tip.news.click',
			'tip.news.runs',
			'tip.news.turnArrows'
		]);
		expect(newsTipText('mouse', false).at(-1)).toBe('tip.news.turnMouse');
	});

	it('leaves out that the news run on by themselves under reduced motion', () => {
		expect(newsTipText('touch', true)).toEqual(['tip.news.touch', 'tip.news.turnTouch']);
	});

	it('has every sentence in both languages, as the prototype says it', () => {
		const keys = new Set(
			(['touch', 'mouse', 'arrows'] as const).flatMap((kind) => newsTipText(kind, false))
		);
		for (const key of keys) {
			expect(dictionaries.de[key]).toBeTruthy();
			expect(dictionaries.en[key]).toBeTruthy();
		}
		expect(newsTipText('touch', false).map((key) => dictionaries.de[key])).toEqual([
			'Tippe auf ein Bild.',
			'Die Neuigkeiten laufen dann von selbst weiter.',
			'Rechts tippen: weiter, links tippen: zurück.'
		]);
	});
});

describe('placeTip', () => {
	const away = { inSidebar: false, sidebar: 0 };

	it('goes under a part in the upper half, centred, the arrow at its middle', () => {
		const circle = { top: 120, left: 16, width: 80, height: 100 };
		const placed = placeTip(circle, tip, phone, away);
		expect(placed.side).toBe('below');
		expect(placed.top).toBe(120 + 100 + TIP_GAP);
		// Centred on the circle would leave the screen: it stays 12px from the edge.
		expect(placed.left).toBe(TIP_EDGE);
		expect(placed.left + placed.arrow + 7).toBe(56);
	});

	it('goes over a part in the lower half, such as the tab bar', () => {
		const tab = { top: 780, left: 130, width: 130, height: 64 };
		const placed = placeTip(tab, tip, phone, away);
		expect(placed.side).toBe('above');
		expect(placed.top).toBe(780 - 120 - TIP_GAP);
		expect(placed.left).toBe(130 + 65 - 130);
		expect(placed.left + placed.arrow + 7).toBe(195);
	});

	it('stays on the screen at the right edge', () => {
		const placed = placeTip({ top: 100, left: 360, width: 20, height: 20 }, tip, phone, away);
		expect(placed.left).toBe(phone.width - tip.width - TIP_EDGE);
		expect(placed.arrow).toBeLessThanOrEqual(tip.width - 26);
	});

	it('goes to the right of a part of the side bar, never over it', () => {
		const tab = { top: 120, left: 14, width: 228, height: 44 };
		const placed = placeTip(tab, { width: 280, height: 120 }, desktop, {
			inSidebar: true,
			sidebar: 256
		});
		expect(placed.side).toBe('right');
		expect(placed.left).toBe(14 + 228 + TIP_GAP);
		expect(placed.top).toBe(120 + 22 - 28);
		expect(placed.top + placed.arrow + 7).toBe(142);
	});

	it('never covers the side bar from 900px', () => {
		const circle = { top: 140, left: 290, width: 84, height: 110 };
		const placed = placeTip(circle, { width: 280, height: 120 }, desktop, {
			inSidebar: false,
			sidebar: 256
		});
		expect(placed.left).toBe(256 + TIP_EDGE);
	});
});

describe('tips', () => {
	beforeEach(async () => {
		await loadAccount(mia);
		tips.hide();
		tips.landed = null;
	});

	/** A part on the screen, or (`shows: false`) one that is not. */
	function target(shows = true): HTMLElement {
		return { getClientRects: () => (shows ? [{}] : []) } as unknown as HTMLElement;
	}

	it('shows a tip once, and one at a time', () => {
		const shown = { name: 'news', target: target(), title: 'tip.news.title', text: [] } as const;
		expect(tips.show(shown, mia)).toBe(true);
		expect(tips.show({ ...shown, name: 'mine' }, mia)).toBe(false);
		tips.hide();
		expect(tips.show(shown, mia)).toBe(false);
	});

	it('does not spend a tip on a part that is not on the screen', () => {
		const shown = {
			name: 'mine',
			target: target(false),
			title: 'tip.mine.title',
			text: []
		} as const;
		expect(tips.show(shown, mia)).toBe(false);
		expect(tipUnseen('mine', mia)).toBe(true);
	});

	it('forgets the landing and its tip when the request was undone', () => {
		tips.land('B01');
		tips.dropLanding('B02');
		expect(tips.landed).toBe('B01');
		tips.show({ name: 'mine', target: target(), title: 'tip.mine.title', text: [] }, mia);
		tips.dropLanding('B01');
		expect(tips.landed).toBeNull();
		expect(tips.current).toBeNull();
	});
});
