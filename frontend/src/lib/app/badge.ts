import type { OwnWishSummary } from '#lib/api/wishes.ts';

/**
 * The number on "Meine Hörbücher" (prototype-spec §3.5): questions that wait for the person's
 * answer plus what arrived since they last looked there (`markMineSeen`). Open requests,
 * waiting ones and bookmarks do not count. 0 hides the badge.
 */
export function badgeCount(summary: Pick<OwnWishSummary, 'questions' | 'fresh'> | null): number {
	if (!summary) return 0;
	return Math.max(0, summary.questions) + Math.max(0, summary.fresh);
}
