import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { page } from '$app/state';
import { searchHrefOf } from '#lib/discover/search.ts';

/*
 * Opening the story "Seit deinem letzten Besuch" over Entdecken (prototype-spec §10.2, §14.1):
 * an entry in the history without a page of its own (`page.state.story`, the key of the circle
 * tapped), so that Back closes it, as the book sheet does. The app frame hosts the story from it.
 * "Zu meinen Hörbüchern" on its last card puts "Meine Hörbücher" in the place of that entry
 * (§10.3): the entry goes first, as with Back, then "Meine Hörbücher" gets an entry of its own.
 * Put into the story's entry, the page would share Entdecken's place in the router's history,
 * and Back from it would change the address but leave "Meine Hörbücher" on screen.
 */

/** The circle whose tap opened the story: the focus goes back to it when the story closes. */
let opener: HTMLElement | null = null;

/** "Zu meinen Hörbüchern" took the story's entry away: "Meine Hörbücher" follows. */
let mineNext = false;
/** The focus was in the story then: the heading of "Meine Hörbücher" gets it. */
let mineFocus = false;

/**
 * Open the story at the item `key`, over Entdecken without a search (the language kept). A tap
 * while it is open already does nothing: there is one story at a time.
 */
export function openStory(key: string, from: HTMLElement | null = null): Promise<void> {
	if (storyKeyOf(page.state) !== null) return Promise.resolve();
	opener = from;
	mineNext = false;
	mineFocus = false;
	return goto(searchHrefOf(page.url, ''), { shallow: true, state: { story: key } });
}

/**
 * "Zu meinen Hörbüchern": the story closes as with Back, and "Meine Hörbücher" follows once its
 * entry is gone (`mineAfterStory`). `focusHeading`: the focus was in the story, and goes to the
 * heading of "Meine Hörbücher" instead of back to a circle.
 */
export function storyToMine(focusHeading: boolean): void {
	opener = null;
	mineNext = true;
	mineFocus = focusHeading;
	closeStory();
}

/**
 * The story closed: after "Zu meinen Hörbüchern" go there now, from the top, with an entry of
 * its own (so that Back leads to Entdecken). Null after any other close.
 */
export function mineAfterStory(): Promise<void> | null {
	if (!mineNext) return null;
	mineNext = false;
	return goto(resolve('/app/mine'));
}

/** On "Meine Hörbücher" after "Zu meinen Hörbüchern": whether its heading gets the focus, once. */
export function takeMineFocus(): boolean {
	const focus = mineFocus;
	mineFocus = false;
	return focus;
}

/** X, Esc, the backdrop, forward past the summary: the same as Back. */
export function closeStory(): void {
	history.back();
}

/** The circle that opened the story, once. */
export function takeStoryOpener(): HTMLElement | null {
	const element = opener;
	opener = null;
	return element;
}

/** The key of the story open in a page state, or null. */
export function storyKeyOf(state: App.PageState): string | null {
	return typeof state.story === 'string' && state.story !== '' ? state.story : null;
}
