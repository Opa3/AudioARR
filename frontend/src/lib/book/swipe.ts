/*
 * Dragging the book's sheet down to close it (phones; portal prototype "Buch als Bühne",
 * prototype-spec §5.7, plan of step 5 §7). It starts only with one finger and while the sheet is
 * scrolled to its top; a finger that moves up first scrolls the sheet instead. The sheet follows
 * the finger, also when the finger takes it while it still moves by itself (coming up, springing
 * back: `takeSwipe`); let go, it closes once the finger moved it more than 100 px down or faster
 * than 0.6 px per millisecond, else it springs back. The page work is in `BookSheet`.
 */

/** Past this many pixels down, letting go closes the sheet. */
export const CLOSE_DISTANCE = 100;

/** Faster than this many pixels per millisecond, on average since the touch, letting go closes it. */
export const CLOSE_SPEED = 0.6;

/** A drag of the sheet under way. */
export interface Swipe {
	/** Where the finger touched (or took the moving sheet), in CSS pixels from the top of the window. */
	readonly y: number;
	/** `performance.now()` of the touch. */
	readonly at: number;
	/** How far down the sheet stands now, following the finger (never above its place). */
	readonly dy: number;
	/** Where the sheet stood when the finger took it while it still moved; 0 for a resting sheet. */
	readonly from: number;
}

/** What a touch event says: how many fingers, and where the first is. */
export interface Touching {
	touches: number;
	y: number;
}

/** A touch on the sheet: a swipe, or null when it belongs to the scroll or to two fingers. */
export function startSwipe(touch: Touching & { scrollTop: number; at: number }): Swipe | null {
	if (touch.touches !== 1 || touch.scrollTop > 0) return null;
	return { y: touch.y, at: touch.at, dy: 0, from: 0 };
}

/**
 * The finger, going down, takes the sheet while it still moves by itself (sliding up after
 * opening, springing back): from where the sheet stands now, `from` pixels down, it follows the
 * finger at `y`.
 */
export function takeSwipe(swipe: Swipe, touch: { y: number; from: number }): Swipe {
	const from = Math.max(0, touch.from);
	return { ...swipe, y: touch.y, dy: from, from };
}

/**
 * The finger moved: where the sheet goes, or null when the swipe is over (a second finger came,
 * or the finger went up before it went down).
 */
export function moveSwipe(swipe: Swipe, touch: Touching): Swipe | null {
	if (touch.touches > 1) return null;
	const dy = swipe.from + touch.y - swipe.y;
	if (dy <= 0 && swipe.dy === 0) return null;
	return { ...swipe, dy: Math.max(0, dy) };
}

/** What letting go does: close the sheet, spring back, or nothing (it never moved). */
export type SwipeEnd = 'close' | 'back' | 'none';

export function endSwipe(swipe: Swipe, at: number): SwipeEnd {
	if (swipe.dy === 0) return 'none';
	const elapsed = at - swipe.at;
	// The way the finger moved the sheet down, not where it stood when the finger took it.
	const down = swipe.dy - swipe.from;
	const speed = down <= 0 ? 0 : elapsed > 0 ? down / elapsed : Number.POSITIVE_INFINITY;
	return down > CLOSE_DISTANCE || speed > CLOSE_SPEED ? 'close' : 'back';
}
