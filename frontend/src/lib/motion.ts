import { prefersReducedMotion } from 'svelte/motion';

/*
 * Motion in the request app only answers what a person does, and stays away when they asked
 * their device for less motion (docs/oberflaeche.md#bewegung). CSS transitions and
 * animations stop by a rule in layout.css; scripts take their durations from here.
 */

/** How long a movement takes: `ms`, or nothing under reduced motion. */
export function duration(ms: number, reduce: boolean = prefersReducedMotion.current): number {
	return reduce ? 0 : ms;
}

/** Whether the person asked for less motion, read now: at the moment a movement would start. */
export function reducedMotion(): boolean {
	return prefersReducedMotion.current;
}

/** For `scrollTo` and `scrollBy`: glide, or jump under reduced motion. */
export function scrollBehavior(reduce: boolean = prefersReducedMotion.current): ScrollBehavior {
	return reduce ? 'auto' : 'smooth';
}

/**
 * The easing of CSS `cubic-bezier(x1, y1, x2, y2)` as a function of the time (0 to 1), for
 * Svelte transitions, which take a function rather than the CSS words.
 */
export function cubicBezier(x1: number, y1: number, x2: number, y2: number): (t: number) => number {
	// The curve as polynomials of its own parameter s; x is the time, y the progress.
	const cx = 3 * x1;
	const bx = 3 * (x2 - x1) - cx;
	const ax = 1 - cx - bx;
	const cy = 3 * y1;
	const by = 3 * (y2 - y1) - cy;
	const ay = 1 - cy - by;
	const x = (s: number) => ((ax * s + bx) * s + cx) * s;
	const y = (s: number) => ((ay * s + by) * s + cy) * s;
	const slope = (s: number) => (3 * ax * s + 2 * bx) * s + cx;
	return (t) => {
		if (t <= 0) return 0;
		if (t >= 1) return 1;
		// Newton's method finds the s of this time in a few steps on these gentle curves...
		let s = t;
		for (let step = 0; step < 8; step++) {
			const error = x(s) - t;
			if (Math.abs(error) < 1e-6) return y(s);
			const rise = slope(s);
			if (Math.abs(rise) < 1e-6) break;
			s -= error / rise;
		}
		// ...and halving the interval where it does not settle.
		let low = 0;
		let high = 1;
		s = t;
		while (high - low > 1e-6) {
			if (x(s) < t) low = s;
			else high = s;
			s = (low + high) / 2;
		}
		return y(s);
	};
}

/**
 * The curves of the prototype (design-system §13), as the four numbers of `cubic-bezier`:
 * **answer** (E1) for whatever answers a tap or comes in, **travel** (E2) for something going
 * from one place or colour to another, **leave** (E3) for something going away, **standard**
 * (the CSS word `ease`) for the colour changes the prototype leaves to it, and **linear** for
 * fades of the ground and the spinner.
 */
export const EASINGS = {
	answer: [0.2, 0.8, 0.2, 1],
	travel: [0.65, 0, 0.35, 1],
	leave: [0.4, 0, 1, 1],
	standard: [0.25, 0.1, 0.25, 1],
	linear: [0, 0, 1, 1]
} as const satisfies Record<string, readonly [number, number, number, number]>;

export type EasingName = keyof typeof EASINGS;

/** One movement: how long it takes, its curve, and how long it waits before it starts. */
export interface Motion {
	readonly ms: number;
	readonly easing: EasingName;
	readonly delay?: number;
}

/**
 * Every movement of the request app with the prototype's timing (prototype-spec §5.7, §6.2,
 * §16; plan of step 5). Scripts read it through `transitionOf` and `animationOf`, CSS through
 * the custom properties of `motionProperties()`, which `routes/layout.css` defines.
 */
