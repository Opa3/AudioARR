import { describe, expect, it } from 'vitest';
import { CLOSE_DISTANCE, endSwipe, moveSwipe, startSwipe, takeSwipe, type Swipe } from './swipe.ts';

const touch = { touches: 1, y: 300, scrollTop: 0, at: 1000 };

describe('startSwipe', () => {
	it('starts with one finger on a sheet at its top', () => {
		expect(startSwipe(touch)).toEqual({ y: 300, at: 1000, dy: 0, from: 0 });
	});

	it('leaves a sheet that is scrolled down to its scroll', () => {
		expect(startSwipe({ ...touch, scrollTop: 1 })).toBeNull();
	});

	it('leaves two fingers alone', () => {
		expect(startSwipe({ ...touch, touches: 2 })).toBeNull();
	});
});

describe('moveSwipe', () => {
	const started = startSwipe(touch) as Swipe;

	it('follows the finger down', () => {
		expect(moveSwipe(started, { touches: 1, y: 370 })).toEqual({
			y: 300,
			at: 1000,
			dy: 70,
			from: 0
		});
	});

	it('ends when the finger goes up first: the sheet scrolls', () => {
		expect(moveSwipe(started, { touches: 1, y: 290 })).toBeNull();
		expect(moveSwipe(started, { touches: 1, y: 300 })).toBeNull();
	});

	it('stays at the top when the finger comes back up after going down', () => {
		const down = moveSwipe(started, { touches: 1, y: 340 }) as Swipe;
		expect(moveSwipe(down, { touches: 1, y: 280 })).toEqual({ ...started, dy: 0 });
	});

	it('ends when a second finger comes', () => {
		const down = moveSwipe(started, { touches: 1, y: 340 }) as Swipe;
		expect(moveSwipe(down, { touches: 2, y: 360 })).toBeNull();
	});
});

describe('takeSwipe', () => {
	const started = startSwipe(touch) as Swipe;

	it('takes the sheet where it stands while it still comes up', () => {
		const taken = takeSwipe(started, { y: 310, from: 240 });
		expect(taken).toEqual({ y: 310, at: 1000, dy: 240, from: 240 });
		// From there it follows the finger, down and up, never above its place.
		expect(moveSwipe(taken, { touches: 1, y: 340 })?.dy).toBe(270);
		expect(moveSwipe(taken, { touches: 1, y: 200 })?.dy).toBe(130);
		expect(moveSwipe(taken, { touches: 1, y: 0 })?.dy).toBe(0);
	});

	it('never takes it above its place', () => {
		expect(takeSwipe(started, { y: 310, from: -0.4 }).from).toBe(0);
	});

	it('scrolls again once the finger brought it to its place and goes on up', () => {
		const taken = takeSwipe(started, { y: 310, from: 40 });
		const top = moveSwipe(taken, { touches: 1, y: 260 }) as Swipe;
		expect(top.dy).toBe(0);
		expect(moveSwipe(top, { touches: 1, y: 250 })).toBeNull();
	});

	it('decides on the way the finger moved it, not on where it was taken', () => {
		const taken = takeSwipe(started, { y: 310, from: 240 });
		// Held where it was taken, slowly: it springs back to its place.
		expect(endSwipe(moveSwipe(taken, { touches: 1, y: 320 }) as Swipe, 3000)).toBe('back');
		// Pushed up a little: back as well.
		expect(endSwipe(moveSwipe(taken, { touches: 1, y: 290 }) as Swipe, 1100)).toBe('back');
		// Pulled down more than 100 px: closed.
		expect(endSwipe(moveSwipe(taken, { touches: 1, y: 420 }) as Swipe, 3000)).toBe('close');
		// Flicked down: closed.
		expect(endSwipe(moveSwipe(taken, { touches: 1, y: 380 }) as Swipe, 1100)).toBe('close');
	});
});

describe('endSwipe', () => {
	const at = (dy: number): Swipe => ({ y: 300, at: 1000, dy, from: 0 });

	it('closes past 100 px, however slowly', () => {
		expect(endSwipe(at(CLOSE_DISTANCE + 1), 3000)).toBe('close');
		expect(endSwipe(at(CLOSE_DISTANCE), 3000)).toBe('back');
	});

	it('closes a short flick faster than 0.6 px/ms', () => {
		// 70 px in 100 ms: 0.7 px/ms.
		expect(endSwipe(at(70), 1100)).toBe('close');
		// 70 px in 680 ms, as the prototype's slow drag: it springs back.
		expect(endSwipe(at(70), 1680)).toBe('back');
	});

	it('does nothing when the sheet never moved', () => {
		expect(endSwipe(at(0), 1050)).toBe('none');
	});

	it('takes a move without time as fast', () => {
		expect(endSwipe(at(10), 1000)).toBe('close');
	});
});
