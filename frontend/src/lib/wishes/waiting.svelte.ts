import { wishSummary } from '#lib/api/wishes.ts';

/**
 * Wishes that wait for an admin, for the navigation of the admin area (AP-181): waiting for
 * approval, without those whose question waits for the person who asked. `answered`: of
 * those, the ones whose question in own words the person answered.
 */
export const waiting = $state({ count: 0, answered: 0 });

export async function refreshWaiting(): Promise<void> {
	try {
		const summary = await wishSummary();
		waiting.count = summary.to_decide;
		waiting.answered = summary.answered;
	} catch {
		// No number is fine; the wishes page shows them anyway.
	}
}
