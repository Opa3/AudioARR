import type { ListItemState, ListSource } from '#lib/api/lists.ts';
import type { MessageKey } from '#lib/i18n/index.svelte.ts';
import type { Dot } from '#lib/portal/state.ts';
import type { Tone } from '#lib/wishes/labels.ts';

/**
 * How an entry of a list looks in the admin area (UP-20): done is green, waiting on someone is
 * yellow.
 */
export const itemStateTone: Record<ListItemState, Tone> = {
	pending: 'busy',
	unmatched: 'warn',
	requested: 'ok',
	wished: 'ok',
	watched: 'busy',
	owned: 'ok',
	skipped: 'muted',
	ignored: 'muted',
	not_allowed: 'danger',
	limit: 'warn',
	failed: 'danger'
};

/**
 * The dot of an entry in the request app, in its colours (docs/oberflaeche.md#stand-in-worten):
 * blue waits or is on its way, green only for a book that is there, amber only where the person
 * has to pick (unclear), grey for the rest. No red: what failed is retried by itself.
 */
export const itemStateDot: Record<ListItemState, Dot> = {
	pending: 'info',
	unmatched: 'warn',
	requested: 'info',
	wished: 'info',
	watched: 'info',
	owned: 'ok',
	skipped: 'faint',
	ignored: 'faint',
	not_allowed: 'faint',
	limit: 'faint',
	failed: 'faint'
};

/**
 * What became of an entry. The request app says "angefragt", never "gewünscht"
 * (docs/oberflaeche.md#stand-in-worten); the admin area keeps its words.
 */
export function stateLabel(state: ListItemState, area: 'admin' | 'app' = 'admin'): MessageKey {
	if (area === 'app' && state === 'wished') return 'portal.lists.wished';
	return `lists.state.${state}`;
}

export function sourceLabel(source: ListSource): MessageKey {
	return `lists.source.${source}`;
}

/** Entries that already have their wish or book: nothing left to decide. */
export const DONE_STATES: ReadonlySet<ListItemState> = new Set(['requested', 'wished', 'owned']);

/** Entries that can be looked up again at the next sync. */
export const RETRY_STATES: ReadonlySet<ListItemState> = new Set([
	'unmatched',
	'failed',
	'limit',
	'not_allowed',
	'skipped',
	'ignored'
]);

/** The counts worth a chip in the overview, in this order. */
export const SUMMARY_STATES: readonly ListItemState[] = [
	'requested',
	'wished',
	'watched',
	'owned',
	'unmatched',
	'pending',
	'limit',
	'not_allowed',
	'failed'
];
