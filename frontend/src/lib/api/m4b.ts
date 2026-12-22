import type { Language } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/m4b.py (docs/m4b.md). */

export type M4bStatus =
	| 'pending'
	| 'waiting'
	| 'review'
	| 'encoding'
	| 'verifying'
	| 'completed'
	| 'skipped'
	| 'failed'
	| 'cancelled';

export type ChapterSource = 'embedded' | 'files' | 'catalog' | 'numbered' | 'manual';

/** What merges: Audiobookshelf's encoder or AudioARR's own ffmpeg pipeline (AP-079). */
export type M4bEngine = 'audiobookshelf' | 'ffmpeg';

export type AudioFormat = 'm4b' | 'm4a' | 'mp3' | 'flac' | 'opus' | 'ogg' | 'other';

export interface ConversionStep {
	name: string;
	status: string;
	at: string;
	message?: string;
}

export interface Conversion {
	id: number;
	status: M4bStatus;
	/** Current state, German plain text from the backend. */
	message: string | null;
	error: string | null;
	abs_item_id: string;
	import_job_id: number | null;
	library_item_id: number | null;
	book_id: number | null;
	rel_path: string | null;
	engine: M4bEngine;
	/** `copy`: AAC joined without encoding. `encode`: encoded again to AAC. */
	mode: 'copy' | 'encode' | null;
	encode_options: { codec?: string; bitrate?: string; channels?: number } | null;
	progress: number | null;
	chapter_count: number | null;
	chapter_source: ChapterSource | null;
	chapters_confirmed: boolean;
	allow_reencode: boolean;
	requested_by: string;
	steps: ConversionStep[];
	result: { problems?: string[]; files?: string[] } | null;
	wait_until: string | null;
	created_at: string;
	started_at: string | null;
	encode_started_at: string | null;
	finished_at: string | null;
}

export interface Chapter {
	/** From 1. */
	index: number;
	/** Seconds from the start of the book. */
	start: number;
	end: number;
	title: string;
	/** The name says nothing beyond a number. */
	generic: boolean;
}

export interface ChapterList {
	conversion_id: number;
	status: M4bStatus;
	source: ChapterSource;
	confirmed: boolean;
	/** Names can be changed now (not while Audiobookshelf encodes). */
	editable: boolean;
	duration: number;
	language: Language | null;
	all_generic: boolean;
	chapters: Chapter[];
	/** What the names may refer to, for example in an AI suggestion. */
	book: {
		title: string | null;
		subtitle: string | null;
		authors: string[];
		narrators: string[];
		series: string | null;
		position: string | null;
		language: Language | null;
		asin: string | null;
	};
}

export interface ConversionFilter {
	importJobId?: number;
	bookId?: number;
	statuses?: readonly M4bStatus[];
	/** Only those started by a person (`true`) or only automatic ones (`false`). */
	byHand?: boolean;
	limit?: number;
}

/** A book of the library with several audio files and no running or finished conversion. */
export interface Candidate {
	library_item_id: number;
	rel_path: string;
	title: string;
	authors: string[];
	series: string | null;
	/** AudioARR imported it; otherwise it is from the existing library. */
	managed: boolean;
	book_id: number | null;
	file_count: number;
	audio_format: AudioFormat | null;
	size_bytes: number | null;
	last_conversion: {
		id: number;
		status: M4bStatus;
		message: string | null;
		error: string | null;
	} | null;
}

export interface CandidateList {
	total: number;
	items: Candidate[];
	/** At most this many books per dry run or start. */
	max_group: number;
}

export interface CandidateFilter {
	q?: string;
	format?: AudioFormat;
	managed?: boolean;
	limit?: number;
	offset?: number;
}

/** What a merge would do with one book (dry run). */
export interface PlanEntry {
	library_item_id: number;
	rel_path: string;
	title: string;
	engine: M4bEngine;
	/** `blocked`: cannot start, `reason` says why. `skip`: nothing to merge or not allowed. */
	action: 'copy' | 'encode' | 'skip' | 'blocked';
	reason: string;
	files: number;
	codecs: string[];
	source_bytes: number;
	needed_bytes: number;
	/** Audio files sharing their data with another file, usually a seeded download. */
	linked_files: number;
	/** Audiobookshelf's encoder: the first file gets its own copy first. */
	copies_first: boolean;
	chapters: number | null;
	chapter_source: ChapterSource | null;
	all_generic: boolean | null;
	active_conversion_id: number | null;
}

export interface Plan {
	entries: PlanEntry[];
	free_bytes: number | null;
	needed_bytes: number;
	fits: boolean;
}

export interface GroupStart {
	started: Conversion[];
	refused: { library_item_id: number; reason: string }[];
}

