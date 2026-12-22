import { describe, expect, it } from 'vitest';
import {
	CARD_MS,
	SUMMARY_MS,
	act,
	acceptsTaps,
	closeClock,
	fill,
	hintOf,
	hold,
	inputKind,
	overflowed,
	pauseShown,
	paused,
	retell,
	running,
	startClock,
	step,
	storyKey,
	tick,
	togglePause,
	waitOf,
	zoneStep,
	type CardTiming,
	type StoryClock
} from './timing.ts';

const PLAIN: CardTiming = { summary: false, asks: false };
const ASKS: CardTiming = { summary: false, asks: true };
const SUMMARY: CardTiming = { summary: true, asks: false };

/** Three cards and the summary; the second asks. */
const CARDS: CardTiming[] = [PLAIN, ASKS, PLAIN, SUMMARY];
const next = (index: number): CardTiming => CARDS[index];

function open(index = 0, reduced = false, now = 0): StoryClock {
	return startClock({ count: CARDS.length, index, card: CARDS[index], reduced, now });
}

describe('the time of a card', () => {
	it('runs from the opening and fills the bar in five seconds', () => {
		const clock = open();
		expect(running(clock)).toBe(true);
		expect(clock.arrival).toBe('open');
		expect(fill(clock, 0)).toBe(0);
		expect(fill(clock, CARD_MS / 2)).toBe(0.5);
		expect(fill(clock, CARD_MS * 3)).toBe(1);
	});

	it('goes on to the next card by itself, without the rise', () => {
		const clock = open(0, false, 100);
		expect(tick(clock, 100 + CARD_MS - 1, next)).toBe(clock);
		const later = tick(clock, 100 + CARD_MS, next);
		expect(later.index).toBe(1);
		expect(later.arrival).toBe('auto');
		expect(later.shownAt).toBe(100 + CARD_MS);
	});

	it('keeps the summary full and never closes it', () => {
		const clock = open(3);
		expect(running(clock)).toBe(true);
		expect(fill(clock, SUMMARY_MS / 2)).toBe(0.5);
		const full = tick(clock, SUMMARY_MS, next);
		expect(full.index).toBe(3);
		expect(full.closed).toBe(false);
		expect(running(full)).toBe(false);
		expect(fill(full, SUMMARY_MS * 2)).toBe(1);
		expect(tick(full, SUMMARY_MS * 2, next)).toBe(full);
	});

	it('shows no pause button on the summary, though its time runs', () => {
		const clock = open(3);
		expect(running(clock)).toBe(true);
		expect(waitOf(clock)).toBeNull();
		expect(pauseShown(clock)).toBe(false);
		expect(pauseShown(open())).toBe(true);
	});

	it('comes to the summary by itself after the last card', () => {
		const last = open(2, false, 0);
		const summary = tick(last, CARD_MS, next);
		expect(summary.index).toBe(3);
		expect(summary.arrival).toBe('auto');
		expect(summary.card).toEqual(SUMMARY);
	});

	it('opens at the circle tapped, within the cards', () => {
		expect(open(2).index).toBe(2);
		expect(startClock({ count: 4, index: 9, card: SUMMARY, reduced: false, now: 0 }).index).toBe(3);
		expect(startClock({ count: 4, index: -1, card: PLAIN, reduced: false, now: 0 }).index).toBe(0);
	});
});

