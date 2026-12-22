import { goto } from '$app/navigation';
import { page } from '$app/state';
import { SEARCH_MIN, searchStep } from './search.ts';

/*
 * The address follows what is typed on Entdecken (`searchStep`, docs/entdecken.md): one entry
 * in the history when the search starts (`page.state.search`), replaced while typing on, gone
 * again under two characters. The steps run one after another, the newest text last, so that
 * a keystroke never builds on an address that a Back is still taking away.
 */

/** How long a Back may take before what waits for it goes on anyway. */
const BACK_MS = 1000;

let wanted: string | null = null;
let running: Promise<void> | null = null;
/** The search is closing (the tab, "Zurück zu „Entdecken“"): a late keystroke does not reopen it. */
let closing = false;
let backed: (() => void) | null = null;

/** The router finished a navigation (`afterNavigate` of the app frame). */
export function navigated(): void {
	backed?.();
}

function back(): Promise<void> {
	return new Promise((done) => {
		const finish = (): void => {
			clearTimeout(timer);
			if (backed === finish) backed = null;
			done();
		};
		const timer = setTimeout(finish, BACK_MS);
		backed = finish;
		history.back();
	});
}

async function follow(typed: string): Promise<void> {
	// A book or the story "Seit deinem letzten Besuch" lies over the view: its entry stays on
	// top. The page writes again once it closed. On another page the search is gone already.
	if (page.state.book || page.state.story !== undefined || page.route.id !== '/app') return;
	const step = searchStep(page.url, typed, page.state.search === true);
	if (step.kind === 'push') {
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved where it is built
		await goto(step.href, { reset: false, state: { search: true } });
	} else if (step.kind === 'replace') {
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved where it is built
		await goto(step.href, {
			replace: true,
			reset: false,
			state: page.state.search ? { search: true } : {}
		});
	} else if (step.kind === 'back') {
		await back();
	}
}

async function drain(): Promise<void> {
	try {
		while (wanted !== null) {
			const typed = wanted;
			wanted = null;
			// A newer navigation took over (a tap on a cover, the tab): the next text goes on.
			await follow(typed).catch(() => undefined);
		}
	} finally {
		running = null;
		closing = false;
	}
}

/** The address takes what was typed; settles once it holds it. */
export function followTyping(typed: string): Promise<void> {
	if (closing && typed.trim().length >= SEARCH_MIN) return running ?? Promise.resolve();
	wanted = typed;
	running ??= drain();
	return running;
}

/** The search closes as Back would close it: the address loses the query. */
export function closeSearch(): Promise<void> {
	const done = followTyping('');
	closing = running !== null;
	return done;
}

/**
 * Settles once the steps on their way are done: an address seen meanwhile may be one on the way
 * to what was typed, not what the person went to.
 */
export function followed(): Promise<void> {
	return running ?? Promise.resolve();
}
