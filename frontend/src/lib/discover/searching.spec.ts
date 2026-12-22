import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/*
 * The history steps of the search on Entdecken (`searching.ts`), against a router and a history
 * played here: `goto` pushes or replaces an entry, `history.back()` steps back and the frame's
 * `afterNavigate` calls `navigated()` once the router got there.
 */

interface Entry {
	url: string;
	state: Record<string, unknown>;
}

const router = vi.hoisted(() => ({
	page: {
		url: new URL('http://localhost/app'),
		state: {} as Record<string, unknown>,
		route: { id: '/app' as string | null }
	},
	entries: [] as { url: string; state: Record<string, unknown> }[],
	index: 0,
	goto: vi.fn()
}));

vi.mock('$app/state', () => ({ page: router.page }));
vi.mock('$app/navigation', () => ({ goto: router.goto }));

const { closeSearch, followTyping, followed, navigated } = await import('./searching.ts');

function show(entry: Entry): void {
	router.page.url = new URL(entry.url, 'http://localhost');
	router.page.state = entry.state;
}

/** Start on `url`, as after loading it (no entry of the search). */
function at(url: string, state: Record<string, unknown> = {}): void {
	router.entries = [{ url, state }];
	router.index = 0;
	show(router.entries[0]);
}

const here = () => router.entries[router.index];
const steps = () =>
	router.goto.mock.calls.map(([href, options]) => ({
		href,
		replace: options?.replace === true,
		state: options?.state
	}));

/** `history.back()`: the router gets there in a moment and says so, unless `silent`. */
function playBack({ silent = false } = {}) {
	const back = vi.fn(() => {
		router.index = Math.max(0, router.index - 1);
		show(here());
		if (!silent) queueMicrotask(navigated);
	});
	vi.stubGlobal('history', { back });
	return back;
}

beforeEach(() => {
	router.goto.mockReset();
	router.goto.mockImplementation(
		async (href: string, options: { replace?: boolean; state?: Record<string, unknown> } = {}) => {
			const entry = { url: href, state: options.state ?? {} };
			if (options.replace) router.entries[router.index] = entry;
			else {
				router.entries = [...router.entries.slice(0, router.index + 1), entry];
				router.index++;
			}
			show(entry);
		}
	);
	router.page.route.id = '/app';
	at('/app');
	playBack();
});

afterEach(async () => {
	await followed();
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('the address follows what is typed', () => {
	it('pushes one entry when the search starts, and replaces it while typing on', async () => {
		await followTyping('Ra');
		await followTyping('Rad');
		// The same query with a space at the end: nothing to write.
		await followTyping('Rad ');

		expect(steps()).toEqual([
			{ href: '/app?q=Ra', replace: false, state: { search: true } },
			{ href: '/app?q=Rad', replace: true, state: { search: true } }
		]);
		expect(router.entries.map((entry) => entry.url)).toEqual(['/app', '/app?q=Rad']);
	});

	it('writes the newest text last and skips what was typed meanwhile', async () => {
		void followTyping('Ra');
		void followTyping('Rad');
		await followTyping('Rade');

		expect(steps().map((step) => step.href)).toEqual(['/app?q=Ra', '/app?q=Rade']);
		expect(here()).toEqual({ url: '/app?q=Rade', state: { search: true } });
	});

	it('goes back under two characters where the search pushed the entry', async () => {
		vi.useFakeTimers();
		const back = playBack();
		await followTyping('Rad');

		// No timer runs here: the router's "got there" settles it, not the fallback.
		await followTyping('R');

		expect(back).toHaveBeenCalledOnce();
		expect(router.goto).toHaveBeenCalledOnce();
		expect(here()).toEqual({ url: '/app', state: {} });
	});

	it('goes on after a second when the router never says it got there', async () => {
		vi.useFakeTimers();
		playBack({ silent: true });
		await followTyping('Rad');

		let settled = false;
		void followTyping('').then(() => (settled = true));
		await vi.advanceTimersByTimeAsync(999);
		expect(settled).toBe(false);
		await vi.advanceTimersByTimeAsync(1);
		expect(settled).toBe(true);
	});

	it('replaces the entry without the query after a reload, which the search did not push', async () => {
		at('/app?q=Rad&language=en');
		const back = playBack();

		await followTyping('');

		expect(back).not.toHaveBeenCalled();
		expect(steps()).toEqual([{ href: '/app?language=en', replace: true, state: {} }]);
		expect(router.entries).toHaveLength(1);
	});

	it('writes nothing while a book lies over the view, nor on another page', async () => {
		at('/app', { book: 'B0RAD00001' });
		await followTyping('Rad');
		expect(router.goto).not.toHaveBeenCalled();

		// Nor while the story "Seit deinem letzten Besuch" lies over it.
		at('/app', { story: 'ready:4' });
		await followTyping('Rad');
		expect(router.goto).not.toHaveBeenCalled();

		at('/app/mine');
		router.page.route.id = '/app/mine';
		await followTyping('Rad');
		expect(router.goto).not.toHaveBeenCalled();
	});
});

describe('closing the search', () => {
	it('goes back like Back, and a late keystroke does not open it again meanwhile', async () => {
		vi.useFakeTimers();
		playBack({ silent: true });
		await followTyping('Rad');

		const closing = closeSearch();
		// Typed while the search closes (the field still had the focus).
		void followTyping('Rade');
		await vi.advanceTimersByTimeAsync(1000);
		await closing;

		expect(here()).toEqual({ url: '/app', state: {} });
		expect(steps().map((step) => step.href)).toEqual(['/app?q=Rad']);

		// Once it closed, typing starts a search again.
		await followTyping('Rade');
		expect(here()).toEqual({ url: '/app?q=Rade', state: { search: true } });
	});

	it('lets typing under two characters through while it closes', async () => {
		vi.useFakeTimers();
		playBack({ silent: true });
		await followTyping('Rad');

		const closing = closeSearch();
		void followTyping('R');
		await vi.advanceTimersByTimeAsync(1000);
		await closing;

		expect(here()).toEqual({ url: '/app', state: {} });
		expect(router.goto).toHaveBeenCalledOnce();
	});
});
