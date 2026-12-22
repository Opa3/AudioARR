import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserInfo } from '#lib/api/auth.ts';

const router = vi.hoisted(() => ({
	page: { url: new URL('http://localhost/app?language=en'), state: {} as Record<string, unknown> },
	goto: vi.fn(() => Promise.resolve())
}));

const api = vi.hoisted(() => ({
	getMe: vi.fn(),
	updateMe: vi.fn(() => Promise.resolve({}))
}));

vi.mock('$app/state', () => ({ page: router.page }));
vi.mock('$app/navigation', () => ({ goto: router.goto }));
vi.mock('#lib/api/users.ts', () => ({ getMe: api.getMe, updateMe: api.updateMe }));

const { loadAccount } = await import('#lib/account/account.svelte.ts');

const {
	PAGE_COVERS,
	PAGE_WAIT_MS,
	closeIntro,
	introOf,
	introShownFirst,
	offerIntro,
	openIntro,
	takeIntroOpener
} = await import('./intro.svelte.ts');

const back = vi.fn();

let stored: Map<string, string>;

function person(name: string): UserInfo {
	return { name, method: 'oidc', role: 'user', area: 'app', permissions: ['request'] };
}

beforeEach(() => {
	api.getMe.mockReset();
	api.getMe.mockResolvedValue({ seen: [], theme: null, locale: null });
	api.updateMe.mockClear();
	vi.stubGlobal('history', { back });
	stored = new Map();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => stored.get(key) ?? null,
		setItem: (key: string, value: string) => void stored.set(key, value),
		removeItem: (key: string) => void stored.delete(key)
	});
	router.goto.mockClear();
	back.mockClear();
	router.page.state = {};
	takeIntroOpener();
});

afterEach(() => vi.useRealTimers());

describe('the introduction in the history', () => {
	it('is open in either mode, else closed', () => {
		expect(introOf({ intro: 'first' })).toBe('first');
		expect(introOf({ intro: 'help' })).toBe('help');
		expect(introOf({})).toBeNull();
		expect(introOf({ story: 'question:1' })).toBeNull();
	});

	it('opens over the page it is on, with an entry of its own', async () => {
		const opener = {} as HTMLElement;
		await openIntro('help', opener);
		expect(router.goto).toHaveBeenCalledWith('http://localhost/app?language=en', {
			shallow: true,
			state: { intro: 'help' }
		});
		expect(takeIntroOpener()).toBe(opener);
		expect(takeIntroOpener()).toBeNull();
	});

	it('opens once, and not over a book or the story', async () => {
		for (const state of [{ intro: 'help' }, { book: 'B0DE000001' }, { story: 'ready:3' }]) {
			router.page.state = state;
			await openIntro('help');
		}
		expect(router.goto).not.toHaveBeenCalled();
	});

	it('closes as Back does', () => {
		closeIntro();
		expect(back).toHaveBeenCalledOnce();
	});
});

describe('offerIntro', () => {
	// The fonts never say they are there and the page shows no covers: the offer waits the longest.
	beforeEach(() => {
		vi.useFakeTimers();
		vi.stubGlobal('document', {
			fonts: { ready: new Promise(() => {}) },
			querySelectorAll: () => []
		});
	});

	afterEach(() => vi.unstubAllGlobals());

	it('shows the first visit’s cards once, and counts them as seen', async () => {
		const mia = person('mia');
		offerIntro(mia, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).toHaveBeenCalledWith(expect.any(String), {
			shallow: true,
			state: { intro: 'first' }
		});
		expect(stored.get('audioarr.tour.app.mia')).toBe('seen');
		expect(introShownFirst()).toBe(true);

		router.goto.mockClear();
		offerIntro(mia, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).not.toHaveBeenCalled();
	});

	it('tells the account that they were seen', async () => {
		const rita = person('rita');
		await loadAccount(rita);
		offerIntro(rita, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(api.updateMe).toHaveBeenCalledWith({ seen: ['intro'] });
	});

	it('leaves out who saw them at the account, whichever browser this is', async () => {
		api.getMe.mockResolvedValue({ seen: ['intro'], theme: null, locale: null });
		const nora = person('nora');
		await loadAccount(nora);
		offerIntro(nora, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).not.toHaveBeenCalled();
		// The browser remembers it too, for where the account cannot be reached.
		expect(stored.get('audioarr.tour.app.nora')).toBe('seen');
	});

	it('waits for the account to say before it decides', async () => {
		let answer: (me: unknown) => void = () => {};
		api.getMe.mockReturnValue(new Promise((resolve) => (answer = resolve)));
		const otto = person('otto');
		void loadAccount(otto);
		offerIntro(otto, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS + 1000);
		expect(router.goto).not.toHaveBeenCalled();

		answer({ seen: ['intro'], theme: null, locale: null });
		await vi.advanceTimersByTimeAsync(100);
		expect(router.goto).not.toHaveBeenCalled();
	});

	it('shows them when the account cannot be reached and this browser has not seen them', async () => {
		api.getMe.mockRejectedValue(new Error('offline'));
		const pia = person('pia');
		await loadAccount(pia);
		offerIntro(pia, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).toHaveBeenCalledOnce();
	});

	it('leaves out who saw the tour it replaced', async () => {
		stored.set('audioarr.tour.app.tom', 'seen');
		offerIntro(person('tom'), () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).not.toHaveBeenCalled();
	});

	it('waits for the next visit when the page no longer wants it', async () => {
		const lea = person('lea');
		offerIntro(lea, () => false);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).not.toHaveBeenCalled();
		expect(stored.has('audioarr.tour.app.lea')).toBe(false);

		offerIntro(lea, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).toHaveBeenCalledOnce();
	});

	it('comes as soon as the fonts and the covers of the page are there', async () => {
		let covers: object[] = [];
		vi.stubGlobal('document', {
			fonts: { ready: Promise.resolve() },
			querySelectorAll: (selector: string) => (selector === PAGE_COVERS ? covers : [])
		});
		offerIntro(person('ida'), () => true);
		await vi.advanceTimersByTimeAsync(200);
		covers = [{}];
		await vi.advanceTimersByTimeAsync(200);
		expect(router.goto).not.toHaveBeenCalled();
		covers = [{}, {}, {}];
		await vi.advanceTimersByTimeAsync(100);
		expect(router.goto).toHaveBeenCalledOnce();
	});

	it('offers nothing to nobody', async () => {
		offerIntro(null, () => true);
		await vi.advanceTimersByTimeAsync(PAGE_WAIT_MS);
		expect(router.goto).not.toHaveBeenCalled();
	});
});
