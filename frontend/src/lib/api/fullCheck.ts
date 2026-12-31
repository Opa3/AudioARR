import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/jobs/full_check.py and core/library/full_check.py. */

export type FullCheckState = 'never' | 'running' | 'done' | 'cancelled' | 'failed';
export type FullCheckPhase = 'reading' | 'checking' | 'paused_limit' | 'paused_errors';

/** The most serious first, as the backend orders them. */
export const fullCheckCodes = [
	'wrong_book',
	'unsure',
	'no_book',
	'runtime',
	'language',
	'narrator',
	'abridged',
	'dramatized',
	'position',
	'sorting',
	'chapters',
	'duplicate'
] as const;
export type FullCheckCode = (typeof fullCheckCodes)[number];

export interface FullCheckFinding {
	code: FullCheckCode;
	/** A sentence of the model or of the check, in German, or a path. */
	detail: string | null;
	/** `sorting`: codes of the library check. `chapters`: `missing` or `broken`. */
	reasons: string[];
}

export interface FullCheckBook {
	library_item_id: number;
	title: string;
	path: string;
	findings: FullCheckFinding[];
	/** The model could not check this book. */
	error: string | null;
}

export interface FullCheckReport {
	/** Books the model looked at. */
	checked: number;
	failed: number;
	/** Checked books about which nothing stands out. */
	fine: number;
	flagged: number;
	/** Folders without a book that the run linked on its own. */
	linked: number;
	by_code: Partial<Record<FullCheckCode, number>>;
	/** Books with a finding or a failed check. */
	books: FullCheckBook[];
}

export interface FullCheck {
	state: FullCheckState;
	phase: FullCheckPhase | null;
	/** Why the run is paused or failed. */
	note: string | null;
	started_at: string | null;
	started_by: string | null;
	finished_at: string | null;
	total: number;
	done: number;
	report: FullCheckReport;
	/** An AI provider is set up. */
	configured: boolean;
	/** Books in the library now. */
	books: number;
	tokens_per_check: number;
	max_tokens_per_day: number | null;
	tokens_24h: number;
}

export function getFullCheck(): Promise<FullCheck> {
	return apiRequest<FullCheck>('/library/full-check');
}

export function startFullCheck(): Promise<FullCheck> {
	return apiRequest<FullCheck>('/library/full-check', { method: 'POST' });
}

export function cancelFullCheck(): Promise<FullCheck> {
	return apiRequest<FullCheck>('/library/full-check/cancel', { method: 'POST' });
}
