import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { page } from '$app/state';
import { bookHref } from '#lib/discover/links.ts';
import { MediaQuery } from 'svelte/reactivity';
import { noteDeparture } from './fly.ts';

/*
 * Opening a book in the request app (portal prototype "Buch als Bühne", docs/oberflaeche.md
 * #request-app-nutzer). Every link to a book (`/app/books/{asin}`) opens it, wherever its cover
 * stands. From 900px that is the book's page beside the side bar, an ordinary navigation. On
 * phones it is a sheet over the view: an entry in the history without a page of its own
 * (`page.state.book`), so that Back closes it and the view under it stays as it was. The app
 * frame catches the taps on such links (`openBookLinks`) and hosts the sheet.
 */

/** From 900px (`desktop:`) a book opens as its page, below that as a sheet over the view. */
export const desktop = new MediaQuery('min-width: 56.25rem');

/** The ASIN in the address of a book in the request app, or null for any other address. */
export function bookAsinOf(
	url: Pick<URL, 'pathname'>,
	app: string = resolve('/app')
): string | null {
	const prefix = `${app}/books/`;
	if (!url.pathname.startsWith(prefix)) return null;
	const rest = url.pathname.slice(prefix.length);
	if (rest === '' || rest.includes('/')) return null;
	try {
		return decodeURIComponent(rest);
	} catch {
		return null;
	}
}

/** The parts of a click that tell a plain tap (or Enter) from one asking for a new tab. */
export type ClickKeys = Pick<
	MouseEvent,
	'defaultPrevented' | 'button' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'altKey'
>;

/** A plain tap or Enter on a link, which nothing before took: not a new tab or window. */
export function plainClick(event: ClickKeys): boolean {
	return (
		!event.defaultPrevented &&
		event.button === 0 &&
		!event.metaKey &&
		!event.ctrlKey &&
		!event.shiftKey &&
		!event.altKey
	);
}

/** The element whose tap opened the sheet: the focus goes back to it when the sheet closes. */
let opener: HTMLElement | null = null;

/**
 * Open a book as a sheet over the view (phones). A book opened inside the sheet (a similar
 * title, another reading) takes the sheet's place in the history, so that one Back still
 * closes it, and the focus still goes back to the cover that opened the first.
 */
export function openBook(asin: string, from: HTMLElement | null = null): Promise<void> {
	const replace = page.state.book !== undefined;
	if (!replace) opener = from;
	return goto(bookHref(asin), { shallow: true, replace, state: { book: asin } });
}

/** Close the sheet: the same as Back, which takes the sheet's entry off the history again. */
export function closeBook(): void {
	history.back();
}

/** The element that opened the sheet, once: the frame gives it the focus when the sheet closed. */
export function takeOpener(): HTMLElement | null {
	const element = opener;
	opener = null;
	return element;
}

/**
 * The frame's click handler: on phones a plain tap on a link to a book opens the book as a
 * sheet instead of its page. Links into a new tab, downloads and full reloads stay links, and
 * from 900px every link goes to the book's page. On every width the tap notes the cover it
 * came from, which then flies into the book (`noteDeparture`, `lib/book/fly.ts`).
 */
export function openBookLinks(event: MouseEvent): void {
	if (!plainClick(event) || !(event.target instanceof Element)) return;
	const anchor = event.target.closest('a');
	if (!(anchor instanceof HTMLAnchorElement) || !anchor.href) return;
	if (anchor.hasAttribute('download') || (anchor.target && anchor.target !== '_self')) return;
	if (anchor.closest('[data-sveltekit-reload]:not([data-sveltekit-reload="off"])')) return;
	if (anchor.origin !== location.origin) return;
	const asin = bookAsinOf(anchor);
	// The book's own page, from a link on itself: nothing to open.
	if (asin === null || (page.state.book === undefined && asin === bookAsinOf(page.url))) return;
	if (desktop.current) {
		// The router follows the link to the book's page.
		noteDeparture(asin, anchor);
		return;
	}
	event.preventDefault();
	if (asin === page.state.book) return;
	noteDeparture(asin, anchor);
	void openBook(asin, anchor);
}

/** The view's heading, made focusable for a script (it is no stop for Tab). */
export function viewHeading(): HTMLElement | null {
	const heading = document.querySelector<HTMLElement>('main h1');
	if (heading && !heading.hasAttribute('tabindex')) heading.tabIndex = -1;
	return heading;
}

/** An element the focus can go back to: still there, shown, and a stop for Tab. */
export function focusable(element: HTMLElement | null): element is HTMLElement {
	return (
		element !== null &&
		element.isConnected &&
		element.offsetParent !== null &&
		element.tabIndex >= 0
	);
}

/**
 * A link to this book in the view that Tab stops at, where the focus goes when its opener is
 * gone or is a cover beside its title (`tabindex="-1"`): the nearest to `near`, else the first.
 */
export function linkToBook(asin: string, near: Element | null = null): HTMLElement | null {
	const main = document.querySelector('main');
	if (!main) return null;
	const selector = `a[href="${CSS.escape(bookHref(asin))}"]:not([tabindex="-1"])`;
	let node = near?.isConnected ? near : null;
	while (node && main.contains(node)) {
		const link = node.querySelector<HTMLElement>(selector);
		if (link) return link;
		node = node.parentElement;
	}
	return main.querySelector<HTMLElement>(selector);
}

/** How long the focus waits on the heading for the view's covers after Back from a book. */
export const COVERS_WAIT_MS = 3000;

/**
 * After Back from a book's page, when the focus is nowhere: to a link to that book in the view.
 * The view builds its covers anew, so the focus waits on the view's heading until such a link
 * is there (`COVERS_WAIT_MS` at most), unless the person moved it meanwhile.
 */
export function focusBookInView(asin: string): void {
	const active = document.activeElement;
	if (active && active !== document.body) return;
	const link = linkToBook(asin);
	if (link) {
		link.focus({ preventScroll: true });
		return;
	}
	const heading = viewHeading();
	if (!heading) return;
	heading.focus({ preventScroll: true });
	const until = performance.now() + COVERS_WAIT_MS;
	const look = (): void => {
		if (document.activeElement !== heading) return;
		const found = linkToBook(asin);
		if (found) found.focus({ preventScroll: true });
		else if (performance.now() < until) setTimeout(look, 100);
	};
	setTimeout(look, 100);
}

/**
 * Whether a key comes from a field that takes text, where Esc belongs to the field (a list
 * of suggestions, the note to the admin) and does not close the book.
 */
export function fromTextField(target: EventTarget | null): boolean {
	if (!(target instanceof HTMLElement)) return false;
	if (target.isContentEditable || target instanceof HTMLTextAreaElement) return true;
	if (target instanceof HTMLSelectElement) return true;
	return (
		target instanceof HTMLInputElement &&
		!['button', 'checkbox', 'radio', 'range', 'reset', 'submit'].includes(target.type)
	);
}
