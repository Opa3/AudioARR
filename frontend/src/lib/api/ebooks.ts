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
	cover_url: string | null;
	asin: string | null;
	status: EbookStatus;
	/** Why it waits. Without `view_requests` only the reason of a rejection. */
	status_message: string | null;
	/** 0 to 1 while downloading. */
	progress: number | null;
	eta_seconds: number | null;
	size_bytes: number | null;
	file_format: string | null;
	requested_by: string | null;
	created_at: string;
	done_at: string | null;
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

export function ebookConfig(): Promise<{ enabled: boolean }> {
	return apiRequest<{ enabled: boolean }>('/ebooks/config');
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

export function cancelEbook(id: number): Promise<Ebook> {
	return apiRequest<Ebook>(`/ebooks/${id}`, { method: 'DELETE' });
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
