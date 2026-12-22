import { describe, expect, it } from 'vitest';
import { EDGE, frame, GAP, inView, PADDING, placeCard, type Box, type Size } from './place';

const desktop: Size = { width: 1280, height: 800 };
const phone: Size = { width: 390, height: 780 };
const card: Size = { width: 352, height: 220 };

function overlaps(a: Box, b: Box): boolean {
	return (
		a.left < b.left + b.width &&
		b.left < a.left + a.width &&
		a.top < b.top + b.height &&
		b.top < a.top + a.height
	);
}

function cardBox(view: Size, target: Box | null, beside = false): Box {
	const placed = placeCard(target, card, view, beside);
	return { top: placed.top, left: placed.left, ...card };
}

describe('placeCard', () => {
	it('puts the card in the middle without a part', () => {
		expect(placeCard(null, card, desktop)).toEqual({ top: 290, left: 464, side: 'center' });
	});

	it('puts the card below the part, centred on it', () => {
		const target = { top: 100, left: 400, width: 200, height: 60 };
		expect(placeCard(target, card, desktop)).toEqual({
			top: 160 + GAP,
			left: 500 - card.width / 2,
			side: 'below'
		});
	});

	it('goes above a part at the bottom of the screen (the phone navigation)', () => {
		const target = { top: 724, left: 200, width: 95, height: 56 };
		const placed = placeCard(target, card, phone);
		expect(placed.side).toBe('above');
		expect(placed.top + card.height).toBe(target.top - GAP);
	});

	it('never leaves the screen on a phone', () => {
		const target = { top: 120, left: 300, width: 80, height: 40 };
		const box = cardBox(phone, target);
		expect(box.left).toBeGreaterThanOrEqual(EDGE);
		expect(box.left + box.width).toBeLessThanOrEqual(phone.width - EDGE);
	});

	it('goes next to an entry of the side navigation instead of over the others', () => {
		const entry = { top: 300, left: 8, width: 208, height: 36 };
		const placed = placeCard(entry, card, desktop, true);
		expect(placed).toEqual({ top: 300, left: 216 + GAP, side: 'right' });
	});

	it('falls back to below when there is no room next to the navigation (phone)', () => {
		const entry = { top: 52, left: 8, width: 110, height: 36 };
		expect(placeCard(entry, card, phone, true).side).toBe('below');
	});

	it('lies over the lower edge of a part that fills the screen', () => {
		const page = { top: 80, left: 0, width: 390, height: 700 };
		const placed = placeCard(page, card, phone);
		expect(placed.side).toBe('over');
		expect(placed.top + card.height).toBe(phone.height - EDGE);
	});

	it.each([
		{ top: 100, left: 400, width: 200, height: 60 },
		{ top: 700, left: 1000, width: 250, height: 80 },
		{ top: 300, left: 8, width: 208, height: 36 },
		{ top: 10, left: 1100, width: 170, height: 40 }
	])('does not cover the part it explains (%o)', (target) => {
		expect(overlaps(cardBox(desktop, target), target)).toBe(false);
	});

	it('stays on the screen while the card has no size yet', () => {
		const placed = placeCard(null, { width: 0, height: 0 }, { width: 0, height: 0 });
		expect(placed.top).toBe(EDGE);
		expect(placed.left).toBe(EDGE);
	});
});

describe('frame', () => {
	it('is a little larger than the part', () => {
		expect(frame({ top: 100, left: 50, width: 200, height: 40 }, desktop)).toEqual({
			top: 100 - PADDING,
			left: 50 - PADDING,
			width: 200 + 2 * PADDING,
			height: 40 + 2 * PADDING
		});
	});

	it('ends at the edge of the screen', () => {
		expect(frame({ top: 0, left: 0, width: 390, height: 2000 }, phone)).toEqual({
			top: 0,
			left: 0,
			width: 390,
			height: 780
		});
	});

	it('has no size for a part that was scrolled away', () => {
		expect(frame({ top: -500, left: 0, width: 300, height: 100 }, phone).height).toBe(0);
	});
});

describe('inView', () => {
	it('wants the whole part on the screen, clear of the bars', () => {
		expect(inView({ top: 100, left: 0, width: 300, height: 100 }, phone, 72)).toBe(true);
		expect(inView({ top: 40, left: 0, width: 300, height: 100 }, phone, 72)).toBe(false);
		expect(inView({ top: 700, left: 0, width: 300, height: 100 }, phone)).toBe(false);
	});
});
