import type { Language } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/library_duplicates.py. */

/** Why folders count as the same book, the most certain first. */
export type DuplicateReason = 'same_book' | 'other_edition' | 'other_language' | 'same_names';

export type SuggestReason = 'listened' | 'quality';

/** One folder of a group. */
export interface DuplicateMember {
	library_item_id: number;
	path: string;
	book_id: number | null;
	edition_id: number | null;
	title: string;
	authors: string[];
	language: Language | null;
	series: string | null;
	position: string | null;
	narrators: string[];
	abridged: boolean | null;
	kind: 'reading' | 'audio_drama' | null;
	asin: string | null;
	audio_format: string | null;
	bitrate_kbps: number | null;
	file_count: number;
	size_bytes: number | null;
	duration_seconds: number | null;
	/** Created by AudioARR, not part of the existing library. */
	managed: boolean;
	added_at: string;
	abs_item_id: string | null;
	/** Audiobookshelf accounts that listened to this folder; `null`: not known. */
	listeners: number | null;
	listened_seconds: number | null;
	/** German text: why the folder cannot go to the trash right now. */
	blocked: string | null;
}

export interface DuplicateGroup {
	key: string;
	reasons: DuplicateReason[];
	/** All folders are linked to the same book of the catalog; everything else is a guess. */
	sure: boolean;
	/** A person chose to keep all folders. */
	kept: boolean;
	title: string;
	authors: string[];
	members: DuplicateMember[];
	/** The folder that speaks for itself, if one does. */
	suggested_item_id: number | null;
	suggested_because: SuggestReason | null;
}

export interface DuplicatesPage {
	groups: DuplicateGroup[];
	/** Groups that wait for a decision. */
	open: number;
	/** Groups a person chose to keep. */
	kept: number;
	/** Whether Audiobookshelf told who listened to what. */
	listening: 'ok' | 'not_configured' | 'unavailable';
}

export interface ResolveResult {
	kept: { library_item_id: number; path: string }[];
	trashed: { library_item_id: number; path: string; trash_path: string }[];
	/** Folders that stayed where they are, with the reason in German. */
	failed: { library_item_id: number; path: string; error: string }[];
}

export function listDuplicates(kept = false): Promise<DuplicatesPage> {
	return apiRequest<DuplicatesPage>(`/library/duplicates${kept ? '?kept=true' : ''}`);
}

/** Keep all of these folders next to each other; with `kept` false show them again. */
export function keepDuplicates(itemIds: number[], kept = true): Promise<void> {
	return apiRequest<void>('/library/duplicates/keep', {
		method: 'POST',
		json: { item_ids: itemIds, kept }
	});
}

/**
 * Keep the chosen folders and put the others into the trash of the library (a rename, nothing is
 * deleted). Several that stay, such as one per language, are not shown as duplicates again.
 * `restoreItem` of the inventory API brings a folder back.
 */
export function resolveDuplicates(
	keepItemIds: number[],
	trashItemIds: number[]
): Promise<ResolveResult> {
	return apiRequest<ResolveResult>('/library/duplicates/resolve', {
		method: 'POST',
		json: { keep_item_ids: keepItemIds, trash_item_ids: trashItemIds }
	});
}
