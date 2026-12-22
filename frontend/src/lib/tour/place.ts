/** Where the card of a tour step goes on the screen. Plain numbers, so it can be tested. */

export interface Box {
	top: number;
	left: number;
	width: number;
	height: number;
}

export interface Size {
	width: number;
	height: number;
}

export interface Placement {
	top: number;
	left: number;
	/** `over`: the part fills the screen, the card lies on its lower edge. */
	side: 'center' | 'below' | 'above' | 'right' | 'left' | 'over';
}

/** Room between the highlighted part and the card. */
export const GAP = 12;
/** Room the card keeps to the edge of the screen. */
export const EDGE = 12;
/** The highlight is this much larger than the part it frames. */
export const PADDING = 6;

function clamp(value: number, low: number, high: number): number {
	return Math.max(low, Math.min(value, Math.max(low, high)));
}

/** The frame around a part: a little larger than it, and never outside the screen. */
export function frame(part: Box, view: Size): Box {
	const top = Math.max(0, part.top - PADDING);
	const left = Math.max(0, part.left - PADDING);
	const bottom = Math.min(view.height, part.top + part.height + PADDING);
	const right = Math.min(view.width, part.left + part.width + PADDING);
	return { top, left, width: Math.max(0, right - left), height: Math.max(0, bottom - top) };
}

/** A part counts as on the screen when enough of it shows to point at it. */
export function inView(part: Box, view: Size, margin = 0): boolean {
	return (
		part.top >= margin &&
		part.left >= 0 &&
		part.top + part.height <= view.height - margin &&
		part.left + part.width <= view.width
	);
}

/**
 * Below the part if there is room, else above, else next to it; `beside` asks for next to it
 * first (the side navigation). Without a part, the middle of the screen.
 */
export function placeCard(target: Box | null, card: Size, view: Size, beside = false): Placement {
	const maxLeft = view.width - card.width - EDGE;
	const maxTop = view.height - card.height - EDGE;
	if (!target) {
		return {
			top: clamp((view.height - card.height) / 2, EDGE, maxTop),
			left: clamp((view.width - card.width) / 2, EDGE, maxLeft),
			side: 'center'
		};
	}

	const bottom = target.top + target.height;
	const right = target.left + target.width;
	const centred = clamp(target.left + target.width / 2 - card.width / 2, EDGE, maxLeft);
	const level = clamp(target.top, EDGE, maxTop);

	const below = (): Placement | null =>
		bottom + GAP + card.height + EDGE <= view.height
			? { top: bottom + GAP, left: centred, side: 'below' }
			: null;
	const above = (): Placement | null =>
		target.top - GAP - card.height >= EDGE
			? { top: target.top - GAP - card.height, left: centred, side: 'above' }
			: null;
	const toRight = (): Placement | null =>
		right + GAP + card.width + EDGE <= view.width
			? { top: level, left: right + GAP, side: 'right' }
			: null;
	const toLeft = (): Placement | null =>
		target.left - GAP - card.width >= EDGE
			? { top: level, left: target.left - GAP - card.width, side: 'left' }
			: null;

	const order = beside ? [toRight, below, above, toLeft] : [below, above, toRight, toLeft];
	for (const attempt of order) {
		const found = attempt();
		if (found) return found;
	}
	return { top: clamp(maxTop, EDGE, maxTop), left: centred, side: 'over' };
}
