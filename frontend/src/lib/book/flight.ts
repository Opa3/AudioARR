/*
 * The arithmetic of the cover flights (plan of step 5 §3, §6): into a book, a copy of the tapped
 * cover, laid out at the tap (`transform-origin: 0 0`), moves and scales onto the big cover of
 * the book that opens (portal prototype `openSheet`); out of it after a request, a copy of the
 * big cover flies in an arc to the tab "Meine Hörbücher" (prototype `flyToTab`). The page work
 * is in `fly.ts`.
 */

/** A box on the screen, in CSS pixels of the viewport. */
export interface Rect {
	x: number;
	y: number;
	width: number;
	height: number;
}

/** How far a layer is moved by its transform (`translate`) at this moment. */
export interface Shift {
	x: number;
	y: number;
}

/** The part of a transform the flight reads back: its scale and its translation. */
export interface Placement {
	scaleX: number;
	scaleY: number;
	x: number;
	y: number;
}

/**
 * A tap this long ago still sends its cover into the book that opens: on phones the sheet opens
 * at once, from 900px the page has to load first.
 */
export const DEPARTURE_MS = 1000;

/** A flight that changes its landing place goes on for at least this long. */
export const RETARGET_MIN_MS = 80;

/**
 * Where a box stands once the layers around it stopped moving: its rectangle without their
 * translations (the sheet sliding up from 105 %, the page rising 18 px).
 */
export function settled(rect: Rect, shifts: readonly Shift[]): Rect {
	let { x, y } = rect;
	for (const shift of shifts) {
		x -= shift.x;
		y -= shift.y;
	}
	return { x, y, width: rect.width, height: rect.height };
}

/** Two boxes in the same place, give or take `tolerance` pixels on every edge. */
export function sameRect(a: Rect, b: Rect, tolerance = 1): boolean {
	return (
		Math.abs(a.x - b.x) <= tolerance &&
		Math.abs(a.y - b.y) <= tolerance &&
		Math.abs(a.x + a.width - (b.x + b.width)) <= tolerance &&
		Math.abs(a.y + a.height - (b.y + b.height)) <= tolerance
	);
}

/** The transform that puts a box laid out at `base` (`transform-origin: 0 0`) onto `rect`. */
export function placeOn(base: Rect, rect: Rect): string {
	const x = rect.x - base.x;
	const y = rect.y - base.y;
	const scaleX = base.width === 0 ? 1 : rect.width / base.width;
	const scaleY = base.height === 0 ? 1 : rect.height / base.height;
	return `translate(${x}px, ${y}px) scale(${scaleX}, ${scaleY})`;
}

/** Where a box laid out at `base` stands under a transform: its translation and scale. */
export function placed(base: Rect, placement: Placement): Rect {
	return {
		x: base.x + placement.x,
		y: base.y + placement.y,
		width: base.width * placement.scaleX,
		height: base.height * placement.scaleY
	};
}

/**
 * The corner of a box laid out at `base` that shows as `radius` pixels once it is scaled onto
 * `rect`: a scale stretches the corner with the box, so it is set smaller by the same factor.
 */
export function cornerOn(base: Rect, rect: Rect, radius: number): string {
	const scaleX = base.width === 0 ? 1 : rect.width / base.width;
	const scaleY = base.height === 0 ? 1 : rect.height / base.height;
	return `${radius / scaleX}px / ${radius / scaleY}px`;
}

/** The end of a flight from a box laid out at `base` onto `to`, with the corner of the landing place. */
export function landingFrame(base: Rect, to: Rect, radius: number): Keyframe {
	return { transform: placeOn(base, to), borderRadius: cornerOn(base, to, radius) };
}

/**
 * The start and end of the copy placed at `from`: from the tapped cover with its corner (6 px
 * on a tile) onto the big cover with its own (10 px).
 */
export function intoBookFrames(
	from: Rect,
	to: Rect,
	radius: { from: number; to: number }
): [Keyframe, Keyframe] {
	return [
		{ transform: placeOn(from, from), borderRadius: cornerOn(from, from, radius.from) },
		landingFrame(from, to, radius.to)
	];
}

/** Whether a tap at `at` is still the one that opens the book at `now` (both `performance.now()`). */
export function freshDeparture(at: number, now: number): boolean {
	return now >= at && now - at <= DEPARTURE_MS;
}

/** How long a flight goes on to a new landing place after `elapsed` of `total` ms. */
export function timeLeft(total: number, elapsed: number): number {
	return Math.max(RETARGET_MIN_MS, total - elapsed);
}

/** How wide the copy is when it reaches the tab "Meine Hörbücher", in pixels. */
export const TAB_SIZE = 28;

/**
 * The arc of the big cover to the tab "Meine Hörbücher", for a copy laid out at `from`
 * (`transform-origin: 0 0`): at 55 % of the time it has gone 55 % of the way across but only
 * 35 % down, at half its size; it ends `size` pixels wide on the middle of the tab's icon `to`,
 * nearly gone (prototype `flyToTab`).
 */
export function toTabFrames(
	from: Rect,
	to: Rect,
	size: number = TAB_SIZE
): [Keyframe, Keyframe, Keyframe] {
	const x = to.x + to.width / 2 - from.x - size / 2;
	const y = to.y + to.height / 2 - from.y - size / 2;
	const scale = from.width === 0 ? 1 : size / from.width;
	return [
		{ transform: 'translate(0px, 0px) scale(1)', opacity: 1 },
		{ transform: `translate(${x * 0.55}px, ${y * 0.35}px) scale(0.45)`, opacity: 1, offset: 0.55 },
		{ transform: `translate(${x}px, ${y}px) scale(${scale})`, opacity: 0.2 }
	];
}
