import type { UserInfo } from '#lib/api/auth.ts';
import { hasSeen, markSeen, whenSettled } from '#lib/account/account.svelte.ts';
import { untrack } from 'svelte';
import { seenKey, stepsFor, type TourName, type TourStep } from './steps.ts';

type Who = UserInfo | null | undefined;

interface Running {
	name: TourName;
	user: Who;
	steps: TourStep[];
	index: number;
}

let running = $state.raw<Running | null>(null);

/** Offered since the page was loaded. Keeps a tour from coming back at once where nothing can
 * remember that it was seen (private mode, no account). */
const offered: Record<string, true> = {};

/** The tour that is showing, if any. One at a time; `Tour.svelte` in the root layout draws it. */
export const tour = {
	get running(): Running | null {
		return running;
	},

	get step(): TourStep | null {
		return running ? (running.steps[running.index] ?? null) : null;
	},

	/** Start from the beginning, also for someone who has seen it. */
	start(name: TourName, user: Who): void {
		const steps = stepsFor(name, user);
		if (steps.length > 0) running = { name, user, steps, index: 0 };
	},

	/**
	 * Start the tour for someone who has not seen it: not at their account, and not in this
	 * browser. It waits for the account to say so.
	 */
	offer(name: TourName, user: Who): void {
		const key = seenKey(name, user);
		if (offered[key] || untrack(() => running) !== null) return;
		offered[key] = true;
		if (hasSeen('tour_admin', user)) return;
		void whenSettled(user).then(() => {
			if (!hasSeen('tour_admin', user) && running === null) tour.start(name, user);
		});
	},

	next(): void {
		if (!running) return;
		if (running.index >= running.steps.length - 1) tour.end();
		else running = { ...running, index: running.index + 1 };
	},

	back(): void {
		if (running && running.index > 0) running = { ...running, index: running.index - 1 };
	},

	/** Finished or skipped: either way it does not offer itself again. */
	end(): void {
		if (!running) return;
		markSeen('tour_admin', running.user);
		running = null;
	}
};
