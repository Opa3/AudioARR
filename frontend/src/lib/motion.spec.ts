import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
	animationOf,
	cssEasing,
	cubicBezier,
	duration,
	EASINGS,
	easing,
	MOTION,
	motionProperties,
	reducedMotion,
	scrollBehavior,
	transitionOf
} from './motion.ts';

describe('duration', () => {
	it('keeps the time of a movement', () => {
		expect(duration(240, false)).toBe(240);
	});

	it('drops it under reduced motion', () => {
		expect(duration(240, true)).toBe(0);
	});

	it('moves without a media query to ask, as on the server', () => {
		expect(duration(120)).toBe(120);
		expect(reducedMotion()).toBe(false);
	});
});

describe('scrollBehavior', () => {
	it('glides, or jumps under reduced motion', () => {
		expect(scrollBehavior(false)).toBe('smooth');
		expect(scrollBehavior(true)).toBe('auto');
	});
});

describe('cubicBezier', () => {
	it('starts at 0 and ends at 1', () => {
		const ease = cubicBezier(0.2, 0.8, 0.2, 1);
		expect(ease(0)).toBe(0);
		expect(ease(1)).toBe(1);
		expect(ease(-0.5)).toBe(0);
		expect(ease(1.5)).toBe(1);
	});

	it('is the straight line for a straight curve', () => {
		const linear = cubicBezier(0, 0, 1, 1);
		for (const t of [0.1, 0.25, 0.5, 0.9]) expect(linear(t)).toBeCloseTo(t, 5);
	});

	it('matches the CSS keyword ease halfway', () => {
		// cubic-bezier(.25,.1,.25,1) at 50 % of the time, as browsers compute it.
		expect(cubicBezier(0.25, 0.1, 0.25, 1)(0.5)).toBeCloseTo(0.8024, 3);
	});
});

describe('easing', () => {
	it('only ever moves forward, from 0 to 1', () => {
		for (const ease of Object.values(easing)) {
			expect(ease(0)).toBe(0);
			expect(ease(1)).toBe(1);
			let before = 0;
			for (let step = 1; step <= 100; step++) {
				const now = ease(step / 100);
				expect(now).toBeGreaterThanOrEqual(before);
				before = now;
			}
		}
	});

	it('answers fast, leaves slowly at first and travels evenly', () => {
		expect(easing.answer(0.25)).toBeGreaterThan(0.5);
		expect(easing.leave(0.25)).toBeLessThan(0.1);
		expect(easing.travel(0.5)).toBeCloseTo(0.5, 5);
		expect(easing.travel(0.2)).toBeLessThan(0.1);
		expect(easing.standard(0.5)).toBeCloseTo(0.8024, 3);
		expect(easing.linear(0.3)).toBeCloseTo(0.3, 10);
	});

	it('keeps the curves of the prototype', () => {
		expect(EASINGS).toEqual({
			answer: [0.2, 0.8, 0.2, 1],
			travel: [0.65, 0, 0.35, 1],
			leave: [0.4, 0, 1, 1],
			standard: [0.25, 0.1, 0.25, 1],
			linear: [0, 0, 1, 1]
		});
	});
});

describe('cssEasing', () => {
	it('writes each curve as CSS', () => {
		expect(cssEasing('answer')).toBe('cubic-bezier(0.2, 0.8, 0.2, 1)');
		expect(cssEasing('travel')).toBe('cubic-bezier(0.65, 0, 0.35, 1)');
		expect(cssEasing('leave')).toBe('cubic-bezier(0.4, 0, 1, 1)');
		expect(cssEasing('standard')).toBe('ease');
		expect(cssEasing('linear')).toBe('linear');
	});
});

