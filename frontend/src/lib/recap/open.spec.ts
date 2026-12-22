import { beforeEach, describe, expect, it, vi } from 'vitest';

const router = vi.hoisted(() => ({
	page: { url: new URL('http://localhost/app'), state: {} as Record<string, unknown> },
	goto: vi.fn(() => Promise.resolve())
}));

vi.mock('$app/state', () => ({ page: router.page }));
vi.mock('$app/navigation', () => ({ goto: router.goto }));

const { mineAfterStory, openStory, storyKeyOf, storyToMine, takeMineFocus, takeStoryOpener } =
	await import('./open.svelte.ts');

const back = vi.fn();
vi.stubGlobal('history', { back });

beforeEach(() => {
	router.goto.mockClear();
	back.mockClear();
	router.page.url = new URL('http://localhost/app');
	router.page.state = {};
	void mineAfterStory();
	takeMineFocus();
	takeStoryOpener();
	router.goto.mockClear();
});

describe('the story in the history', () => {
	it('is open at the key of the circle tapped', () => {
		expect(storyKeyOf({ story: 'question:12' })).toBe('question:12');
	});

	it('is closed without a key', () => {
		expect(storyKeyOf({})).toBeNull();
		expect(storyKeyOf({ book: 'B0DE000001' })).toBeNull();
		expect(storyKeyOf({ story: '' })).toBeNull();
	});

	it('knows no opener before a circle opened it', () => {
		expect(takeStoryOpener()).toBeNull();
	});

	it('opens with an entry of its own over Entdecken, without the search, in the same language', async () => {
		router.page.url = new URL('http://localhost/app?q=Rad&language=en');

		await openStory('ready:4', null);

		expect(router.goto).toHaveBeenCalledExactlyOnceWith('/app?language=en', {
			shallow: true,
			state: { story: 'ready:4' }
		});
	});

	it('opens once: a tap while it is open does nothing', async () => {
		router.page.state = { story: 'ready:4' };
		const circle = {} as HTMLElement;

		await openStory('question:3', circle);

		expect(router.goto).not.toHaveBeenCalled();
		expect(takeStoryOpener()).toBeNull();
	});

	it('gives the circle that opened it back once', async () => {
		const circle = {} as HTMLElement;

		await openStory('ready:4', circle);

		expect(takeStoryOpener()).toBe(circle);
		expect(takeStoryOpener()).toBeNull();
	});
});

describe('“Zu meinen Hörbüchern”', () => {
	it('takes the story’s entry away first, then "Meine Hörbücher" gets one of its own', async () => {
		storyToMine(true);
		expect(back).toHaveBeenCalledOnce();
		expect(router.goto).not.toHaveBeenCalled();
		await mineAfterStory();
		expect(router.goto).toHaveBeenCalledExactlyOnceWith('/app/mine');
		expect(mineAfterStory()).toBeNull();
	});

	it('gives no focus back to the circle, and the heading gets it once', async () => {
		await openStory('ready:1', null);
		storyToMine(true);
		expect(takeStoryOpener()).toBeNull();
		await mineAfterStory();
		expect(takeMineFocus()).toBe(true);
		expect(takeMineFocus()).toBe(false);
	});

	it('leaves the focus where it is when it was not in the story', async () => {
		storyToMine(false);
		await mineAfterStory();
		expect(takeMineFocus()).toBe(false);
	});

	it('goes nowhere after any other close', () => {
		expect(mineAfterStory()).toBeNull();
		expect(router.goto).not.toHaveBeenCalled();
	});

	it('is forgotten when the story opens again', async () => {
		storyToMine(true);
		await openStory('ready:1', null);
		expect(mineAfterStory()).toBeNull();
		expect(takeMineFocus()).toBe(false);
	});
});
