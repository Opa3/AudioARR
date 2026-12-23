import { apiRequest } from './client';
import type { Language } from './catalog';

/** Shapes follow backend/src/audioarr/api/v1/ebooks.py (docs/ebooks.md). */

export type EbookStatus =
	| 'awaiting_approval'
	| 'searching'
	| 'not_found'
	| 'downloading'
	| 'done'
	| 'failed'
	| 'rejected'
	| 'cancelled';

export type EbookAction = 'approve' | 'reject' | 'retry' | 'cancel';

export interface Ebook {
	id: number;
	title: string;
	authors: string[];
	series: string | null;
	series_position: string | null;
	language: Language;
	year: number | null;
	/** The square cover of the audiobook. */
	cover_url: string | null;
	/** The upright cover of the e-book, once one is known. */
	portrait_url: string | null;
	/** The book in Audiobookshelf, to read it there. Only when Audiobookshelf shows it. */
	library_url: string | null;
	asin: string | null;
	status: EbookStatus;
	/** Why it waits. Without `view_requests` only the reason of a rejection. */
	status_message: string | null;
	/** 0 to 1 while downloading. */
	progress: number | null;
	eta_seconds: number | null;
	size_bytes: number | null;
	file_format: string | null;
	/** Without `view_requests` only the own name. */
	requested_by: string | null;
	/** Who asked for the same book after that. Empty without `view_requests`. */
	followers: string[];
	created_at: string;
	done_at: string | null;
	/** When the people who asked were told that they can read it. */
	ready_at: string | null;
	/** What can be done now. */
	actions: EbookAction[];
}

/** A book of the catalog by its ASIN, or one typed in by hand. */
export type NewEbook = { asin: string } | { title: string; author: string; language: Language };

export interface EbookRelease {
	id: number;
	indexer_name: string;
	title: string;
	size_bytes: number | null;
	seeders: number | null;
	freeleech: boolean;
	info_url: string | null;
	score: number | null;
	confidence: number;
	accepted: boolean;
	rejections: string[];
}

export interface EbookConfig {
	enabled: boolean;
	/** Upright covers can be looked up (`ebookCovers`). */
	portrait_covers: boolean;
}

/** Books whose upright covers are wanted, at most `COVERS_MAX`. */
export interface CoversQuery {
	language: Language;
	/** The words that led to these books: one look finds many covers. */
	query?: string;
	books: { title: string; authors: string[]; series?: string }[];
}

export interface CoversAnswer {
	/** One per book, in their order; `null`: none known. */
	covers: (string | null)[];
	/** Ask again in a few seconds, more may be found. */
	pending: boolean;
}

export const COVERS_MAX = 100;

export function ebookConfig(): Promise<EbookConfig> {
	return apiRequest<EbookConfig>('/ebooks/config');
}

export function ebookCovers(wanted: CoversQuery): Promise<CoversAnswer> {
	return apiRequest<CoversAnswer>('/ebooks/covers', { method: 'POST', json: wanted });
}

export function ownEbooks(): Promise<Ebook[]> {
	return apiRequest<Ebook[]>('/ebooks/mine');
}

export function allEbooks(): Promise<Ebook[]> {
	return apiRequest<Ebook[]>('/ebooks?limit=500');
}

export function createEbook(book: NewEbook): Promise<Ebook> {
	return apiRequest<Ebook>('/ebooks', { method: 'POST', json: book });
}

/**
 * Ends the request; `onlyMe`: takes back only the own wish, and the request goes on for the
 * others who asked for the same book. `null`: that is what happened.
 */
export function cancelEbook(
	id: number,
	{ onlyMe = false }: { onlyMe?: boolean } = {}
): Promise<Ebook | null> {
	return apiRequest<Ebook | null>(`/ebooks/${id}${onlyMe ? '?only_me=true' : ''}`, {
		method: 'DELETE'
	});
}

export function approveEbook(id: number): Promise<Ebook> {
	return apiRequest<Ebook>(`/ebooks/${id}/approve`, { method: 'POST' });
}

export function rejectEbook(id: number, reason: string): Promise<Ebook> {
	return apiRequest<Ebook>(`/ebooks/${id}/reject`, { method: 'POST', json: { reason } });
}

export function retryEbook(id: number): Promise<Ebook> {
	return apiRequest<Ebook>(`/ebooks/${id}/retry`, { method: 'POST' });
}

export function ebookReleases(id: number): Promise<EbookRelease[]> {
	return apiRequest<EbookRelease[]>(`/ebooks/${id}/releases`);
}

export function grabEbook(id: number, releaseId: number): Promise<Ebook> {
	return apiRequest<Ebook>(`/ebooks/${id}/releases/${releaseId}/grab`, { method: 'POST' });
}
