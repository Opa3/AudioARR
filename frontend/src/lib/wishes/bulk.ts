/**
 * Several wishes at once on the wishes page: which wishes each action fits, and the causes
 * "Eingriff nötig" can be narrowed to. The server decides again for every wish; this only keeps
 * the buttons honest about how many wishes they will touch.
 */
import type { BulkResult, Wish, WishCause } from '#lib/api/wishes.ts';
import { wishTitle } from '#lib/api/wishes.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

export const wishCauseNames: readonly WishCause[] = ['import', 'download', 'failed'];

export const wishCauseLabel: Record<WishCause, MessageKey> = {
	import: 'wishes.cause.import',
	download: 'wishes.cause.download',
	failed: 'wishes.cause.failed'
};

export function wishCauseFrom(value: string | null): WishCause | null {
	return wishCauseNames.find((name) => name === value) ?? null;
}

/** It waits for approval: approve or turn it down. */
export function awaitsApproval(wish: Wish): boolean {
	return wish.actions.includes('approve');
}

/**
 * "Erneut versuchen" may fit: a failed or cancelled book wish, or one that waits for a decision
 * about its import. Whether the import can simply run again is the server's call.
 */
export function retryable(wish: Wish): boolean {
	return (
		wish.actions.includes('retry') ||
		(wish.status === 'needs_attention' && wish.actions.includes('decide'))
	);
}

/**
 * "Abbrechen" fits: an open wish. Not one that waits for approval (approve or turn it down, so
 * that the person is told) and not a failed one, which is not open any more.
 */
export function cancellable(wish: Wish): boolean {
	return (
		wish.actions.includes('cancel') &&
		wish.status !== 'awaiting_approval' &&
		wish.status !== 'failed'
	);
}

/** A wish a person can mark for one of the actions. */
export function selectable(wish: Wish): boolean {
	return awaitsApproval(wish) || retryable(wish) || cancellable(wish);
}

/** The ids of the chosen wishes that `fits`. */
export function idsThatFit(
	wishes: readonly Wish[],
	chosen: readonly number[],
	fits: (wish: Wish) => boolean
): number[] {
	return wishes.filter((wish) => chosen.includes(wish.id) && fits(wish)).map((wish) => wish.id);
}

/** What went wrong with each wish that did not work, one line each: "Title: reason". */
export function failureLines(result: BulkResult, wishes: readonly Wish[]): string[] {
	return result.failed.map((failure) => {
		const wish = wishes.find((item) => item.id === failure.wish_id);
		return `${wish ? wishTitle(wish) : `#${failure.wish_id}`}: ${failure.message}`;
	});
}