describe('MOTION', () => {
	it('keeps the timing of the prototype', () => {
		expect(MOTION).toEqual({
			press: { ms: 120, easing: 'answer' },
			hover: { ms: 120, easing: 'standard' },
			sheetIn: { ms: 440, easing: 'answer' },
			sheetOut: { ms: 320, easing: 'leave' },
			pageIn: { ms: 360, easing: 'answer' },
			pageOut: { ms: 220, easing: 'leave' },
			scrimIn: { ms: 260, easing: 'linear' },
			scrimOut: { ms: 240, easing: 'linear' },
			coverIn: { ms: 460, easing: 'answer' },
			swipeBack: { ms: 200, easing: 'answer' },
			label: { ms: 140, easing: 'standard' },
			spin: { ms: 700, easing: 'linear' },
			check: { ms: 360, easing: 'answer', delay: 60 },
			done: { ms: 240, easing: 'standard' },
			rail: { ms: 480, easing: 'travel', delay: 200 },
			step: { ms: 240, easing: 'standard' },
			toTab: { ms: 720, easing: 'travel' },
			tabPulse: { ms: 360, easing: 'answer' },
			toastIn: { ms: 360, easing: 'answer' },
			toastOut: { ms: 240, easing: 'answer' },
			heroSwap: { ms: 260, easing: 'answer' },
			heroColour: { ms: 600, easing: 'travel' },
			heroDots: { ms: 240, easing: 'answer' },
			circleSeen: { ms: 240, easing: 'standard' },
			chevron: { ms: 200, easing: 'answer' },
			storyOpen: { ms: 320, easing: 'answer' },
			storyColour: { ms: 420, easing: 'travel' },
			storyRise: { ms: 420, easing: 'answer' },
			introRise: { ms: 360, easing: 'answer' },
			introFan: { ms: 600, easing: 'answer' },
			introDots: { ms: 240, easing: 'standard' },
			bookTurn: { ms: 520, easing: 'answer' }
		});
	});
});

describe('transitionOf', () => {
	it('gives the duration, delay and curve of a movement', () => {
		const rail = transitionOf('rail', false);
		expect(rail.duration).toBe(480);
		expect(rail.delay).toBe(200);
		expect(rail.easing).toBe(easing.travel);
		expect(transitionOf('sheetOut', false)).toMatchObject({ duration: 320, delay: 0 });
	});

	it('drops duration and delay under reduced motion and keeps the curve', () => {
		const check = transitionOf('check', true);
		expect(check).toMatchObject({ duration: 0, delay: 0 });
		expect(check.easing).toBe(easing.answer);
	});
});

describe('animationOf', () => {
	it('gives the curve as CSS for the Web Animations', () => {
		expect(animationOf('coverIn', false)).toEqual({
			duration: 460,
			delay: 0,
			easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)'
		});
		expect(animationOf('check', false)).toMatchObject({ duration: 360, delay: 60 });
	});

	it('drops duration and delay under reduced motion', () => {
		expect(animationOf('rail', true)).toEqual({
			duration: 0,
			delay: 0,
			easing: 'cubic-bezier(0.65, 0, 0.35, 1)'
		});
	});
});

describe('motionProperties', () => {
	it('names every movement, its wait and every curve', () => {
		const properties = motionProperties();
		expect(properties['--motion-press']).toBe('120ms');
		expect(properties['--motion-sheet-in']).toBe('440ms');
		expect(properties['--motion-check-delay']).toBe('60ms');
		expect(properties['--motion-rail-delay']).toBe('200ms');
		expect(properties['--motion-press-delay']).toBeUndefined();
		expect(properties['--motion-ease-answer']).toBe('cubic-bezier(0.2, 0.8, 0.2, 1)');
		expect(properties['--motion-ease-standard']).toBe('ease');
		expect(Object.keys(properties)).toHaveLength(
			Object.keys(MOTION).length + 2 + Object.keys(EASINGS).length
		);
	});

	it('is exactly what layout.css defines', () => {
		const css = readFileSync(new URL('../routes/layout.css', import.meta.url), 'utf8');
		const defined: Record<string, string> = {};
		for (const match of css.matchAll(/(--motion-[a-z-]+):\s*([^;]+);/g)) {
			expect(defined[match[1]], `${match[1]} defined twice`).toBeUndefined();
			defined[match[1]] = match[2].trim();
		}
		expect(defined).toEqual(motionProperties());
	});
});
