import type { Language } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/inventory.py. */

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface ScanIssue {
	code: string;
	/** German explanation from the backend. */
	text: string;
	rel_path: string;
	detail: string;
}

/** What one run found. Counts refer to book folders. */
export interface InventorySummary {
	books: number;
	added: number;
	/** Folders that vanished in this run. */
	missing: number;
	returned: number;
	in_audiobookshelf: number;
	/** No folder found although some were known: nothing marked missing. */
	missing_kept: boolean;
	/** German text: read, not set up, or not reachable. */
	audiobookshelf: string;
	looked_up: number;
	linked: number;
	wishes_fulfilled: number[];
	series_refreshed: number;
	/** Present folders without a book after the run. */
	unmatched: number;
	issues: ScanIssue[];
}

export interface InventoryRun {
	job_id: number;
	status: JobStatus;
	manual: boolean;
	created_at: string;
	started_at: string | null;
	finished_at: string | null;
	error: string | null;
	summary: InventorySummary | null;
}

export interface InventoryState {
	/** Book folders in the library. */
	present: number;
	/** Of those, created by AudioARR. */
	managed: number;
	/** Of those, linked to a book in the catalog. */
	linked: number;
	/** Folders known from earlier runs that are gone. */
	missing: number;
	/** A run is queued or running. */
	running: boolean;
	/** The latest finished run. */
	last_run: InventoryRun | null;
}

export interface UnmatchedItem {
	id: number;
	path: string;
	title: string | null;
	authors: string[];
	series: { name: string; sequence: string | null }[];
	language: Language | null;
	asin: string | null;
	/** Why looking up the ASIN failed, if it did. */
	lookup_failed: string | null;
	/** Why the automatic matching left the folder open, if it did. */
	open_reason: string | null;
	/** Audible knows the book only in another language than German or English. */
	other_language: boolean;
	abs_item_id: string | null;
}

/** A book folder in the trash of the library (`.audioarr-papierkorb`). */
export interface TrashedItem {
	id: number;
	/** Where the folder was and goes back to. */
	path: string;
	/** Where it lies now, relative to the library folder. */
	trash_path: string;
	title: string | null;
	authors: string[];
	trashed_at: string | null;
	trashed_by: string | null;
	/** `duplicate`: put away as a duplicate of the folder `kept_path`. */
	reason: string | null;
	/** The folder that stayed instead, for a duplicate. */
	kept_path: string | null;
}

export type LinkTarget = { edition_asin: string } | { book_id: number; edition_id?: number };

export interface LinkResult {
	id: number;
	path: string;
	book_id: number;
	edition_id: number | null;
	wishes_fulfilled: number[];
}

/** What the last lookup of ASINs at Audible did. */
export interface LookupResult {
	looked_up: number;
	linked: number;
	/** ASINs still not looked up after the run. */
	remaining: number;
	/** Why the run stopped early (Audible not reachable), if it did. */
	stopped: string | null;
	finished_at: string | null;
}

/** Looking up the ASINs of folders without a book at Audible. */
export interface LookupState {
	/** ASINs of folders without a book that were not looked up yet. */
	pending: number;
	/** Folders whose lookup failed, for example because Audible does not know the ASIN. */
	failed: number;
	/** A lookup is queued or running. */
	running: boolean;
	last: LookupResult | null;
	/** Folders that certainly hold a book are linked on their own (`library.auto_match`). */
	auto_match: boolean;
	/** Folders without a book that the automatic matching looks at. */
	open: number;
	/** The AI is going through the folders the search left open. */
	ai_running: boolean;
}

function json(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	};
}

export function getInventory(): Promise<InventoryState> {
	return apiRequest<InventoryState>('/inventory');
}

/** Read the library now. A run that is already queued comes back instead of a new one. */
export function scanLibrary(): Promise<InventoryRun> {
	return apiRequest<InventoryRun>('/inventory/scan', { method: 'POST' });
}

export function listUnmatched(
	limit = 100,
	offset = 0,
	otherLanguage = false
): Promise<UnmatchedItem[]> {
	const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
	if (otherLanguage) params.set('other_language', 'true');
	return apiRequest<UnmatchedItem[]>(`/inventory/unmatched?${params}`);
}

/** Put a folder without a book into the trash of the library; it can be brought back. */
export function trashItem(id: number): Promise<TrashedItem> {
	return apiRequest<TrashedItem>(`/inventory/items/${id}/trash`, { method: 'POST' });
}

export function listTrash(): Promise<TrashedItem[]> {
	return apiRequest<TrashedItem[]>('/inventory/trash');
}

/** Move a folder back from the trash to where it was. */
export function restoreItem(id: number): Promise<UnmatchedItem> {
	return apiRequest<UnmatchedItem>(`/inventory/trash/${id}/restore`, { method: 'POST' });
}

export function getLookupState(): Promise<LookupState> {
	return apiRequest<LookupState>('/inventory/unmatched/lookup');
}

/** Look up every ASIN of a folder without a book now and link it; also retries failed ones. */
export function lookUpAll(retryFailed = true): Promise<LookupState> {
	return apiRequest<LookupState>(
		'/inventory/unmatched/lookup',
		json('POST', { retry_failed: retryFailed })
	);
}

/** Say which book a folder holds. Also corrects a wrong link. */
export function linkItem(id: number, target: LinkTarget): Promise<LinkResult> {
	return apiRequest<LinkResult>(`/inventory/items/${id}/link`, json('POST', target));
}