describe('a card that waits', () => {
	it('waits for an answer: the bar full, no pause button, no step by itself', () => {
		const clock = open(1);
		expect(waitOf(clock)).toBe('asks');
		expect(running(clock)).toBe(false);
		expect(fill(clock, 0)).toBe(1);
		expect(pauseShown(clock)).toBe(false);
		expect(tick(clock, CARD_MS * 10, next)).toBe(clock);
	});

	it('waits once the person acted on it, and starts afresh when shown again', () => {
		const acted = act(open(), 1000);
		expect(waitOf(acted)).toBe('acted');
		expect(running(acted)).toBe(false);
		expect(fill(acted, 1000)).toBe(1);
		expect(act(acted, 2000)).toBe(acted);
		const again = step(step(acted, 1, 3000, next), -1, 3500, next);
		expect(again.index).toBe(0);
		expect(waitOf(again)).toBeNull();
		expect(fill(again, 3500)).toBe(0);
	});

	it('waits on every card under reduced motion, the summary too', () => {
		for (const index of [0, 1, 2, 3]) {
			const clock = open(index, true);
			expect(waitOf(clock)).not.toBeNull();
			expect(running(clock)).toBe(false);
		}
		expect(waitOf(open(0, true))).toBe('reduced');
		expect(waitOf(open(1, true))).toBe('asks');
	});

	it('waits when its content does not fit, but never the summary', () => {
		const clock = overflowed(open(), true, 2000);
		expect(waitOf(clock)).toBe('overflow');
		expect(fill(clock, 9000)).toBe(1);
		const fits = overflowed(clock, false, 3000);
		expect(waitOf(fits)).toBeNull();
		expect(fill(fits, 3000)).toBeCloseTo(2000 / CARD_MS);
		const summary = open(3);
		expect(overflowed(summary, true, 0)).toBe(summary);
	});

	it('asks again after "Antwort ändern", and goes on with its time after an answer', () => {
		const asking = open(1);
		const answered = act(retell(asking, PLAIN, 500), 500);
		expect(answered.card.asks).toBe(false);
		expect(waitOf(answered)).toBe('acted');
		const again = retell(answered, ASKS, 900);
		expect(waitOf(again)).toBe('asks');
		expect(retell(again, ASKS, 1000)).toBe(again);
	});
});

describe('pausing', () => {
	it('stops the time with the pause button and goes on where it stood', () => {
		const clock = open();
		const stopped = togglePause(clock, 2000);
		expect(paused(stopped)).toBe(true);
		expect(running(stopped)).toBe(false);
		expect(pauseShown(stopped)).toBe(true);
		expect(fill(stopped, 4000)).toBeCloseTo(0.4);
		const going = togglePause(stopped, 4000);
		expect(paused(going)).toBe(false);
		expect(fill(going, 5000)).toBeCloseTo(0.6);
		expect(tick(going, 4000 + 3000, next).index).toBe(1);
	});

	it('holds while any reason lasts: a finger, the mouse over the buttons, the focus in them', () => {
		let clock = hold(open(), 'press', true, 1000);
		clock = hold(clock, 'hover', true, 1500);
		expect(hold(clock, 'hover', true, 1600)).toBe(clock);
		clock = hold(clock, 'press', false, 3000);
		expect(paused(clock)).toBe(true);
		expect(fill(clock, 3000)).toBeCloseTo(0.2);
		clock = hold(clock, 'hover', false, 4000);
		expect(running(clock)).toBe(true);
		expect(fill(clock, 4000)).toBeCloseTo(0.2);
	});

	it('ignores the pause button while the card waits', () => {
		const clock = open(1);
		expect(togglePause(clock, 100)).toBe(clock);
	});

	it('clears every hold on the next card', () => {
		const clock = hold(togglePause(open(), 100), 'focus', true, 200);
		const moved = step(clock, 1, 300, next);
		expect(moved.holds).toEqual([]);
		const third = step(moved, 1, 400, next);
		expect(running(third)).toBe(true);
	});
});

