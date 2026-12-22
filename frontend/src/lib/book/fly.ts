import { animationOf, reducedMotion } from '#lib/motion.ts';
import {
	freshDeparture,
	intoBookFrames,
	landingFrame,
	placed,
	placeOn,
	sameRect,
	settled,
	timeLeft,
	toTabFrames,
	type Rect,
	type Shift
} from './flight.ts';

/*
 * The flights in the page (plan of step 5 §3, §4, §6). A tap on a link to a book notes its cover
 * (`noteDeparture`); the book that opens takes it (`takeDeparture`) and lets a copy of it fly
 * onto its big cover (`flyIntoBook`): in the sheet on phones, on the page from 900px. From 900px
 * a still copy of the view fades away over a book's page that opens (`fadeOutView`), and one of
 * the page over the view when it is left (`fadeOutPage`). Closing a
 * book after "Anfragen" there (`armTabFlight`), a copy of its big cover flies in an arc to the
 * tab "Meine Hörbücher" (`flyToTab`), whose icon pulses when it lands (`pulseTab`).
 *
 * None of them stands in the way: the copies take no pointer and no focus, are gone when they
 * landed or were cancelled, and the focus and the history never wait for them. Under reduced
 * motion, read when a flight would start, nothing flies.
 */

/** The cover of a tap on a link to a book, where it stood. */
export interface Departure {
	asin: string;
	src: string;
	rect: Rect;
	/** Its corner, in pixels. */
	radius: number;
	/** `performance.now()` of the tap. */
	at: number;
}

let departure: Departure | null = null;

function rectOf(box: DOMRectReadOnly): Rect {
	return { x: box.left, y: box.top, width: box.width, height: box.height };
}

function canAnimate(): boolean {
	return typeof Element !== 'undefined' && typeof Element.prototype.animate === 'function';
}

/** The corner of `element`, or of the first box around it up to `upTo` that rounds its own. */
function radiusOf(element: Element, upTo: Element = element): number {
	for (let node: Element | null = element; node; node = node.parentElement) {
		const radius = Number.parseFloat(getComputedStyle(node).borderTopLeftRadius);
		if (radius > 0) return radius;
		if (node === upTo) break;
	}
	return 0;
}

/**
 * A tap on a link to a book: its cover, an image in the link, else in the card around it
 * (`data-book-card`: the suggestion, a ready card, a question card, a calendar entry), if it is
 * loaded and shown. A link without a cover notes nothing, and the book opens without a flight.
 */
export function noteDeparture(asin: string, link: Element): void {
	departure = null;
	const card = link.closest('[data-book-card]');
	const image = link.querySelector('img') ?? card?.querySelector('img') ?? null;
	if (!(image instanceof HTMLImageElement) || !image.complete || image.naturalWidth === 0) return;
	const rect = rectOf(image.getBoundingClientRect());
	if (rect.width === 0 || rect.height === 0) return;
	departure = {
		asin,
		src: image.currentSrc || image.src,
		rect,
		radius: radiusOf(image, card ?? link),
		at: performance.now()
	};
}

/** The cover of the tap that opens this book, once, while the tap is fresh. */
export function takeDeparture(asin: string, now: number = performance.now()): Departure | null {
	const found = departure;
	if (found === null) return null;
	if (!freshDeparture(found.at, now)) {
		departure = null;
		return null;
	}
	if (found.asin !== asin) return null;
	departure = null;
	return found;
}

/**
 * Where `element` stands once the layers around it stopped moving: its rectangle without the
 * translations of every transformed box around it (the sheet sliding up, the page rising).
 */
export function settledRectOf(element: Element): Rect {
	const shifts: Shift[] = [];
	for (let node: Element | null = element; node; node = node.parentElement) {
		const transform = getComputedStyle(node).transform;
		if (!transform || transform === 'none') continue;
		const matrix = new DOMMatrixReadOnly(transform);
		shifts.push({ x: matrix.m41, y: matrix.m42 });
	}
	return settled(rectOf(element.getBoundingClientRect()), shifts);
}