export const MOTION = {
	/** A cover tile or the light button while pressed: `scale(.97)`. */
	press: { ms: 120, easing: 'answer' },
	/** The light button's colours under a mouse, while it can be pressed. */
	hover: { ms: 120, easing: 'standard' },
	/** The book sheet coming up from below (phones). */
	sheetIn: { ms: 440, easing: 'answer' },
	/** The book sheet going down. */
	sheetOut: { ms: 320, easing: 'leave' },
	/** A book's page coming in (desktop): opacity and 18 px. */
	pageIn: { ms: 360, easing: 'answer' },
	/** A book's page going away (desktop). */
	pageOut: { ms: 220, easing: 'leave' },
	/** The ground behind the sheet, or over the view on desktop, coming in. */
	scrimIn: { ms: 260, easing: 'linear' },
	/** That ground going away. */
	scrimOut: { ms: 240, easing: 'linear' },
	/** The tapped cover flying to the book's big cover. */
	coverIn: { ms: 460, easing: 'answer' },
	/** The sheet back to its place after a short swipe (phones). */
	swipeBack: { ms: 200, easing: 'answer' },
	/** The light button's words fading while it asks. */
	label: { ms: 140, easing: 'standard' },
	/** One turn of the spinner. */
	spin: { ms: 700, easing: 'linear' },
	/** The check of "Angefragt" drawing itself. */
	check: { ms: 360, easing: 'answer', delay: 60 },
	/** The light button's colours turning "Angefragt". */
	done: { ms: 240, easing: 'standard' },
	/** The rail to the next step of the journey growing, after the steps held a moment. */
	rail: { ms: 480, easing: 'travel', delay: 200 },
	/** A step circle's colours. */
	step: { ms: 240, easing: 'standard' },
	/** The big cover in an arc to the tab "Meine Hörbücher". */
	toTab: { ms: 720, easing: 'travel' },
	/** That tab's icon answering the landing. */
	tabPulse: { ms: 360, easing: 'answer' },
	/** The toast coming up. */
	toastIn: { ms: 360, easing: 'answer' },
	/** The toast going down. */
	toastOut: { ms: 240, easing: 'answer' },
	/** The suggestion card's content changing. */
	heroSwap: { ms: 260, easing: 'answer' },
	/** The suggestion card's colour changing. */
	heroColour: { ms: 600, easing: 'travel' },
	/** The suggestion card's dots. */
	heroDots: { ms: 240, easing: 'answer' },
	/** A recap circle's ring once its story was seen. */
	circleSeen: { ms: 240, easing: 'standard' },
	/** A fold's chevron turning. */
	chevron: { ms: 200, easing: 'answer' },
	/** The story "Seit deinem letzten Besuch" scaling in when it opens. */
	storyOpen: { ms: 320, easing: 'answer' },
	/** The story's colour between two cards. */
	storyColour: { ms: 420, easing: 'travel' },
	/** The story's content rising on a step of the person. */
	storyRise: { ms: 420, easing: 'answer' },
	/** The other card of the introduction rising in. */
	introRise: { ms: 360, easing: 'answer' },
	/** The three covers on its first card fanning out again after "Zurück". */
	introFan: { ms: 600, easing: 'answer' },
	/** Its page dots. */
	introDots: { ms: 240, easing: 'standard' },
	/** A book of the bookshelf turning its cover to the front, and another one back. */
	bookTurn: { ms: 520, easing: 'answer' }
} as const satisfies Record<string, Motion>;

export type MotionName = keyof typeof MOTION;

/** The curves as functions of the time, for Svelte transitions. */
export const easing: Record<EasingName, (t: number) => number> = {
	answer: cubicBezier(...EASINGS.answer),
	travel: cubicBezier(...EASINGS.travel),
	leave: cubicBezier(...EASINGS.leave),
	standard: cubicBezier(...EASINGS.standard),
	linear: (t) => Math.min(1, Math.max(0, t))
};

/** The curve in CSS words, for `element.animate()` and the custom properties. */
export function cssEasing(name: EasingName): string {
	if (name === 'standard') return 'ease';
	if (name === 'linear') return 'linear';
	return `cubic-bezier(${EASINGS[name].join(', ')})`;
}

function delayOf(motion: Motion): number {
	return motion.delay ?? 0;
}

/**
 * A movement of the table for a Svelte transition: duration and delay (both 0 under reduced
 * motion) and the curve as a function.
 */
export function transitionOf(
	name: MotionName,
	reduce: boolean = prefersReducedMotion.current
): { duration: number; delay: number; easing: (t: number) => number } {
	const motion: Motion = MOTION[name];
	return {
		duration: duration(motion.ms, reduce),
		delay: duration(delayOf(motion), reduce),
		easing: easing[motion.easing]
	};
}

/** The same for `element.animate()`: the curve in CSS words. */
export function animationOf(
	name: MotionName,
	reduce: boolean = prefersReducedMotion.current
): { duration: number; delay: number; easing: string } {
	const motion: Motion = MOTION[name];
	return {
		duration: duration(motion.ms, reduce),
		delay: duration(delayOf(motion), reduce),
		easing: cssEasing(motion.easing)
	};
}

function kebab(name: string): string {
	return name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
}

/**
 * The custom properties `routes/layout.css` defines for the request app: `--motion-<name>` for
 * every movement (`--motion-sheet-in: 440ms`), `--motion-<name>-delay` where it waits, and
 * `--motion-ease-<curve>` for every curve. Components write `duration-(--motion-press)`.
 */
export function motionProperties(): Record<string, string> {
	const properties: Record<string, string> = {};
	for (const [name, motion] of Object.entries(MOTION) as [MotionName, Motion][]) {
		properties[`--motion-${kebab(name)}`] = `${motion.ms}ms`;
		if (motion.delay !== undefined)
			properties[`--motion-${kebab(name)}-delay`] = `${motion.delay}ms`;
	}
	for (const name of Object.keys(EASINGS) as EasingName[]) {
		properties[`--motion-ease-${name}`] = cssEasing(name);
	}
	return properties;
}
