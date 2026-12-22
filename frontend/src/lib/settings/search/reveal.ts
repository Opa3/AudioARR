/**
 * Takes the person to a setting a search found: scrolls to it, marks it for a moment and puts
 * the cursor in it. The pages load their forms after they open, so the element is waited for
 * (a few seconds) instead of looked for once.
 */
import { scrollBehavior } from '#lib/motion.ts';

/** How long the element may take to appear. */
const WAIT_MS = 6000;
/** How long the mark stays. */
const MARK_MS = 2600;
/** The forms above load at their own pace and push the page down: look again after this. */
const SETTLE_MS = 700;
export const MARK_CLASS = 'reveal-mark';

let running: (() => void) | null = null;

/** The id a page address (`#qbittorrent-category`) names. */
export function idOf(hash: string): string | null {
	if (!hash.startsWith('#') || hash.length < 2) return null;
	try {
		return decodeURIComponent(hash.slice(1));
	} catch {
		return null;
	}
}

/**
 * What to mark for `element`: a card (its section, or that of its heading), the block of a field
 * (the child of the form it sits in), else the element itself.
 */
export function blockOf(element: Element): Element {
	if (element.tagName === 'SECTION') return element;
	if (/^H[1-6]$/.test(element.tagName)) return element.closest('section') ?? element;
	let block = element;
	while (block.parentElement && !block.parentElement.matches('form, section, main, body')) {
		block = block.parentElement;
	}
	return block;
}

/** A field the page does not show (a switch hides it) falls back to the heading of its card. */
function fallbackId(id: string): string | null {
	const section = /^([a-z0-9_]+)-[a-z0-9_]+$/.exec(id)?.[1];
	return section ? `${section}-title` : null;
}

function inView(block: Element): boolean {
	const box = block.getBoundingClientRect();
	return box.top >= 0 && box.bottom <= window.innerHeight;
}

/** Scroll to, mark and enter `element`; the returned function takes the mark off again. */
function show(element: HTMLElement): () => void {
	const block = blockOf(element);
	block.scrollIntoView({ block: 'center', behavior: scrollBehavior() });
	block.classList.add(MARK_CLASS);
	if (element.matches('input, select, textarea, button, a[href]')) {
		element.focus({ preventScroll: true });
	}
	const settle = setTimeout(() => {
		if (!inView(block)) block.scrollIntoView({ block: 'center', behavior: 'auto' });
	}, SETTLE_MS);
	const unmark = setTimeout(() => block.classList.remove(MARK_CLASS), MARK_MS);
	return () => {
		clearTimeout(settle);
		clearTimeout(unmark);
		block.classList.remove(MARK_CLASS);
	};
}

/**
 * Show the element with `id` as soon as it is there. A second call ends the first; the returned
 * function ends this one.
 */
export function reveal(id: string): () => void {
	running?.();
	let observer: MutationObserver | null = null;
	let giveUp: ReturnType<typeof setTimeout> | null = null;
	let undo: (() => void) | null = null;

	function stopWaiting(): void {
		observer?.disconnect();
		observer = null;
		if (giveUp) clearTimeout(giveUp);
		giveUp = null;
	}

	function attempt(lastTry: boolean): void {
		const other = lastTry ? fallbackId(id) : null;
		const element = document.getElementById(id) ?? (other ? document.getElementById(other) : null);
		if (!element || undo) return;
		stopWaiting();
		undo = show(element);
	}

	function end(): void {
		stopWaiting();
		undo?.();
		undo = null;
		if (running === end) running = null;
	}

	running = end;
	attempt(false);
	if (!undo) {
		observer = new MutationObserver(() => attempt(false));
		observer.observe(document.body, { childList: true, subtree: true });
		giveUp = setTimeout(() => {
			attempt(true);
			stopWaiting();
		}, WAIT_MS);
	}
	return end;
}