/** A cover on its way into a book. */
export interface Flight {
	/** The landing place changed (the big cover took the place of its sketch): fly there. */
	retarget(to: HTMLElement): void;
	/** Stop at once and take the copy away. */
	cancel(): void;
	/** `true` once the copy landed and went, `false` when it was cancelled. */
	readonly done: Promise<boolean>;
}

/** The cover flying now: one at a time. */
let flying: Flight | null = null;

/**
 * Stop the cover flying now, if any: the sheet it flies into goes down (its book stays until
 * the sheet is gone), so the copy must not land in it.
 */
export function cancelCoverFlight(): void {
	flying?.cancel();
}

/** How long a landed copy waits for the big cover's own image, so that no dark box blinks. */
const IMAGE_WAIT_MS = 500;

/** The landing place shows its cover: the image loaded, or the big cover has none to load. */
function showsCover(slot: HTMLElement): boolean {
	if (!slot.isConnected || !slot.hasAttribute('data-big-cover')) return false;
	const image = slot.querySelector('img');
	return image === null || (image.complete && image.naturalWidth > 0);
}

/**
 * A copy of the tapped cover flies onto `to`, the cover's place in the book (the big cover or,
 * while the book loads, its sketch), which stays invisible meanwhile. Null under reduced motion
 * or where the browser cannot animate.
 */
export function flyIntoBook(from: Departure, to: HTMLElement): Flight | null {
	if (reducedMotion() || !canAnimate()) return null;
	const motion = animationOf('coverIn');
	const copy = document.createElement('img');
	copy.alt = '';
	copy.referrerPolicy = 'no-referrer';
	copy.src = from.src;
	// Drawn in the first frame: the picture is loaded already, an async decode would blink.
	copy.decoding = 'sync';
	copy.setAttribute('aria-hidden', 'true');
	copy.dataset.flight = '';
	Object.assign(copy.style, {
		position: 'fixed',
		left: `${from.rect.x}px`,
		top: `${from.rect.y}px`,
		width: `${from.rect.width}px`,
		height: `${from.rect.height}px`,
		margin: '0',
		objectFit: 'cover',
		transformOrigin: '0 0',
		pointerEvents: 'none',
		zIndex: '50'
	});
	document.body.append(copy);

	let slot = to;
	let end = settledRectOf(slot);
	let radius = radiusOf(slot);
	const started = performance.now();
	let animation = copy.animate(intoBookFrames(from.rect, end, { from: from.radius, to: radius }), {
		...motion,
		fill: 'forwards'
	});
	let over = false;
	let waitUntil: number | null = null;
	let settle: (landed: boolean) => void = () => {};
	const done = new Promise<boolean>((resolve) => {
		settle = resolve;
	});

	function finish(landed: boolean): void {
		if (over) return;
		over = true;
		animation.cancel();
		copy.remove();
		if (flying === handle) flying = null;
		settle(landed);
	}

	// Landed: stay on the big cover until its own image is there, a moment at most.
	function land(): void {
		if (over) return;
		const now = performance.now();
		waitUntil ??= now + IMAGE_WAIT_MS;
		if (animation.playState === 'finished' && (showsCover(slot) || now >= waitUntil)) {
			finish(true);
			return;
		}
		requestAnimationFrame(land);
	}

	function follow(current: Animation): void {
		current.finished.then(
			() => {
				if (current === animation && waitUntil === null) land();
			},
			() => {
				// Cancelled: by `finish`, or for a new landing place.
			}
		);
	}
	follow(animation);

	const handle: Flight = {
		retarget(next) {
			if (over) return;
			slot = next;
			const rect = settledRectOf(next);
			radius = radiusOf(next);
			if (sameRect(rect, end)) return;
			end = rect;
			const style = getComputedStyle(copy);
			const matrix = new DOMMatrixReadOnly(
				style.transform === 'none' ? undefined : style.transform
			);
			const now = placed(from.rect, {
				scaleX: matrix.a,
				scaleY: matrix.d,
				x: matrix.e,
				y: matrix.f
			});
			const corner = style.borderRadius;
			const before = animation;
			animation = copy.animate(
				[
					{ transform: placeOn(from.rect, now), borderRadius: corner },
					landingFrame(from.rect, end, radius)
				],
				{
					duration: timeLeft(motion.duration, performance.now() - started),
					easing: motion.easing,
					fill: 'forwards'
				}
			);
			before.cancel();
			follow(animation);
		},
		cancel() {
			finish(false);
		},
		done
	};
	flying?.cancel();
	flying = handle;
	return handle;
}

