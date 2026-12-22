import type { MessageKey, Params } from '#lib/i18n/translate.ts';
import { STEPS, type Standing } from '#lib/portal/state.ts';
import { openStanding } from './actions.ts';

/*
 * The four steps of every request on the book (portal prototype, "Journey"): "Du fragst an",
 * "Ein Admin gibt frei", "AudioARR besorgt es", "Du hörst es", each with a line under it. Before
 * a request they say what will happen, after it how far it is.
 */

export type JourneyStepState = 'done' | 'now' | 'todo';

export interface JourneyStep {
	/** The name of the step ("Du fragst an", ...). */
	title: MessageKey;
	/** The line under it. */
	text: MessageKey;
	state: JourneyStepState;
	/** The step waits for the person (a question to them): it shows in amber. */
	needs: boolean;
	/** Hidden words after the name for screen readers: "erledigt" or "jetzt". */
	suffix: MessageKey | null;
}

export interface Journey {
	/** "So geht es weiter", "So weit ist es", or "Wir brauchen deine Antwort". */
	heading: MessageKey;
	steps: JourneyStep[];
	/** The step it is at, from 0; -1 before a request. */
	current: number;
}

const TEXTS: readonly MessageKey[] = [
	'portal.journey.ask',
	'portal.journey.approve',
	'portal.journey.fetch',
	'portal.journey.listen'
];

const SUFFIX: Record<JourneyStepState, MessageKey | null> = {
	done: 'portal.step.done',
	now: 'portal.step.now',
	todo: null
};

/** Step 2, "Ein Admin gibt frei". */
const APPROVE = 1;
/** Step 3, "AudioARR besorgt es": where a question to the person waits. */
const FETCH = 2;

/**
 * The steps for a book that stands where `standing` says (null: not requested yet).
 * `approval`: new requests of the person wait for an admin (`Me.requires_approval`). Without
 * it, step 2 is done from the start, unless the request does stand at step 2 after all: what
 * the request says wins.
 *
 * A question to the person waits at step 3, in amber, whatever the request's status
 * (prototype): "AudioARR hat eine Frage an dich. Antworte oben, dann geht es weiter." The
 * earlier steps keep their state: step 2 of a request that still waits for approval (an admin
 * asks instead of turning it down) still looks like where the request stands, never like a step
 * not reached before the current one. The current step is step 3 alone (`current`, the one
 * `aria-current` and "jetzt" go to).
 */
export function journey(standing: Standing | null, { approval }: { approval: boolean }): Journey {
	const open = openStanding(standing);
	const at = open?.step ?? -1;
	const question = open?.state === 'question';
	const current = question ? FETCH : at;
	const skipApproval = !approval && at !== APPROVE;
	const steps = STEPS.map((title, index): JourneyStep => {
		let state: JourneyStepState = index < current ? 'done' : index === current ? 'now' : 'todo';
		let text = TEXTS[index];
		// Still waiting for approval while the question waits: drawn as where it stands.
		const waiting = question && index === APPROVE && at === APPROVE;
		if (waiting) state = 'now';
		if (index === APPROVE && skipApproval) {
			state = 'done';
			text = 'portal.journey.noApproval';
		}
		if (question && index === FETCH) text = 'portal.journey.fetchQuestion';
		return {
			title,
			text,
			state,
			needs: question && index === FETCH,
			suffix: waiting ? null : SUFFIX[state]
		};
	});
	const heading: MessageKey =
		open === null ? 'portal.journey.before' : question ? 'portal.journey.question' : 'portal.steps';
	return { heading, steps, current };
}

/**
 * The rails that became paper from `before` to `after` (the rail after a step shows once that
 * step is done), by the index of the step they start at: after "Anfragen" the rail from "Du
 * fragst an" to the next step grows. None between journeys of different steps.
 */
export function grownRails(before: Journey, after: Journey): number[] {
	if (before.steps.length !== after.steps.length) return [];
	const rails: number[] = [];
	for (let index = 0; index < after.steps.length - 1; index++) {
		if (before.steps[index].state !== 'done' && after.steps[index].state === 'done') {
			rails.push(index);
		}
	}
	return rails;
}

/** A request in the list "Unterwegs": "Schritt {n} von 4: {Text}" and its four-part bar. */
export interface WayLine {
	/** The step it is at, 1 to 4. */
	step: number;
	/** What it is doing there, in the words of its state. */
	text: MessageKey;
	params: Params;
	/** The four parts of the bar: done, the current one, still to come. */
	parts: JourneyStepState[];
}

/**
 * The line of an open request in "Meine Hörbücher", from the same four steps as its book: the
 * state word ("Wartet auf Freigabe", "Wird besorgt", "Erscheint am …"), and for a request not
 * found yet that the search goes on every day.
 */
export function wayLine(standing: Standing, { approval }: { approval: boolean }): WayLine {
	const found = journey(standing, { approval });
	return {
		step: found.current + 1,
		text: standing.state === 'not_found' ? 'portal.mine.notFound' : standing.word,
		params: standing.params,
		parts: found.steps.map((step) => step.state)
	};
}
