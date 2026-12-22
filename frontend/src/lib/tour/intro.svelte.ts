import { goto } from '$app/navigation';
import { page } from '$app/state';
import type { UserInfo } from '#lib/api/auth.ts';
import { hasSeen, markSeen, whenSettled } from '#lib/account/account.svelte.ts';
import { seenKey } from './steps.ts';

/*
 * The introduction of the request app (prototype-spec §11, docs/einfuehrung.md): two cards on
 * the first visit, the second one alone as help ("So funktioniert AudioARR" in the profile and at
 * the foot of the side bar). It lives in the history without a page of its own
 * (`page.state.intro`), so that Back closes it, as the book's sheet and the story; the app frame
 * hosts it from there (`Intro.svelte`).
 *
 * "Seen" is kept at the account (`lib/account`), so that the cards come once per person and not
 * once per browser; the browser keeps a copy, under the key of the tour the cards took the place
 * of: who saw that tour does not get the introduction by itself.
 */

type Who = UserInfo | null | undefined;

/** `first`: both cards, on the first visit. `help`: the four steps alone, with an X. */
export type IntroMode = 'first' | 'help';

/**
 * How long the first visit waits at most for the page behind: its fonts, so that the headings do
 * not jump, and the covers of Entdecken's rows, which the first card fans out (`PAGE_COVERS`).
 */
export const PAGE_WAIT_MS = 2500;
/** How often it looks whether the covers are there meanwhile. */
const LOOK_MS = 100;

/** The covers of the page behind that the first card shows: the first ones of Entdecken's rows. */
export const PAGE_COVERS = 'main [data-tour~="tile"] img';
/** How many covers the first card fans out. */
export const FAN = 3;

/** The button that opened the help: the focus goes back to it when the help closes. */
let opener: HTMLElement | null = null;

/** Offered since the page was loaded: where nothing can remember (private mode, no account). */
const offered: Record<string, true> = {};

/** The first visit's introduction showed since the page was loaded: no tip comes over it. */
let shownFirst = false;

/** The introduction open in a page state, or null. */
export function introOf(state: App.PageState): IntroMode | null {
	return state.intro === 'first' || state.intro === 'help' ? state.intro : null;
}

/**
 * Open the introduction over the page it is on (the address stays). Nothing while it, a book or
 * the story is open: there is one layer at a time.
 */
export function openIntro(mode: IntroMode, from: HTMLElement | null = null): Promise<void> {
	const state = page.state;
	if (introOf(state) !== null || state.book || state.story) return Promise.resolve();
	opener = from;
	if (mode === 'first') shownFirst = true;
	// eslint-disable-next-line svelte/no-navigation-without-resolve -- the address it is on
	return goto(page.url.href, { shallow: true, state: { intro: mode } });
}

/** X, "Fertig", "Los geht’s", Esc, the backdrop: the same as Back. */
export function closeIntro(): void {
	history.back();
}

/** The button that opened the help, once. */
export function takeIntroOpener(): HTMLElement | null {
	const element = opener;
	opener = null;
	return element;
}

/** Whether the first visit's introduction showed since the page was loaded. */
export function introShownFirst(): boolean {
	return shownFirst;
}

/** Done once the fonts and the covers of the fan are there, or after `PAGE_WAIT_MS` at the latest. */
function pageSettled(): Promise<void> {
	if (typeof document === 'undefined') return Promise.resolve();
	let fonts = false;
	document.fonts.ready.then(
		() => (fonts = true),
		() => (fonts = true)
	);
	return new Promise((done) => {
		let waited = 0;
		const look = () => {
			if (
				(fonts && document.querySelectorAll(PAGE_COVERS).length >= FAN) ||
				waited >= PAGE_WAIT_MS
			) {
				done();
				return;
			}
			waited += LOOK_MS;
			setTimeout(look, LOOK_MS);
		};
		look();
	});
}

/**
 * New here: the introduction offers itself once, when the page behind settled (`pageSettled`) and
 * the account said whether the person saw it, if `still()` says the page still wants it
 * (Entdecken, nothing open). Shown, it counts as seen, however it closes; not shown, the next
 * visit to Entdecken offers it again.
 */
export function offerIntro(user: Who, still: () => boolean): void {
	const key = seenKey('app', user);
	if (!user || offered[key] || hasSeen('intro', user)) return;
	offered[key] = true;
	void Promise.all([pageSettled(), whenSettled(user)]).then(() => {
		if (hasSeen('intro', user)) return;
		if (!still()) {
			delete offered[key];
			return;
		}
		markSeen('intro', user);
		void openIntro('first');
	});
}