/** Attributes that name a place in the view, which its copy must not take. */
const NAMING = ['id', 'data-book-page', 'data-big-cover', 'data-book-cta', 'data-tour'];

/**
 * A still copy of `source` for a layer over the page: nothing in it names a place of the page
 * (no ids, no `main`, so that nothing looking for the view finds the copy), its pictures are
 * drawn at once, and `scrolled` puts its rows where the person had scrolled them. `prepare`
 * sees the copy before it loses its names.
 */
function stillCopy(
	source: HTMLElement,
	prepare: (copy: HTMLElement) => void = () => {}
): { copy: HTMLElement; scrolled: () => void } {
	const copy = source.cloneNode(true) as HTMLElement;
	prepare(copy);
	const sources = [source, ...source.querySelectorAll('*')];
	const copies = [copy, ...copy.querySelectorAll('*')];
	const offsets: Array<[Element, number, number]> = [];
	const pictures: Array<[HTMLImageElement, HTMLImageElement]> = [];
	sources.forEach((element, index) => {
		const twin = copies[index];
		if (twin && (element.scrollLeft !== 0 || element.scrollTop !== 0)) {
			offsets.push([twin, element.scrollLeft, element.scrollTop]);
		}
		if (element instanceof HTMLImageElement && twin instanceof HTMLImageElement) {
			pictures.push([element, twin]);
		}
	});
	// Its pictures show from the first frame: eager (a lazy copy waits for layout), decoded at
	// once. A copy the browser does not take from its loaded pictures at once (seen in Chrome for
	// a picture the view shows again further on, not loaded there yet) would show its empty box
	// for a few frames: it is drawn from the picture on screen instead.
	for (const [picture, twin] of pictures) {
		twin.removeAttribute('loading');
		twin.decoding = 'sync';
		if (twin.complete && twin.naturalWidth > 0) continue;
		if (!picture.complete || picture.naturalWidth === 0) continue;
		twin.replaceWith(drawnFrom(picture, twin));
	}
	for (const element of copies) {
		for (const name of NAMING) element.removeAttribute(name);
	}
	for (const landmark of copy.querySelectorAll('main')) {
		const plain = document.createElement('div');
		plain.className = landmark.className;
		plain.append(...landmark.childNodes);
		landmark.replaceWith(plain);
	}
	const scrolled = (): void => {
		for (const [twin, left, top] of offsets) {
			twin.scrollLeft = left;
			twin.scrollTop = top;
		}
	};
	return { copy, scrolled };
}

/** `picture` drawn on a canvas that takes the place, classes and fit of its copy `twin`. */
function drawnFrom(picture: HTMLImageElement, twin: HTMLImageElement): HTMLCanvasElement {
	const canvas = document.createElement('canvas');
	canvas.width = picture.naturalWidth;
	canvas.height = picture.naturalHeight;
	canvas.getContext('2d')?.drawImage(picture, 0, 0);
	canvas.className = twin.className;
	canvas.style.cssText = twin.style.cssText;
	return canvas;
}

/** A layer over the column beside the side bar: fixed, inert, hidden from screen readers, untouchable. */
function layerOver(area: DOMRect): HTMLElement {
	const layer = document.createElement('div');
	layer.inert = true;
	layer.setAttribute('aria-hidden', 'true');
	Object.assign(layer.style, {
		position: 'fixed',
		left: `${area.left}px`,
		top: '0',
		width: `${area.width}px`,
		height: '100vh',
		overflow: 'hidden',
		pointerEvents: 'none',
		zIndex: '20'
	});
	return layer;
}

/**
 * Leaving a book's page from 900px: a still copy of the page sinks and fades out over the view
 * that takes its place (`MOTION.pageOut`), on a ground that fades away with it (`scrimOut`).
 * The view under it is there at once: taps go through, the focus and the history go on.
 * Nothing under reduced motion.
 */
