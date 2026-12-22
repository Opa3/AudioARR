import type { DownloadStage } from './activity';
import type { Language } from './catalog';
import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/imports.py. */

export type ImportStatus =
	| 'pending'
	| 'analyzing'
	| 'needs_attention'
	| 'importing'
	| 'verifying'
	| 'converting'
	| 'completed'
	| 'failed'
	| 'cancelled';

export interface ImportProblem {
	code: string;
	/** German explanation from the backend. */
	text: string;
	detail: string;
	rel_path: string;
	/** May be confirmed with `accept`. */
	overridable: boolean;
}

export interface ImportStep {
	name: string;
	status: string;
	at: string;
	message?: string;
}

export interface ImportJob {
	id: number;
	status: ImportStatus;
	wish_id: number | null;
	book_id: number | null;
	download_id: number | null;
	source_path: string;
	/** Planned or reached folder, relative to the library folder. */
	target: string | null;
	/** Block the import until fixed or, if overridable, accepted. */
	problems: ImportProblem[];
	warnings: ImportProblem[];
	accepted: string[];
	steps: ImportStep[];
	error: string | null;
	created_at: string;
	started_at: string | null;
	finished_at: string | null;
}

export interface ImportFilter {
	statuses?: readonly ImportStatus[];
	wishId?: number;
	limit?: number;
}

/** Imports that AudioARR works on right now. */
export const runningImportStatuses: readonly ImportStatus[] = [
	'pending',
	'analyzing',
	'importing',
	'verifying',
	'converting'
];

/** Imports that can be run again. */
export function canRunAgain(job: ImportJob): boolean {
	return job.status === 'needs_attention' || job.status === 'failed' || job.status === 'cancelled';
}

function json(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	};
}

export function listImports(filter: ImportFilter = {}): Promise<ImportJob[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 50) });
	for (const status of filter.statuses ?? []) params.append('status', status);
	if (filter.wishId !== undefined) params.set('wish_id', String(filter.wishId));
	return apiRequest<ImportJob[]>(`/imports?${params}`);
}

/** What the catalog says the book is. */
export interface ReviewCatalog {
	title: string;
	subtitle: string | null;
	authors: string[];
	narrators: string[];
	series: string | null;
	series_position: string | null;
	language: Language | null;
	runtime_minutes: number | null;
	abridged: boolean | null;
	asin: string | null;
}

/** What the audio files of the download are. */
export interface ReviewFound {
	files: number;
	bytes: number;
	duration_seconds: number | null;
	/** File extensions, lower case. */
	formats: string[];
	bitrate_kbps: number | null;
	/** Album or title from the tags of the first file. */
	tag_title: string | null;
	tag_language: string | null;
}

/** The search hit a download came from. */
export interface ReviewRelease {
	id: number;
	title: string;
	indexer_name: string;
	protocol: 'torrent' | 'usenet' | string;
	size_bytes: number | null;
	seeders: number | null;
	audio_format: string | null;
	bitrate_kbps: number | null;
	abridged: boolean | null;
	language: Language | null;
	info_url: string | null;
}

export interface ReviewDownload {
	id: number;
	name: string;
	client: string;
	stage: DownloadStage;
	size_bytes: number | null;
	ratio: number | null;
	seeding_seconds: number | null;
	min_seed_seconds: number | null;
	/** Seeded its minimum time (or has none): taking it away costs nothing. */
	seed_satisfied: boolean;
	completed_at: string | null;
	release: ReviewRelease | null;
}

/** Everything to decide about an import that stopped, side by side. */
export interface ImportReview {
	import_id: number;
	catalog: ReviewCatalog | null;
	found: ReviewFound | null;
	/** Found against expected runtime, `-0.46`: 46 % shorter than the catalog says. */
	runtime_deviation: number | null;
	download: ReviewDownload | null;
	/** The download is complete and sits there: another release may replace it. */
	replaceable: boolean;
}

export function getImportReview(id: number): Promise<ImportReview> {
	return apiRequest<ImportReview>(`/imports/${id}/review`);
}

/** Run again; `accept` confirms overridable problems in addition to earlier ones. */
export function runImport(id: number, accept: string[] = []): Promise<ImportJob> {
	return apiRequest<ImportJob>(`/imports/${id}/run`, json('POST', { accept }));
}

/** Import a folder below qBittorrent's download folder as the book of an open wish. */
export function importByHand(sourcePath: string, wishId: number): Promise<ImportJob> {
	return importAs(sourcePath, { wish_id: wishId });
}

/** What the release parser reads from a name. */
export interface ParsedName {
	title: string | null;
	authors: string[];
	series: string | null;
	series_position: string | null;
	language: Language | null;
	format: string | null;
	asin: string | null;
	/** `video`, `comic` or `ebook`: not an audiobook. */
	foreign_media: string | null;
}

/** An open wish whose book the name of a download fits. Only a suggestion. */
export interface ExistingSuggestion {
	wish_id: number;
	book_id: number;
	title: string;
	authors: string[];
}

export interface ExistingDownload {
	name: string;
	/** Absolute, as AudioARR sees it: the source of an import. */
	path: string;
	is_dir: boolean;
	audio_files: number;
	audio_bytes: number;
	/** Folders directly inside: many of them means a category or a series to open. */
	subfolders: number;
	/** `false`: too many files to look at all, the counts are too low. */
	complete: boolean;
	modified_at: string | null;
	parsed: ParsedName;
	/** The newest import from exactly this path. */
	last_import: ImportJob | null;
	/** One of AudioARR's own downloads, imported on its own. */
	download_id: number | null;
	suggestion: ExistingSuggestion | null;
}

export interface ExistingDownloads {
	roots: string[];
	root: string;
	folder: string;
	entries: ExistingDownload[];
	/** Entries without audio files or not audiobooks, listed with `everything`. */
	hidden: number;
	complete: boolean;
}

/** What lies in a download folder (`path`, else the first one), to import by hand. */
export function listExisting(path: string | null, everything = false): Promise<ExistingDownloads> {
	const params = new URLSearchParams();
	if (path) params.set('path', path);
	if (everything) params.set('everything', 'true');
	const query = params.size > 0 ? `?${params}` : '';
	return apiRequest<ExistingDownloads>(`/imports/existing${query}`);
}

/** The book a download is: an open wish, a book of the catalog, or an Audible edition. */
export type ImportTarget =
	{ wish_id: number } | { book_id: number; edition_id?: number } | { edition_asin: string };

/** Import a folder or file below the download folders as a book. */
export function importAs(sourcePath: string, target: ImportTarget): Promise<ImportJob> {
	return apiRequest<ImportJob>('/imports', json('POST', { source_path: sourcePath, ...target }));
}
