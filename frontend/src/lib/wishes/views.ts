/** The views of the wishes page: which statuses a tab shows, and how many wishes that are. */
import type { WishStatus } from '#lib/api/catalog.ts';
import type { WishCounts } from '#lib/api/wishes.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

/**
 * `running` is everything AudioARR works on by itself, including what it found no release
 * for yet and searches again. `attention` is what only a person gets moving again.
 */
export const wishViews = {
	all: [],
	awaiting: ['awaiting_approval'],
	running: ['pending', 'searching', 'not_found', 'downloading', 'importing', 'converting'],
	attention: ['needs_attention', 'failed'],
	fulfilled: ['fulfilled'],
	rejected: ['rejected'],
	cancelled: ['cancelled']
} as const satisfies Record<string, readonly WishStatus[]>;

export type WishView = keyof typeof wishViews;

export const wishViewNames = Object.keys(wishViews) as WishView[];

export const wishViewLabel: Record<WishView, MessageKey> = {
	all: 'wishes.view.all',
	awaiting: 'wishes.view.awaiting',
	running: 'wishes.view.running',
	attention: 'wishes.view.attention',
	fulfilled: 'wishes.view.fulfilled',
	rejected: 'wishes.view.rejected',
	cancelled: 'wishes.view.cancelled'
};

export function wishViewFrom(value: string | null): WishView | null {
	return wishViewNames.find((name) => name === value) ?? null;
}

/** How many wishes a view holds. */
export function viewCount(view: WishView, counts: WishCounts): number {
	if (view === 'all') return counts.total;
	return wishViews[view].reduce((sum, status) => sum + (counts.by_status[status] ?? 0), 0);
}
