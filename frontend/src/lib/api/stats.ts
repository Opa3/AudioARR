import { apiRequest } from './client';

// The statistics page (UP-22, docs/statistik.md). Admins only.

export interface Share {
	/** Format (`m4b`, `mp3`, ...) or language (`de`, `en`); `null` when not known. */
	key: string | null;
	items: number;
	size_bytes: number;
	duration_seconds: number;
}

export interface LargeItem {
	id: number;
	book_id: number | null;
	title: string;
	/** Relative to the library folder. */
	path: string;
	size_bytes: number;
	duration_seconds: number | null;
	audio_format: string | null;
	managed: boolean;
}

export interface LibraryFigures {
	items: number;
	managed_items: number;
	unmatched_items: number;
	size_bytes: number;
	managed_size_bytes: number;
	duration_seconds: number;
	formats: Share[];
	languages: Share[];
	largest: LargeItem[];
	scanned_at: string | null;
}

export type DiskUse = 'library' | 'downloads';

/** One file system; library and downloads on the same one are one entry. */
export interface DiskFigures {
	uses: DiskUse[];
	paths: string[];
	total_bytes: number | null;
	used_bytes: number | null;
	free_bytes: number | null;
	/** German text from the backend. */
	error: string | null;
}

export interface RequestCounts {
	total: number;
	open: number;
	awaiting_approval: number;
	fulfilled: number;
	failed: number;
	cancelled: number;
}

export interface PersonRequests extends RequestCounts {
	/** `null`: wishes AudioARR made itself (monitoring). */
	login: string | null;
	name: string | null;
	last_at: string | null;
}

export interface MonthCount {
	/** `YYYY-MM`. */
	month: string;
	count: number;
}

export interface RequestFigures {
	totals: RequestCounts;
	people: PersonRequests[];
	months: MonthCount[];
}

export interface IndexerShare {
	name: string | null;
	downloads: number;
	size_bytes: number;
}

export interface MonthDownloads {
	month: string;
	downloads: number;
	size_bytes: number;
}

export interface DownloadFigures {
	total: number;
	completed: number;
	active: number;
	seeding: number;
	failed: number;
	automatic: number;
	downloaded_bytes: number;
	/** Estimate: ratio times size. */
	uploaded_bytes: number;
	seeding_seconds: number;
	average_ratio: number | null;
	indexers: IndexerShare[];
	months: MonthDownloads[];
}

export interface ImportFigures {
	completed: number;
	needs_attention: number;
	failed: number;
	running: number;
	months: MonthCount[];
}

export interface Stats {
	generated_at: string;
	library: LibraryFigures;
	disks: DiskFigures[];
	requests: RequestFigures;
	downloads: DownloadFigures;
	imports: ImportFigures;
}

export function getStats(): Promise<Stats> {
	return apiRequest<Stats>('/stats');
}

export interface Listener {
	abs_user_id: string;
	username: string;
	login: string | null;
	name: string | null;
	seconds: number;
	/** Of those, in the last 30 days. */
	recent_seconds: number;
	books: number;
}

export interface RankedName {
	name: string;
	seconds: number;
	books: number;
	listeners: number;
}

export interface RankedBook {
	library_item_id: string;
	book_id: number | null;
	title: string;
	authors: string[];
	seconds: number;
	listeners: number;
}

export interface MonthSeconds {
	month: string;
	seconds: number;
}

export interface ListeningFigures {
	status: 'ok' | 'not_configured' | 'unavailable';
	/** German text from the backend. */
	message: string | null;
	loaded_at: string | null;
	total_seconds: number;
	listeners: Listener[];
	authors: RankedName[];
	narrators: RankedName[];
	books: RankedBook[];
	months: MonthSeconds[];
	failed_accounts: number;
}

/** Kept ten minutes by the backend; `refresh` asks Audiobookshelf now. */
export function getListening(refresh = false): Promise<ListeningFigures> {
	return apiRequest<ListeningFigures>(`/stats/listening${refresh ? '?refresh=true' : ''}`);
}
