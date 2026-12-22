import type { Language, WishRef } from './catalog';
import { apiRequest } from './client';
import type { DiscoverHit } from './discover';
import type { Wish } from './wishes';

/** Shapes follow backend/src/audioarr/api/v1/gaps.py (docs/bibliothek.md). */

export type VolumeState = 'owned' | 'wished' | 'missing';

export interface GapVolume {
	book_id: number;
	/** `null` for volumes in the library and for the rare book without an ASIN. */
	asin: string | null;
	position: string | null;
	title: string;
	state: VolumeState;
	/** In the library without a folder of its own: as another release, or inside an omnibus. */
	owned_as: 'other_edition' | 'omnibus' | null;
	omnibus: boolean;
	/** Counts in `total`: every single volume, and an owned omnibus that stands alone. */
	counted: boolean;
	/** Not in the library and numbered below the highest volume that is. */
	hole: boolean;
	/** Not released yet: a request waits for the release day. */
	announced: boolean;
	/** Part of what wishing the series asks for: missing, numbered, no omnibus. */
	requestable: boolean;
	release_date: string | null;
	/** Cover, authors and where a request stands, for volumes that are not in the library. */
	hit: DiscoverHit | null;
}

export interface GapSeries {
	series_id: number;
	/** The series at Audible, for its page in the request app. */
	asin: string | null;
	name: string;
	language: Language;
	author: string;
	/** An open wish for the whole series: it cannot be wished again, single volumes can. */
	wish: WishRef | null;
	total: number;
	owned: number;
	wished: number;
	/** Volumes wishing the series asks for. */
	missing: number;
	/** Of `missing`, those numbered below the highest owned volume. */
	holes: number;
	/** `null`: the volumes were never fetched from Audible, more may be missing. */
	volumes_checked_at: string | null;
	/** Volume numbers no known volume has. */
	unknown_positions: string[];
	/** To pass along when wishing the series: volumes that are there inside an owned omnibus. */
	skip_asins: string[];
	/** In reading order. */
	volumes: GapVolume[];
}

export interface LibraryGaps {
	/** Series with a volume in the library and at least one that is missing or requested. */
	series: GapSeries[];
	missing: number;
	holes: number;
	/** Series in the library whose volumes were not fetched from Audible yet. */
	unchecked: number;
}

export function getGaps(language: Language | null = null): Promise<LibraryGaps> {
	const query = language ? `?language=${language}` : '';
	return apiRequest<LibraryGaps>(`/gaps${query}`);
}

/**
 * Wish the missing volumes of a series of the library, without those in `skipAsins`. Pass at
 * least the series' own `skip_asins`: the wish knows nothing about owned omnibus editions.
 * `undoable`: the request app's own request, which "Rückgängig" can take back for a moment.
 */
export function requestMissing(
	seriesId: number,
	skipAsins: string[],
	undoable = false
): Promise<Wish> {
	const json = { series_id: seriesId, skip_asins: skipAsins };
	return apiRequest<Wish>('/wishes', {
		method: 'POST',
		json: undoable ? { ...json, undoable: true } : json
	});
}
