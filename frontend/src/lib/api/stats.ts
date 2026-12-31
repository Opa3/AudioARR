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
	succeeded: number;
	failed: number;
	/** 0 to 1; `null` while none has ended. */
	success_rate: number | null;
	/** From the start to complete: half were faster. */
	median_seconds: number | null;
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

export interface Moved {
	downloaded_bytes: number;
	uploaded_bytes: number;
}

export interface TransferPoint extends Moved {
	/** The day, the Monday of the week or the first of the month (`YYYY-MM-DD`). */
	start: string;
}

export interface TransferCategory extends Moved {
	/** `qbittorrent` or `sabnzbd`. */
	client: string;
	category: string;
}

export interface TransferIndexer extends Moved {
	name: string | null;
}

export interface TransferSpan extends Moved {
	points: TransferPoint[];
	categories: TransferCategory[];
	indexers: TransferIndexer[];
}

export interface TransferFigures {
	/** First day anything was counted; `null` while nothing was. */
	since: string | null;
	days: TransferSpan;
	weeks: TransferSpan;
	months: TransferSpan;
}

export interface DiskTrend {
	/** As in `DiskFigures.paths[0]`. */
	path: string;
	total_bytes: number;
	points: { day: string; used_bytes: number }[];
	/** `null` while there are too few days; negative when it gets emptier. */
	growth_bytes_per_week: number | null;
	days_until_full: number | null;
	/** From when there is a forecast, while there is none. */
	forecast_from: string | null;
}

export interface Stats {
	generated_at: string;
	library: LibraryFigures;
	disks: DiskFigures[];
	requests: RequestFigures;
	downloads: DownloadFigures;
	imports: ImportFigures;
	transfers: TransferFigures;
	storage: DiskTrend[];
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

export interface PersonSpace {
	login: string;
	name: string | null;
	books: number;
	size_bytes: number;
	/** `null` when Audiobookshelf could not be asked. */
	unheard_books: number | null;
	unheard_bytes: number | null;
}

export interface SpaceFigures {
	status: 'ok' | 'not_configured' | 'unavailable';
	/** German text from the backend. */
	message: string | null;
	failed_accounts: number;
	people: PersonSpace[];
}

export function getSpace(refresh = false): Promise<SpaceFigures> {
	return apiRequest<SpaceFigures>(`/stats/space${refresh ? '?refresh=true' : ''}`);
}
