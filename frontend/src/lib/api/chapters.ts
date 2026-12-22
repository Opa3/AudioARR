import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/chapters.py (docs/kapitel.md). */

export type ChapterStatus = 'ok' | 'missing' | 'broken' | 'tracks';

/** `problems`: missing or broken, without books left as they are. */
export type ChapterView =
	'problems' | 'missing' | 'broken' | 'tracks' | 'repaired' | 'ignored' | 'all';

export type ChapterCode =
	'none' | 'single' | 'overlap' | 'empty' | 'beyond_end' | 'ends_early' | 'gap' | 'track_names';

/**
 * How well the chapters of Audible fit the audio. `exact` can be taken as it is, `close`
 * needs a person's yes, the others offer nothing.
 */
export type ChapterFit = 'exact' | 'close' | 'mismatch' | 'no_chapters' | 'no_asin' | 'unavailable';

export interface ChapterFinding {
	code: ChapterCode;
	/** How many chapters or holes are affected. */
	count: number | null;
	/** How much audio is affected, in seconds. */
	seconds: number | null;
}

export interface ChapterProposal {
	asin: string | null;
	fit: ChapterFit;
	/** Number of chapters Audible offers. */
	chapters: number;
	/** Shifted, because the audio lacks Audible's own clips at start and end. */
	trimmed: boolean;
	/** Seconds the audio is longer (positive) or shorter than Audible's. */
	difference: number | null;
	source_runtime: number | null;
	/** Audible vouches for the times of its chapters. */
	accurate: boolean;
	/** At least one chapter has a real name. */
	named: boolean;
}

export interface ChapterItem {
	library_item_id: number;
	path: string;
	title: string;
	authors: string[];
	series: string | null;
	book_id: number | null;
	/** The book's page in Audiobookshelf. */
	library_url: string | null;
	status: ChapterStatus;
	findings: ChapterFinding[];
	chapter_count: number;
	duration: number | null;
	/** An ASIN a person named for this book. */
	asin_by_hand: string | null;
	/** `null`: Audible was not asked yet. */
	proposal: ChapterProposal | null;
	ignored: boolean;
	ignored_by: string | null;
	repaired_at: string | null;
	repaired_by: string | null;
	can_undo: boolean;
	checked_at: string;
}

export interface ChapterSummary {
	checked: number;
	ok: number;
	missing: number;
	broken: number;
	tracks: number;
	ignored: number;
	repaired: number;
	/** Missing or broken with chapters from Audible that fit exactly. */
	sure: number;
	/** The same for books whose chapters are only their files. */
	sure_tracks: number;
	/** Not looked up at Audible yet. */
	waiting: number;
	checked_at: string | null;
}

export interface ChapterRun {
	status: 'succeeded' | 'failed';
	finished_at: string | null;
	error: string | null;
	result: { status?: string; checked?: number; unknown?: number } | null;
}

export interface ChapterPage {
	summary: ChapterSummary;
	/** A check or the lookups after it are queued or running. */
	running: boolean;
	repairing: boolean;
	last_run: ChapterRun | null;
	/** The setting `library.chapters_auto_repair`. */
	auto_repair: boolean;
	items: ChapterItem[];
	total: number;
}

export interface ChapterMark {
	/** Seconds from the start of the book. */
	start: number;
	end: number;
	title: string;
}

export interface ChapterDetail {
	item: ChapterItem;
	/** What Audiobookshelf plays now. `null`: Audiobookshelf did not answer. */
	current: ChapterMark[] | null;
	proposed: ChapterMark[];
	/** What the book had before the repair. */
	previous: ChapterMark[] | null;
}

export interface ChapterFilter {
	view?: ChapterView;
	q?: string;
	limit?: number;
	offset?: number;
}

/** How many books a view holds, from the numbers of the last check. */
export function chapterViewCount(view: ChapterView, summary: ChapterSummary): number {
	if (view === 'problems') return summary.missing + summary.broken;
	if (view === 'all') return summary.checked;
	return summary[view];
}

export function listChapters(filter: ChapterFilter = {}): Promise<ChapterPage> {
	const search = new URLSearchParams();
	if (filter.view) search.set('view', filter.view);
	if (filter.q) search.set('q', filter.q);
	if (filter.limit !== undefined) search.set('limit', String(filter.limit));
	if (filter.offset) search.set('offset', String(filter.offset));
	const query = search.toString();
	return apiRequest<ChapterPage>(`/library/chapters${query ? `?${query}` : ''}`);
}

/** Check every book now. A check that is queued already is not queued twice. */
export function checkChapters(): Promise<{ job_id: number }> {
	return apiRequest('/library/chapters/check', { method: 'POST' });
}

/** Repair every book of these states whose chapters from Audible fit exactly. */
export function repairSureChapters(statuses: ChapterStatus[]): Promise<{ queued: number }> {
	return apiRequest('/library/chapters/repair', { method: 'POST', json: { statuses } });
}

export function getChapters(itemId: number): Promise<ChapterDetail> {
	return apiRequest<ChapterDetail>(`/library/chapters/${itemId}`);
}

/** Ask Audible again, optionally for another edition. `forget`: drop an ASIN named before. */
export function lookUpChapters(
	itemId: number,
	options: { asin?: string; forget?: boolean } = {}
): Promise<ChapterItem> {
	return apiRequest<ChapterItem>(`/library/chapters/${itemId}/lookup`, {
		method: 'POST',
		json: { asin: options.asin ?? null, forget_asin: options.forget ?? false }
	});
}

/** `allowClose`: also take chapters whose length fits only roughly. */
export function repairChapters(itemId: number, allowClose = false): Promise<ChapterItem> {
	return apiRequest<ChapterItem>(`/library/chapters/${itemId}/repair`, {
		method: 'POST',
		json: { allow_close: allowClose }
	});
}

export function undoChapterRepair(itemId: number): Promise<ChapterItem> {
	return apiRequest<ChapterItem>(`/library/chapters/${itemId}/undo`, { method: 'POST' });
}

export function ignoreChapters(itemId: number, ignored: boolean): Promise<ChapterItem> {
	return apiRequest<ChapterItem>(`/library/chapters/${itemId}/ignore`, {
		method: 'POST',
		json: { ignored }
	});
}
