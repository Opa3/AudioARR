import { markMineSeen, ownWishSummary } from '#lib/api/wishes.ts';
import { badgeCount } from './badge.ts';

/**
 * The number on "Meine Hörbücher": questions that wait for the person plus what arrived since
 * they last looked there (`badgeCount`). The frame keeps it current by the live events; an
 * answer to a question and a look at "Meine Hörbücher" ask again at once.
 */
export const badge = $state({ count: 0 });

/** Only the newest answer counts, should two cross. */
let asked = 0;

export async function refreshBadge(): Promise<void> {
	const ask = ++asked;
	try {
		const summary = await ownWishSummary();
		if (ask === asked) badge.count = badgeCount(summary);
	} catch {
		// No number is fine; "Meine Hörbücher" shows everything anyway.
	}
}

/** "Meine Hörbücher" shows: what arrived until now is seen, the number follows. */
export async function seeMine(): Promise<void> {
	try {
		await markMineSeen();
	} catch {
		// Seen next time.
	}
	await refreshBadge();
}

/** After logging out: no number of someone else. */
export function forgetBadge(): void {
	asked++;
	badge.count = 0;
}