export function fadeOutPage(page: Element | null): void {
	if (!(page instanceof HTMLElement) || reducedMotion() || !canAnimate()) return;
	const column = page.closest('main')?.parentElement ?? null;
	if (!column) return;
	const area = column.getBoundingClientRect();
	const box = page.getBoundingClientRect();

	const layer = layerOver(area);
	layer.style.background = 'var(--surface)';
	const { copy, scrolled } = stillCopy(page, (found) => {
		// A cover still on its way into the page shows in its place.
		for (const cover of found.querySelectorAll<HTMLElement>('[data-big-cover]')) {
			cover.style.opacity = '1';
		}
	});
	Object.assign(copy.style, {
		position: 'absolute',
		left: `${box.left - area.left}px`,
		top: `${box.top}px`,
		width: `${box.width}px`,
		margin: '0'
	});
	layer.append(copy);
	document.body.append(layer);
	scrolled();

	const ground = layer.animate([{ opacity: 1 }, { opacity: 0 }], {
		...animationOf('scrimOut'),
		fill: 'forwards'
	});
	copy.animate(
		[
			{ opacity: 1, transform: 'none' },
			{ opacity: 0, transform: 'translateY(18px)' }
		],
		{ ...animationOf('pageOut'), fill: 'forwards' }
	);
	ground.finished.then(
		() => layer.remove(),
		() => layer.remove()
	);
}

/**
 * Opening a book's page from 900px: a still copy of the view it leaves (the column beside the
 * side bar, `main`'s parent) stays over the page that comes and goes away as in the prototype,
 * where the ground comes over the view (`MOTION.scrimIn`) while the page rises over both
 * (`pageIn`): the copy fades with both at once. The page under it takes taps, the focus and
 * the history at once. Nothing under reduced motion.
 */
export function fadeOutView(view: Element | null): void {
	if (!(view instanceof HTMLElement) || reducedMotion() || !canAnimate()) return;
	const column = view.parentElement;
	if (!column) return;
	const area = column.getBoundingClientRect();

	const layer = layerOver(area);
	// The view as it was on screen, on its own ground: none of the page shows through it.
	const still = document.createElement('div');
	Object.assign(still.style, { position: 'absolute', inset: '0', background: 'var(--surface)' });
	const { copy, scrolled } = stillCopy(column);
	Object.assign(copy.style, {
		position: 'absolute',
		left: '0',
		top: `${area.top}px`,
		width: `${area.width}px`,
		margin: '0'
	});
	still.append(copy);
	layer.append(still);
	document.body.append(layer);
	scrolled();

	const ground = layer.animate([{ opacity: 1 }, { opacity: 0 }], {
		...animationOf('scrimIn'),
		fill: 'forwards'
	});
	still.animate([{ opacity: 1 }, { opacity: 0 }], { ...animationOf('pageIn'), fill: 'forwards' });
	ground.finished.then(
		() => layer.remove(),
		() => layer.remove()
	);
}

/** A navigation in the app happened since the document loaded (`noteNavigation`). */
let navigated = false;

/** The frame (`onNavigate`): a navigation in the app begins. From now on a book's page fades in. */
export function noteNavigation(): void {
	navigated = true;
}

/**
 * Whether a book's page that appears now came by a navigation in the app: loaded with the
 * document (a link from outside, a reload) it stands at once, as every view on load.
 */
export function cameByNavigation(): boolean {
	return navigated;
}

/** The book asked for while it was shown: closing it sends its cover to "Meine Hörbücher". */
let armed: string | null = null;

/** "Anfragen" went through on the book that is shown: closing it sends its cover to the tab. */
export function armTabFlight(asin: string): void {
	armed = asin;
}

/**
 * The request of this book was undone or withdrawn: closing it sends nothing. Whether it was
 * armed.
 */
export function disarmTabFlight(asin: string): boolean {
	if (armed !== asin) return false;
	armed = null;
	return true;
}

/**
 * The book closed (the sheet went, the page was left): whether its cover goes to the tab. Once,
 * and only for the book that asked; another book in its place forgets it (`BookView`).
 */
export function takeTabFlight(asin: string): boolean {
	if (armed !== asin) return false;
	armed = null;
	return true;
}

