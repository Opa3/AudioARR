import type { WishStatus } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/downloads.py and history.py. */

export type DownloadStage =
	| 'pending'
	| 'queued'
	| 'downloading'
	| 'stalled'
	| 'paused'
	| 'checking'
	| 'seeding'
	| 'completed'
	| 'error'
	| 'missing'
	| 'removed';

export interface Download {
	id: number;
	wish_id: number | null;
	wish_status: WishStatus | null;
	book_id: number | null;
	book_title: string | null;
	release_id: number | null;
	name: string;
	stage: DownloadStage;
	/** 0 to 1. */
	progress: number;
	size_bytes: number | null;
	ratio: number | null;
	seeding_seconds: number | null;
	/** Never removed before it seeded this long. */
	min_seed_seconds: number | null;
	/** When it reached `min_seed_seconds`. Until then it is unsatisfied (UP-21). */
	seed_satisfied_at: string | null;
	/** By when `min_seed_seconds` must be reached (MyAnonamouse: 30 days). */
	seed_deadline: string | null;
	/** Why a hit and run threatens (German text from the backend), `null` if none does. */
	seed_warning: string | null;
	/** A freeleech wedge of MyAnonamouse was spent on it. */
	freeleech_wedge: boolean;
	error: string | null;
	created_at: string;
	completed_at: string | null;
	removed_at: string | null;
	last_checked_at: string | null;
}

export interface HistoryEvent {
	id: number;
	occurred_at: string;
	/** Dotted name such as `wish.created` or `download.completed`. */
	event_type: string;
	/** `user:<login>` or `system`. */
	actor: string;
	/** German plain text from the backend. */
	message: string | null;
	data: Record<string, unknown>;
	book_id: number | null;
	series_id: number | null;
	wish_id: number | null;
	download_id: number | null;
	import_job_id: number | null;
}

export interface DownloadFilter {
	includeRemoved?: boolean;
	wishId?: number;
}

export function listDownloads(filter: DownloadFilter = {}): Promise<Download[]> {
	const params = new URLSearchParams({ limit: '200' });
	if (filter.includeRemoved) params.set('include_removed', 'true');
	if (filter.wishId !== undefined) params.set('wish_id', String(filter.wishId));
	return apiRequest<Download[]>(`/downloads?${params}`);
}

export interface HistoryFilter {
	wishId?: number;
	bookId?: number;
	downloadId?: number;
	/** A full name, or a kind ending in a dot such as `download.`. */
	eventType?: string;
	limit?: number;
	offset?: number;
}

export function listHistory(filter: HistoryFilter = {}): Promise<HistoryEvent[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 100) });
	if (filter.offset) params.set('offset', String(filter.offset));
	if (filter.wishId !== undefined) params.set('wish_id', String(filter.wishId));
	if (filter.bookId !== undefined) params.set('book_id', String(filter.bookId));
	if (filter.downloadId !== undefined) params.set('download_id', String(filter.downloadId));
	if (filter.eventType) params.set('event_type', filter.eventType);
	return apiRequest<HistoryEvent[]>(`/history?${params}`);
}

/** Downloads that still change: worth refreshing the page for. */
export function isActive(download: Download): boolean {
	return ['pending', 'queued', 'downloading', 'stalled', 'checking'].includes(download.stage);
}