describe('steps of the person', () => {
	it('go forward and back with the rise, from the start of the card', () => {
		const forward = step(open(), 1, 1000, next);
		expect(forward.index).toBe(1);
		expect(forward.arrival).toBe('user');
		const back = step(forward, -1, 1200, next);
		expect(back.index).toBe(0);
		expect(fill(back, 1200)).toBe(0);
	});

	it('show the first card again before it, and close past the summary', () => {
		const first = step(open(), -1, 1000, next);
		expect(first.index).toBe(0);
		expect(first.shownAt).toBe(1000);
		const closed = step(open(3), 1, 1000, next);
		expect(closed.closed).toBe(true);
		expect(running(closed)).toBe(false);
		expect(pauseShown(closed)).toBe(false);
		expect(step(closed, 1, 1100, next)).toBe(closed);
		expect(hold(closed, 'hover', true, 1100)).toBe(closed);
	});

	it('stop the time for good when closed', () => {
		const closed = closeClock(open(), 1000);
		expect(closed.closed).toBe(true);
		expect(running(closed)).toBe(false);
		expect(closeClock(closed, 2000)).toBe(closed);
		expect(tick(closed, 9000, next)).toBe(closed);
	});

	it('leave the buttons of a new card deaf for a moment', () => {
		const clock = step(open(), 1, 1000, next);
		expect(acceptsTaps(clock, 1399)).toBe(false);
		expect(acceptsTaps(clock, 1400)).toBe(true);
	});

	it('go back on the left 30 % of the card, else forward', () => {
		expect(zoneStep(0, 400)).toBe(-1);
		expect(zoneStep(119, 400)).toBe(-1);
		expect(zoneStep(120, 400)).toBe(1);
		expect(zoneStep(399, 400)).toBe(1);
	});
});

describe('the keys of the story', () => {
	it('close with Esc and step with the arrows, also on a button', () => {
		expect(storyKey({ key: 'Escape', repeat: false, target: 'control' })).toBe('close');
		expect(storyKey({ key: 'ArrowRight', repeat: false, target: 'control' })).toBe('next');
		expect(storyKey({ key: 'ArrowLeft', repeat: false, target: 'other' })).toBe('back');
	});

	it('do not repeat a held arrow', () => {
		expect(storyKey({ key: 'ArrowRight', repeat: true, target: 'other' })).toBeNull();
		expect(storyKey({ key: 'Escape', repeat: true, target: 'other' })).toBe('close');
	});

	it('leave Enter and Space to a focused button or link', () => {
		expect(storyKey({ key: 'Enter', repeat: false, target: 'other' })).toBe('next');
		expect(storyKey({ key: ' ', repeat: false, target: 'other' })).toBe('pause');
		expect(storyKey({ key: 'K', repeat: false, target: 'other' })).toBe('pause');
		expect(storyKey({ key: 'Enter', repeat: false, target: 'control' })).toBeNull();
		expect(storyKey({ key: ' ', repeat: false, target: 'control' })).toBeNull();
	});

	it('leave a key with Alt, Ctrl or Meta to the browser', () => {
		for (const key of ['Escape', 'ArrowLeft', 'ArrowRight', 'Enter', ' ', 'k']) {
			expect(storyKey({ key, repeat: false, target: 'other', modified: true })).toBeNull();
		}
		expect(storyKey({ key: 'ArrowLeft', repeat: false, target: 'other', modified: false })).toBe(
			'back'
		);
	});

	it('leave every key to the answer field', () => {
		for (const key of ['Escape', 'ArrowLeft', 'ArrowRight', 'Enter', ' ', 'k']) {
			expect(storyKey({ key, repeat: false, target: 'field' })).toBeNull();
		}
	});
});

describe('the hint of a card that waits', () => {
	it('fits the way the person points', () => {
		expect(inputKind({ fine: false, wide: false })).toBe('touch');
		expect(inputKind({ fine: false, wide: true })).toBe('touch');
		expect(inputKind({ fine: true, wide: false })).toBe('mouse');
		expect(inputKind({ fine: true, wide: true })).toBe('arrows');
	});

	it('says "Antworte oder …" on a card that asks, else how to go on', () => {
		expect(hintOf(open(1), 'touch')).toBe('recap.hint.askTouch');
		expect(hintOf(open(1), 'arrows')).toBe('recap.hint.askArrows');
		expect(hintOf(act(open(), 0), 'mouse')).toBe('recap.hint.mouse');
		expect(hintOf(open(0, true), 'arrows')).toBe('recap.hint.arrows');
		expect(hintOf(overflowed(open(), true, 0), 'touch')).toBe('recap.hint.touch');
	});

	it('is missing while the time runs and on the summary', () => {
		expect(hintOf(open(), 'touch')).toBeNull();
		expect(hintOf(open(3, true), 'touch')).toBeNull();
	});
});
