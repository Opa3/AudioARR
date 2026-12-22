import { describe, expect, it } from 'vitest';
import {
	cornerOn,
	DEPARTURE_MS,
	freshDeparture,
	intoBookFrames,
	landingFrame,
	placed,
	placeOn,
	RETARGET_MIN_MS,
	sameRect,
	settled,
	TAB_SIZE,
	timeLeft,
	toTabFrames,
	type Rect
} from './flight.ts';

/** A cover tile in a row of Entdecken. */
const tile: Rect = { x: 16, y: 300, width: 100, height: 100 };
/** The big cover of the sheet: 188 px, centred, under the handle. */
const big: Rect = { x: 94, y: 80, width: 188, height: 188 };

describe('settled', () => {
	it('takes away the translations of the moving layers around a box', () => {
		expect(settled(big, [{ x: 0, y: 700 }])).toEqual({ ...big, y: 80 - 700 });
		expect(
			settled(big, [
				{ x: 0, y: 12 },
				{ x: 4, y: 6 }
			])
		).toEqual({ ...big, x: 90, y: 62 });
	});

	it('leaves a box that nothing moves where it is', () => {
		expect(settled(big, [])).toEqual(big);
	});
});

describe('sameRect', () => {
	it('sees boxes a pixel apart as the same', () => {
		expect(sameRect(big, { ...big, x: big.x + 0.6, height: big.height + 1 })).toBe(true);
	});

	it('sees a box that moved or grew as another', () => {
		expect(sameRect(big, { ...big, y: big.y + 2 })).toBe(false);
		expect(sameRect(big, { ...big, width: big.width + 3 })).toBe(false);
		expect(sameRect(big, { ...big, y: big.y + 2 }, 2)).toBe(true);
	});
});

describe('placeOn', () => {
	it('moves and scales a box onto another from its top left corner', () => {
		expect(placeOn(tile, big)).toBe('translate(78px, -220px) scale(1.88, 1.88)');
	});

	it('leaves a box on its own place as it is', () => {
		expect(placeOn(tile, tile)).toBe('translate(0px, 0px) scale(1, 1)');
	});

	it('does not divide by an empty box', () => {
		expect(placeOn({ x: 0, y: 0, width: 0, height: 0 }, big)).toBe(
			'translate(94px, 80px) scale(1, 1)'
		);
	});
});

describe('placed', () => {
	it('is where the transform of placeOn puts the box', () => {
		expect(placed(tile, { scaleX: 1.88, scaleY: 1.88, x: 78, y: -220 })).toEqual({
			x: 94,
			y: 80,
			width: 188,
			height: 188
		});
	});
});

describe('cornerOn', () => {
	it('sets the corner smaller by the scale, so that it shows as wanted', () => {
		expect(cornerOn(tile, tile, 6)).toBe('6px / 6px');
		expect(cornerOn(tile, { ...big, height: 94 }, 10)).toBe(`${10 / 1.88}px / ${10 / 0.94}px`);
	});
});

describe('intoBookFrames', () => {
	it('starts on the tapped cover with its corner and ends on the big cover with its own', () => {
		expect(intoBookFrames(tile, big, { from: 6, to: 10 })).toEqual([
			{ transform: 'translate(0px, 0px) scale(1, 1)', borderRadius: '6px / 6px' },
			{
				transform: 'translate(78px, -220px) scale(1.88, 1.88)',
				borderRadius: `${10 / 1.88}px / ${10 / 1.88}px`
			}
		]);
	});

	it('ends on the frame a new landing place gets', () => {
		expect(intoBookFrames(tile, big, { from: 6, to: 10 })[1]).toEqual(landingFrame(tile, big, 10));
	});
});

describe('freshDeparture', () => {
	it('keeps a tap for a second', () => {
		expect(freshDeparture(1000, 1000)).toBe(true);
		expect(freshDeparture(1000, 1000 + DEPARTURE_MS)).toBe(true);
	});

	it('forgets an older tap and one from another clock', () => {
		expect(freshDeparture(1000, 1001 + DEPARTURE_MS)).toBe(false);
		expect(freshDeparture(1000, 999)).toBe(false);
	});
});

describe('timeLeft', () => {
	it('goes on for what is left of the flight', () => {
		expect(timeLeft(460, 160)).toBe(300);
	});

	it('takes a moment at least, also after the end', () => {
		expect(timeLeft(460, 420)).toBe(RETARGET_MIN_MS);
		expect(timeLeft(460, 900)).toBe(RETARGET_MIN_MS);
	});
});

describe('toTabFrames', () => {
	/** The big cover of the sheet as it closes, and the icon of the tab in the bar at the bottom. */
	const cover: Rect = { x: 101, y: 71, width: 188, height: 188 };
	const icon: Rect = { x: 184, y: 790, width: 22, height: 22 };

	it('arcs: across faster than down, at half the size at 55 % of the time', () => {
		// The middle of the icon less half the end size: 195 - 14 - 101, 801 - 14 - 71.
		expect(toTabFrames(cover, icon)).toEqual([
			{ transform: 'translate(0px, 0px) scale(1)', opacity: 1 },
			{
				transform: `translate(${80 * 0.55}px, ${716 * 0.35}px) scale(0.45)`,
				opacity: 1,
				offset: 0.55
			},
			{ transform: `translate(80px, 716px) scale(${TAB_SIZE / 188})`, opacity: 0.2 }
		]);
	});

	it('ends 28 px wide on the middle of the icon', () => {
		// The copy lies at the cover with its origin at the top left: where its last frame puts it.
		const last = String(toTabFrames(cover, icon)[2].transform);
		const found = /^translate\((-?[\d.]+)px, (-?[\d.]+)px\) scale\(([\d.e-]+)\)$/.exec(last);
		expect(found).not.toBeNull();
		const [x, y, scale] = (found ?? []).slice(1).map(Number) as [number, number, number];
		expect(cover.width * scale).toBeCloseTo(TAB_SIZE);
		expect(cover.x + x + (cover.width * scale) / 2).toBeCloseTo(icon.x + icon.width / 2);
		expect(cover.y + y + (cover.height * scale) / 2).toBeCloseTo(icon.y + icon.height / 2);
	});

	it('flies left to the entry in the side bar from 900px, with another end size', () => {
		const page: Rect = { x: 304, y: 260, width: 282, height: 282 };
		const entry: Rect = { x: 20, y: 120, width: 22, height: 22 };
		expect(toTabFrames(page, entry, 20)[2]).toEqual({
			transform: `translate(-283px, -139px) scale(${20 / 282})`,
			opacity: 0.2
		});
	});

	it('does not divide by an empty box', () => {
		expect(toTabFrames({ x: 0, y: 0, width: 0, height: 0 }, icon)[2].transform).toBe(
			'translate(181px, 787px) scale(1)'
		);
	});
});