/** The cover on its way to the tab, and the book it belongs to. */
let toTab: { asin: string; copy: HTMLElement; animation: Animation } | null = null;

/**
 * Take the cover on its way to the tab away at once, without its pulse: "Rückgängig" while it
 * flies (prototype `cancelFlight`). Only that book's, when one is named.
 */
export function cancelTabFlight(asin?: string): void {
	const flying = toTab;
	if (flying === null || (asin !== undefined && flying.asin !== asin)) return;
	toTab = null;
	flying.animation.cancel();
	flying.copy.remove();
}

/** The icon of the tab "Meine Hörbücher" on screen: in the side bar from 900px, else in the bar. */
function tabIcon(): Element | null {
	const icons = document.querySelectorAll('[data-tab-icon="mine"]');
	return [...icons].find((icon) => icon.getClientRects().length > 0) ?? null;
}

/**
 * The tab "Meine Hörbücher" answers: its icon grows a little and back (`MOTION.tabPulse`), when
 * a cover landed on it or an offer of "Seit deinem letzten Besuch" was asked for. Nothing under
 * reduced motion.
 */
export function pulseTab(): void {
	if (typeof document === 'undefined' || reducedMotion() || !canAnimate()) return;
	tabIcon()?.animate(
		[{ transform: 'scale(1)' }, { transform: 'scale(1.25)' }, { transform: 'scale(1)' }],
		animationOf('tabPulse')
	);
}

/**
 * Closing a book after "Anfragen" there: a copy of its big cover (`cover`, `[data-big-cover]`)
 * flies in an arc to the tab "Meine Hörbücher" (`MOTION.toTab`), where the icon pulses. The big
 * cover itself is hidden meanwhile, as the sheet slides down or the page fades with it. Under
 * reduced motion it skips to the landing, which does not move either; without a picture to copy
 * only the tab pulses. The copy takes no pointer and no focus, and "Rückgängig" takes it away
 * (`cancelTabFlight`). Settles once it landed (`true`, at once when nothing flies) or was taken
 * away (`false`): the tip on the tab waits for the landing (`lib/tour/Tip.svelte`).
 */
export function flyToTab(asin: string, cover: Element | null): Promise<boolean> {
	cancelTabFlight();
	if (reducedMotion() || !canAnimate()) return Promise.resolve(true);
	const icon = tabIcon();
	if (!(cover instanceof HTMLElement) || icon === null) return Promise.resolve(true);
	const image = cover.querySelector('img');
	const from = rectOf(cover.getBoundingClientRect());
	if (
		!(image instanceof HTMLImageElement) ||
		!image.complete ||
		image.naturalWidth === 0 ||
		from.width === 0
	) {
		pulseTab();
		return Promise.resolve(true);
	}
	const copy = document.createElement('img');
	copy.alt = '';
	copy.referrerPolicy = 'no-referrer';
	copy.src = image.currentSrc || image.src;
	// Drawn in the first frame, as the cover it hides: an async decode left its place empty
	// for about 50 ms while the view behind it rendered (desktop).
	copy.decoding = 'sync';
	copy.setAttribute('aria-hidden', 'true');
	copy.dataset.flight = '';
	Object.assign(copy.style, {
		position: 'fixed',
		left: `${from.x}px`,
		top: `${from.y}px`,
		width: `${from.width}px`,
		height: `${from.height}px`,
		margin: '0',
		objectFit: 'cover',
		borderRadius: `${radiusOf(cover)}px`,
		transformOrigin: '0 0',
		pointerEvents: 'none',
		// Over the sheet, the page going away and the toast, as in the prototype; it never takes a
		// tap, so "Rückgängig" under it still answers.
		zIndex: '45'
	});
	document.body.append(copy);
	cover.style.visibility = 'hidden';
	const animation = copy.animate(toTabFrames(from, rectOf(icon.getBoundingClientRect())), {
		...animationOf('toTab'),
		fill: 'forwards'
	});
	const flying = { asin, copy, animation };
	toTab = flying;
	return animation.finished.then(
		() => {
			if (toTab !== flying) return false;
			toTab = null;
			copy.remove();
			pulseTab();
			return true;
		},
		() => {
			copy.remove();
			return false;
		}
	);
}
