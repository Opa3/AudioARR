import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/library_review.py (UP-24). */

export type CheckStatus = 'ok' | 'misplaced' | 'review' | 'unidentified';
/** `problems`: everything but ok, without books left as they are. */
export type ReviewFilterStatus = CheckStatus | 'problems' | 'ignored' | 'all';

export const layoutCodes = [
	'no_author_folder',
	'too_deep',
	'missing_series_folder',
	'not_in_series',
	'catalog_without_series',
	'catalog_series_differs',
	'catalog_mismatch',
	'author_folder',
	'series_folder',
	'language_suffix',
	'book_folder',
	'position_differs',
	'position_missing',
	'language_unknown',
	'author_unknown',
	'invalid_name',
	'target_taken',
	'duplicate',
	'sources_disagree',
	'folder_other_book',
	'ai_series',
	'unidentified'
] as const;
export type LayoutCode = (typeof layoutCodes)[number];

export interface Finding {
	code: LayoutCode;
	/** Folder name, other path or German text, depending on the code. */
	detail: string;
}

export interface ReviewIdentity {
	source: 'catalog' | 'metadata' | 'audiobookshelf';
	title: string;
	authors: string[];
	series: string | null;
	position: string | null;
	language: string | null;
	asin: string | null;
	sure: boolean;
}

export interface ReviewItem {
	library_item_id: number;
	path: string;
	/** Where the name templates put the book; null when no path can be built. */
	expected_path: string | null;
	status: CheckStatus;
	/** A move rests on a certain identity and nothing speaks against it. */
	sure: boolean;
	findings: Finding[];
	identity: ReviewIdentity | null;
	book_id: number | null;
	managed: boolean;
	/** Found in the last seven days and not created by AudioARR. */
	new: boolean;
	abs_item_id: string | null;
	ignored: boolean;
	ignored_by: string | null;
	/** A person approved the move in the swipe mode; it waits for the run. */
	approved: boolean;
	checked_at: string;
}

export interface ReviewSummary {
	checked: number;
	ok: number;
	misplaced: number;
	/** Of the misplaced books, those that can be moved without doubt. */
	sure: number;
	review: number;
	unidentified: number;
	ignored: number;
	new: number;
	by_code: Partial<Record<LayoutCode, number>>;
	checked_at: string | null;
}

export interface ReviewPage {
	summary: ReviewSummary;
	items: ReviewItem[];
	total: number;
}

export interface ReviewFilter {
	status?: ReviewFilterStatus;
	code?: LayoutCode;
	newOnly?: boolean;
	sure?: boolean;
	q?: string;
	limit?: number;
	offset?: number;
}

export function reviewParams(filter: ReviewFilter): URLSearchParams {
	const params = new URLSearchParams();
	if (filter.status) params.set('status', filter.status);
	if (filter.code) params.set('code', filter.code);
	if (filter.newOnly) params.set('new', 'true');
	if (filter.sure !== undefined) params.set('sure', String(filter.sure));
	const q = filter.q?.trim();
	if (q) params.set('q', q);
	if (filter.limit !== undefined) params.set('limit', String(filter.limit));
	if (filter.offset) params.set('offset', String(filter.offset));
	return params;
}

export function listReview(filter: ReviewFilter = {}): Promise<ReviewPage> {
	const params = reviewParams(filter);
	const query = params.size > 0 ? `?${params}` : '';
	return apiRequest<ReviewPage>(`/library/review${query}`);
}

/** Check every book folder again with what the last reading of the library found. */
export function checkLibrary(): Promise<ReviewSummary> {
	return apiRequest<ReviewSummary>('/library/review/check', { method: 'POST' });
}

/** Leave a book as it is, or show it again. */
export function setIgnored(itemId: number, ignored: boolean): Promise<ReviewItem> {
	return apiRequest<ReviewItem>(`/library/review/${itemId}/ignore`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ ignored })
	});
}

/** Which folder names of `expected` are new compared to `current`, to highlight them. The
 * book folder is compared with the book folder, the others level by level from the left. */
export function changedParts(
	current: string,
	expected: string
): { part: string; changed: boolean }[] {
	const have = current.split('/');
	const want = expected.split('/');
	return want.map((part, index) => ({
		part,
		changed: index === want.length - 1 ? part !== have[have.length - 1] : part !== have[index]
	}));
}
