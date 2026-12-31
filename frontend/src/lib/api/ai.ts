import type { Language } from './catalog';
import { apiRequest } from './client';
import type { AiProviderName } from './settings';

/** Shapes follow backend/src/audioarr/api/v1/ai.py. */

export interface AiUsage {
	provider: AiProviderName;
	model: string;
	configured: boolean;
	/** Input and output tokens in the last 24 hours. */
	tokens_24h: number;
	calls_24h: number;
	/** `null`: no limit. */
	max_tokens_per_day: number | null;
	/** Estimated, only providers with a price per token. */
	cost_month_usd: number;
	max_cost_per_month_usd: number | null;
	month_started: string;
}

export type AiCallStatus = 'ok' | 'invalid' | 'refused' | 'truncated' | 'error' | 'limit';

export interface AiCall {
	id: number;
	created_at: string;
	feature: string;
	actor: string;
	provider: string;
	model: string;
	status: AiCallStatus;
	input_tokens: number;
	output_tokens: number;
	cost_usd: number | null;
	duration_ms: number;
	error: string | null;
	wish_id: number | null;
	book_id: number | null;
	series_id: number | null;
}

export interface AiCallDetail extends AiCall {
	prompt: string;
	response: string;
}

export function getAiUsage(): Promise<AiUsage> {
	return apiRequest<AiUsage>('/ai/usage');
}

export function listAiCalls(before?: number, limit = 20): Promise<AiCall[]> {
	const query = new URLSearchParams({ limit: String(limit) });
	if (before !== undefined) query.set('before', String(before));
	return apiRequest<AiCall[]>(`/ai/calls?${query}`);
}

export function getAiCall(id: number): Promise<AiCallDetail> {
	return apiRequest<AiCallDetail>(`/ai/calls/${id}`);
}

// --- Features --------------------------------------------------------------------------------

export type AiTaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

/** An AI feature that runs in the background. `value` is the suggestion once `ok` is true. */
export interface AiTask<T> {
	id: number;
	kind: string;
	status: AiTaskStatus;
	created_at: string;
	finished_at: string | null;
	/** `null` while it runs; `false`: the model could not help, see `error`. */
	ok: boolean | null;
	error: string | null;
	value: T | null;
}

export type AdviceConfidence = 'high' | 'medium' | 'low';

export interface ReleaseJudgement {
	release_id: number;
	match: 'same_book' | 'other_book' | 'unclear';
	fits_wish: boolean;
	reason: string;
}

/** Second opinion on the search hits of a wish (AP-101). Downloads nothing. */
export interface ReleaseAdvice {
	wish_id: number;
	recommended_release_id: number | null;
	confidence: AdviceConfidence;
	summary: string;
	judgements: ReleaseJudgement[];
	/** The hits the model saw, best first. */
	release_ids: number[];
	model: string;
	call_id: number;
}

export function isRunning(task: AiTask<unknown>): boolean {
	return task.status === 'queued' || task.status === 'running';
}

export function getAiTask<T>(id: number): Promise<AiTask<T>> {
	return apiRequest<AiTask<T>>(`/ai/tasks/${id}`);
}

export function askReleaseAdvice(wishId: number): Promise<AiTask<ReleaseAdvice>> {
	return apiRequest<AiTask<ReleaseAdvice>>(`/ai/wishes/${wishId}/release-advice`, {
		method: 'POST'
	});
}

export function lastReleaseAdvice(wishId: number): Promise<AiTask<ReleaseAdvice> | null> {
	return apiRequest<AiTask<ReleaseAdvice> | null>(`/ai/wishes/${wishId}/release-advice`);
}

export interface SeriesChoice {
	asin: string;
	name: string;
	language: Language | null;
	authors: string[];
}

export type VolumeChoice = 'next' | 'missing' | 'all' | 'positions';

/** A wish in one's own words, understood (AP-104). Wishes nothing. */
export interface WishSuggestion {
	text: string;
	/** What the model understood, in German. */
	understood: string;
	kind: 'book' | 'series' | 'author' | 'unclear';
	language: Language | null;
	/** For books and authors: what to search in the catalog. */
	query: string | null;
	/** For a series: the series Audible knows under this name, best first. */
	series: SeriesChoice[];
	volumes: VolumeChoice;
	positions: string[];
	count: number | null;
	model: string;
	call_id: number;
}

export function askWishIntent(
	text: string,
	language: Language | null
): Promise<AiTask<WishSuggestion>> {
	return apiRequest<AiTask<WishSuggestion>>('/ai/wish-intent', {
		method: 'POST',
		json: { text, language }
	});
}

export type MetadataField = 'position' | 'subtitle' | 'release_date' | 'description';

export interface FieldChange {
	field: MetadataField;
	current: string | null;
	suggested: string;
}

export interface BookSuggestion {
	book_id: number;
	title: string;
	/** The current volume number. */
	position: string | null;
	changes: FieldChange[];
	reason: string;
	/** Only addresses the web search of this advice returned. */
	sources: string[];
}

/** Volume numbers and missing fields of a series (AP-103). Changes nothing. */
export interface MetadataAdvice {
	series_id: number;
	summary: string;
	suggestions: BookSuggestion[];
	/** false: SearXNG is not set up, the model had only the catalog entries. */
	web_search: boolean;
	queries: string[];
	pages: string[];
	problems: string[];
	model: string;
	call_id: number;
}

