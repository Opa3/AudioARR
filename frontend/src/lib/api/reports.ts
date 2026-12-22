import type { BookSummary } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/reports.py (AP-174). */

export type ReportReason =
	'wrong_book' | 'broken_file' | 'wrong_language' | 'chapters' | 'quality' | 'other';

export const reportReasons: readonly ReportReason[] = [
	'broken_file',
	'chapters',
	'quality',
	'wrong_book',
	'wrong_language',
	'other'
];

export type ReportStatus = 'open' | 'resolved';

export interface ReportMessage {
	id: number;
	/** Login, or `system` for what AudioARR adds itself. */
	author: string;
	from_admin: boolean;
	text: string;
	created_at: string;
}

export interface Report {
	id: number;
	book_id: number | null;
	/** Title when reported, still there if the book is gone. */
	title: string;
	book: BookSummary | null;
	wish_id: number | null;
	reason: ReportReason;
	text: string;
	status: ReportStatus;
	reported_by: string;
	resolved_by: string | null;
	resolved_at: string | null;
	/** Searched again: the request that looks for another release. */
	replacement_wish_id: number | null;
	/** The book in Audiobookshelf (AP-191). */
	library_url: string | null;
	message_count: number;
	created_at: string;
	updated_at: string;
	/** Only in the answer for one report. */
	messages: ReportMessage[] | null;
}

export interface ReportCounts {
	open: number;
	resolved: number;
}

export interface ReportFilter {
	status?: ReportStatus;
	bookId?: number;
	/** Admins: only the own reports. */
	mine?: boolean;
	limit?: number;
}

export interface NewReport {
	book_id: number;
	wish_id?: number | null;
	reason: ReportReason;
	text: string;
}

/** Newest change first. People who are not admins get their own only. */
export function listReports(filter: ReportFilter = {}): Promise<Report[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 100) });
	if (filter.status) params.set('status', filter.status);
	if (filter.bookId !== undefined) params.set('book_id', String(filter.bookId));
	if (filter.mine) params.set('mine', 'true');
	return apiRequest<Report[]>(`/reports?${params}`);
}

export function countReports(): Promise<ReportCounts> {
	return apiRequest<ReportCounts>('/reports/counts');
}

export function getReport(id: number): Promise<Report> {
	return apiRequest<Report>(`/reports/${id}`);
}

export function createReport(report: NewReport): Promise<Report> {
	return apiRequest<Report>('/reports', { method: 'POST', json: report });
}

export function answerReport(id: number, text: string): Promise<Report> {
	return apiRequest<Report>(`/reports/${id}/messages`, { method: 'POST', json: { text } });
}

/** Admins and the reporter. `text`: an optional last message. */
export function resolveReport(id: number, text = ''): Promise<Report> {
	return apiRequest<Report>(`/reports/${id}/resolve`, { method: 'POST', json: { text } });
}

export function reopenReport(id: number): Promise<Report> {
	return apiRequest<Report>(`/reports/${id}/reopen`, { method: 'POST' });
}

/** Admins: block the release and look for a replacement of the folder. */
export function searchReportAgain(id: number): Promise<Report> {
	return apiRequest<Report>(`/reports/${id}/search-again`, { method: 'POST' });
}
