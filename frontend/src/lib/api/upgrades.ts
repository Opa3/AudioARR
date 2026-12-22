import type { BookSummary, WishRef } from './catalog';
import { apiRequest } from './client';
import type { AudioFormat } from './qualityProfiles';

/** Shapes follow backend/src/audioarr/api/v1/upgrades.py (docs/wuensche.md). */

/** Where a book below the cutoff stands. */
export type UpgradeState = 'running' | 'skipped' | 'blocked' | 'waiting' | 'checked';
export const upgradeStates: readonly UpgradeState[] = [
	'waiting',
	'running',
	'checked',
	'blocked',
	'skipped'
];

/** Why a book is below the cutoff of its profile. */
export type UpgradeReason = 'abridged' | 'format' | 'bitrate';
export const upgradeReasons: readonly UpgradeReason[] = ['abridged', 'format', 'bitrate'];

/** Why the automatic leaves a book alone. A person can still ask for an upgrade. */
export type UpgradeObstacle = 'format_unknown' | 'no_unabridged';

export interface UpgradeEntry {
	library_item_id: number;
	book: BookSummary;
	path: string;
	/** AudioARR imported the folder itself. */
	managed: boolean;
	audio_format: AudioFormat | null;
	bitrate_kbps: number | null;
	abridged: boolean | null;
	/** Most important first. */
	reasons: UpgradeReason[];
	/** The cutoff of the profile: this format or one the profile ranks higher. */
	target_format: AudioFormat | null;
	target_bitrate_kbps: number | null;
	target_unabridged: boolean;
	profile: string | null;
	state: UpgradeState;
	obstacle: UpgradeObstacle | null;
	skip: boolean;
	checked_at: string | null;
	outcome: 'wished' | 'nothing' | null;
	/** Releases of the last look that are certainly this book, better or not. */
	hits: number;
	wish: WishRef | null;
}

export interface UpgradeList {
	items: UpgradeEntry[];
	/** Entries that fit the filter. */
	total: number;
	/** All books below the cutoff per state, whatever the filter. */
	counts: Record<UpgradeState, number>;
	automatic: boolean;
	books_per_day: number;
	/** Folders looked up at the indexers in the last 24 hours. */
	checked_today: number;
	recheck_days: number;
	only_free: boolean;
}

export interface UpgradeFilter {
	state?: UpgradeState;
	reason?: UpgradeReason;
	q?: string;
	limit?: number;
	offset?: number;
}

/** Books in the library below the cutoff of their quality profile, by title. */
export function listUpgrades(filter: UpgradeFilter = {}): Promise<UpgradeList> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 100) });
	if (filter.state) params.set('state', filter.state);
	if (filter.reason) params.set('reason', filter.reason);
	if (filter.q) params.set('q', filter.q);
	if (filter.offset) params.set('offset', String(filter.offset));
	return apiRequest<UpgradeList>(`/upgrades?${params}`);
}

/** Take a folder out of the automatic upgrades, or back in. */
export function skipUpgrade(libraryItemId: number, skip: boolean): Promise<void> {
	return apiRequest<void>(`/upgrades/${libraryItemId}/skip`, { method: 'PUT', json: { skip } });
}

/** Look for better releases now, as far as the limit per day allows. */
export function scanUpgrades(): Promise<{ job_id: number }> {
	return apiRequest<{ job_id: number }>('/upgrades/scan', { method: 'POST' });
}

/** Total of books below the cutoff. */
export function upgradeTotal(counts: Record<UpgradeState, number>): number {
	return upgradeStates.reduce((sum, state) => sum + (counts[state] ?? 0), 0);
}