export function askMetadataAdvice(seriesId: number): Promise<AiTask<MetadataAdvice>> {
	return apiRequest<AiTask<MetadataAdvice>>(`/ai/series/${seriesId}/metadata`, {
		method: 'POST'
	});
}

export function lastMetadataAdvice(seriesId: number): Promise<AiTask<MetadataAdvice> | null> {
	return apiRequest<AiTask<MetadataAdvice> | null>(`/ai/series/${seriesId}/metadata`);
}

export interface ChapterSuggestion {
	/** From 1, as in the chapter list. */
	index: number;
	current: string;
	suggested: string;
}

/** Names for chapters that say nothing (AP-102). Saved only through the chapter editor. */
export interface ChapterNamesAdvice {
	conversion_id: number;
	summary: string;
	confidence: AdviceConfidence;
	suggestions: ChapterSuggestion[];
	sources: string[];
	/** Chapters the suggestion was made for; if the chapters changed since, it no longer fits. */
	chapter_count: number;
	web_search: boolean;
	queries: string[];
	pages: string[];
	problems: string[];
	model: string;
	call_id: number;
}

export function askChapterNames(conversionId: number): Promise<AiTask<ChapterNamesAdvice>> {
	return apiRequest<AiTask<ChapterNamesAdvice>>(`/ai/m4b/${conversionId}/chapter-names`, {
		method: 'POST'
	});
}

export function lastChapterNames(conversionId: number): Promise<AiTask<ChapterNamesAdvice> | null> {
	return apiRequest<AiTask<ChapterNamesAdvice> | null>(`/ai/m4b/${conversionId}/chapter-names`);
}

// --- Library check (UP-26) -------------------------------------------------------------------

/** Folders per request (AP-263). */
export const libraryCheckMax = 10;

export type LibraryDoubtCode =
	'runtime' | 'language' | 'narrator' | 'abridged' | 'dramatized' | 'sources';

export interface LibraryDoubt {
	code: LibraryDoubtCode;
	/** In German, e.g. "Ordner 8:12 h, Katalog 10:30 h". */
	detail: string;
}

export interface LibraryCatalogFacts {
	book_id: number;
	edition_id: number | null;
	title: string;
	authors: string[];
	series_id: number | null;
	series: string | null;
	position: string | null;
	position_locked: boolean;
	language: Language;
	asin: string | null;
	narrators: string[];
	runtime_minutes: number | null;
	abridged: boolean | null;
	kind: 'reading' | 'audio_drama' | null;
}

export interface FolderReading {
	title: string | null;
	authors: string[];
	series: string | null;
	position: string | null;
	language: 'de' | 'en' | null;
	narrators: string[];
	abridged: boolean | null;
	dramatized: boolean | null;
	linked: 'yes' | 'no' | 'unclear' | 'none';
	queries: string[];
	reason: string;
}

export interface LibraryCandidate {
	asin: string;
	title: string;
	subtitle: string | null;
	authors: string[];
	narrators: string[];
	series: string | null;
	position: string | null;
	language: Language | null;
	runtime_minutes: number | null;
	abridged: boolean | null;
	kind: 'reading' | 'audio_drama' | null;
	release_date: string | null;
	cover_url: string | null;
	/** The edition the folder is linked to now. */
	linked: boolean;
}

export interface LibraryPositionSuggestion {
	series_id: number;
	series: string;
	book_id: number;
	current: string | null;
	suggested: string;
}

export type LibraryVerdict = 'confirmed' | 'doubtful' | 'wrong' | 'identified' | 'unknown';

/** What the model says about one book folder. Applied through the link and position endpoints. */
export interface LibraryCheckAdvice {
	library_item_id: number;
	path: string;
	folder: {
		found: boolean;
		file_names: string[];
		files: number;
		audio_files: number;
		duration_minutes: number | null;
		tags: Record<string, string>;
	};
	catalog: LibraryCatalogFacts | null;
	doubts: LibraryDoubt[];
	reading: FolderReading;
	verdict: LibraryVerdict;
	reason: string;
	candidates: LibraryCandidate[];
	/** Among `candidates`; `null` when none fits or the linked entry is right. */
	best_asin: string | null;
	confidence: AdviceConfidence | null;
	choice_reason: string | null;
	position: LibraryPositionSuggestion | null;
	problems: string[];
	/** The folder was linked to `best_asin` without a person (`library.auto_match`). */
	linked_automatically: boolean;
	model: string;
	call_ids: number[];
}

/** Check book folders with the model, one after the other. Changes nothing. */
export function askLibraryCheck(itemIds: number[]): Promise<AiTask<LibraryCheckAdvice>[]> {
	return apiRequest<AiTask<LibraryCheckAdvice>[]>('/ai/library/check', {
		method: 'POST',
		json: { item_ids: itemIds }
	});
}

/** The newest check per folder; folders never checked are missing. */
export function lastLibraryChecks(
	itemIds: number[]
): Promise<Record<string, AiTask<LibraryCheckAdvice>>> {
	if (itemIds.length === 0) return Promise.resolve({});
	const params = new URLSearchParams();
	for (const id of itemIds) params.append('item_id', String(id));
	return apiRequest<Record<string, AiTask<LibraryCheckAdvice>>>(`/ai/library/checks?${params}`);
}