export interface GroupOptions {
	allowReencode?: boolean;
	/** `undefined`: as the settings say. */
	engine?: M4bEngine;
}

/** Books of the dry run that would really be merged. */
export function mergeable(plan: Plan): PlanEntry[] {
	return plan.entries.filter((entry) => entry.action === 'copy' || entry.action === 'encode');
}

/** Conversions AudioARR works on or waits with. */
export const activeM4bStatuses: readonly M4bStatus[] = [
	'pending',
	'waiting',
	'review',
	'encoding',
	'verifying'
];

/** Conversions that can start again now. */
export function canRetry(conversion: Conversion): boolean {
	return ['failed', 'cancelled', 'skipped', 'waiting'].includes(conversion.status);
}

export function canCancel(conversion: Conversion): boolean {
	return activeM4bStatuses.includes(conversion.status);
}

/** Whether a book needs no new conversion: one runs, waits or is done. */
export function hasConversion(conversions: readonly Conversion[]): boolean {
	return conversions.some(
		(conversion) => conversion.status === 'completed' || canCancel(conversion)
	);
}

/** Position in the book as h:mm:ss (or m:ss below an hour). */
export function chapterTime(seconds: number): string {
	const total = Math.max(0, Math.floor(seconds));
	const hours = Math.floor(total / 3600);
	const minutes = Math.floor((total % 3600) / 60);
	const rest = String(total % 60).padStart(2, '0');
	return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`;
}

/** Names to send: the edited ones, trimmed. `null` while one is empty. */
export function namesToSave(titles: readonly string[]): string[] | null {
	const trimmed = titles.map((title) => title.trim());
	return trimmed.every((title) => title.length > 0) ? trimmed : null;
}

function json(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	};
}

/** Newest first. */
export function listConversions(filter: ConversionFilter = {}): Promise<Conversion[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 20) });
	if (filter.importJobId !== undefined) params.set('import_job_id', String(filter.importJobId));
	if (filter.bookId !== undefined) params.set('book_id', String(filter.bookId));
	if (filter.byHand !== undefined) params.set('by_hand', String(filter.byHand));
	for (const status of filter.statuses ?? []) params.append('status', status);
	return apiRequest<Conversion[]>(`/m4b/conversions?${params}`);
}

/** Merge the book now, whatever the timing setting says. */
export function startConversion(bookId: number, allowReencode = false): Promise<Conversion> {
	return apiRequest<Conversion>(
		'/m4b/conversions',
		json('POST', { book_id: bookId, allow_reencode: allowReencode })
	);
}

export function retryConversion(
	id: number,
	allowReencode?: boolean,
	engine?: M4bEngine
): Promise<Conversion> {
	const body: Record<string, unknown> = {};
	if (allowReencode !== undefined) body.allow_reencode = allowReencode;
	if (engine !== undefined) body.engine = engine;
	return apiRequest<Conversion>(`/m4b/conversions/${id}/retry`, json('POST', body));
}

export function cancelConversion(id: number): Promise<Conversion> {
	return apiRequest<Conversion>(`/m4b/conversions/${id}/cancel`, { method: 'POST' });
}

export function getChapters(id: number): Promise<ChapterList> {
	return apiRequest<ChapterList>(`/m4b/conversions/${id}/chapters`);
}

/** Confirmed names, one per chapter in order. The timing stays. */
export function renameChapters(id: number, titles: string[]): Promise<ChapterList> {
	return apiRequest<ChapterList>(`/m4b/conversions/${id}/chapters`, json('PUT', { titles }));
}

/** Multi-file books of the library, by folder. */
export function listCandidates(filter: CandidateFilter = {}): Promise<CandidateList> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 100) });
	if (filter.q) params.set('q', filter.q);
	if (filter.format) params.set('format', filter.format);
	if (filter.managed !== undefined) params.set('managed', String(filter.managed));
	if (filter.offset) params.set('offset', String(filter.offset));
	return apiRequest<CandidateList>(`/m4b/library?${params}`);
}

function groupBody(ids: readonly number[], options: GroupOptions): Record<string, unknown> {
	const body: Record<string, unknown> = {
		library_item_ids: [...ids],
		allow_reencode: options.allowReencode ?? false
	};
	if (options.engine) body.engine = options.engine;
	return body;
}

/** Dry run: what a merge would do with each book. Changes nothing. */
export function planGroup(ids: readonly number[], options: GroupOptions = {}): Promise<Plan> {
	return apiRequest<Plan>('/m4b/library/plan', json('POST', groupBody(ids, options)));
}

/** Start one book or a small group; they run one after the other. */
export function convertGroup(
	ids: readonly number[],
	options: GroupOptions = {}
): Promise<GroupStart> {
	return apiRequest<GroupStart>('/m4b/library/convert', json('POST', groupBody(ids, options)));
}
