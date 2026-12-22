import type { BookSummary, EditionKind, Language, WishStatus } from './catalog';
import { apiRequest } from './client';
import type { Download } from './activity';
import type { Question } from './questions';

/** Shapes follow backend/src/audioarr/api/v1/wishes.py, releases.py and schemas.py. */

export type WishAction =
	| 'search'
	| 'pick_release'
	| 'decide'
	| 'retry'
	| 'cancel'
	| 'approve'
	| 'reject'
	| 'accept_fallback'
	| 'decline_fallback';

/** A book by id, title and language. */
export interface BookRef {
	id: number;
	title: string;
	language: Language;
}

/** The same work in the fallback language (settings, "Ausweichsprache"). */
export interface WishFallback {
	/** `suggested`: named by the AI, waits for a person. `ready`: searched without a hit. */
	state: 'suggested' | 'ready';
	book: BookRef;
}

/**
 * Only this version fulfils a wish, whatever its quality profile says. `any`: abridged is fine
 * too, unabridged still wins (what "Ja, gekürzt" on a question sets).
 */
export type WishVersion = 'unabridged' | 'abridged' | 'any';

/** What a wish falls back to without a release: never, or the edition in this language. */
export type FallbackChoice = 'none' | Language;

/** What the person asking chose with the request. The search follows all but the note. */
export interface WishOptions {
	/** A few words for whoever approves the wish or picks a release by hand. */
	note?: string | null;
	/** `null`: the quality profile decides about abridged releases. */
	wanted_version?: WishVersion | null;
	/** A release that names other narrators is not taken. */
	wanted_narrator?: string | null;
	/** `null`: the fallback language of the settings applies. */
	fallback_language?: FallbackChoice | null;
}

export interface Wish extends WishOptions {
	id: number;
	status: WishStatus;
	/** German plain text from the backend. */
	status_message: string | null;
	language: Language;
	book: BookSummary | null;
	series: { id: number; name: string; language: Language } | null;
	edition_id: number | null;
	parent_id: number | null;
	quality_profile_id: number | null;
	requested_by: string | null;
	last_searched_at: string | null;
	fulfilled_at: string | null;
	created_at: string;
	updated_at: string;
	/** What can be done now. The UI offers exactly these buttons. */
	actions: WishAction[];
	/** Volumes of a series wish in reading order. */
	volumes: Wish[];
	/** Upgrade: the book is in the library, the wish looks for a better release. */
	replaces: ReplacedItem | null;
	/** Where the request stands, for everyone who may see it. */
	progress?: RequestProgress | null;
	/** "Notify me" of the person asking (AP-192). Only on top wishes. */
	notify_me?: boolean | null;
	/** Admins: what the wish falls back to while its book finds no release. */
	fallback?: WishFallback | null;
	/** The wish took the fallback: the book wished first. `book` is the other edition. */
	preferred_book?: BookRef | null;
	/**
	 * The open question about this wish, else the latest answered one while its answer can still
	 * be changed. Only in the answers of `/wishes` and to questions; volumes carry their own.
	 */
	question?: Question | null;
}

/** Stages of a request in order (docs/oberflaeche.md#stand-einer-anfrage). */
export type RequestStage =
	| 'awaiting_approval'
	| 'searching'
	| 'downloading'
	| 'importing'
	| 'converting'
	| 'available'
	| 'rejected'
	| 'cancelled';

export type RequestHint =
	| 'waiting_for_release'
	| 'not_found'
	| 'stalled'
	| 'queued'
	| 'paused'
	| 'waiting_turn'
	| 'admin_checking'
	| 'failed';

/** Volumes of a series request per stage; `total` leaves out rejected and cancelled ones. */
export interface VolumeCounts {
	total: number;
	available: number;
	converting: number;
	importing: number;
	downloading: number;
	searching: number;
	awaiting_approval: number;
	problems: number;
}

/** Shape of `RequestProgressOut` in backend/src/audioarr/api/v1/schemas.py. */
export interface RequestProgress {
	stage: RequestStage;
	hint: RequestHint | null;
	/** Download or M4B conversion, 0 to 100. */
	percent: number | null;
	eta_seconds: number | null;
	next_search_at: string | null;
	release_date: string | null;
	/** The book (series: the series) in Audiobookshelf, once available. */
	library_url: string | null;
	volumes: VolumeCounts | null;
}

/** The library item an upgrade wish replaces. */
export interface ReplacedItem {
	library_item_id: number;
	path: string;
	/** For example "MP3, 64 kbit/s". */
	quality: string;
}

export type NewWish = (
	| { edition_asin: string; pin_edition?: boolean }
	| { series_asin: string; monitor?: boolean }
	/** ``upgrade``: the book is in the library, look for a better release and replace it. */
	| { book_id: number; upgrade?: boolean }
	| { series_id: number; monitor?: boolean }
) &
	WishOptions & {
		/** On behalf of this login (needs `manage_requests`, AP-181): it counts for them. */
		requested_for?: string;
		/**
		 * The request app offers "Rückgängig" for a moment (`undoWish`): the first search and the
		 * messages about the request wait a little. Only for an own request of a person who logs in.
		 */
		undoable?: boolean;
	};

/** Each wish on its own: one that cannot be decided does not stop the others. */
export interface BulkResult {
	done: number[];
	failed: { wish_id: number; message: string }[];
}

/** Why a wish needs attention: its import stopped, its download needs a person, or it failed. */
export type WishCause = 'import' | 'download' | 'failed';

export interface WishCauses {
	/** Wishes (books and series) per cause. A series counts for every cause of its volumes. */
	by_cause: Record<WishCause, number>;
}

export interface WishSummary {
	/** Wishes (books and series) that wait for approval. */
	awaiting_approval: number;
	/** Wishes (books and series) with a question that waits for the person who asked, without
	 * "Geht gerade nicht". */
	asked: number;
	/** Wishes waiting for approval whose question in own words the person answered: an admin
	 * decides now. */
	answered: number;
	/** Wishes waiting for approval that wait for an admin, not for an answer of the person. */
	to_decide: number;
}

/** How many wishes (books and series, not their volumes) stand in which status. */
export interface WishCounts {
	total: number;
	by_status: Record<WishStatus, number>;
}

export interface OwnWishSummary {
	/** Own wishes (books and series, not their volumes) that are still being worked on. */
	open: number;
	/** Own wishes that arrived since the person last looked (`markMineSeen`); a series once. */
	fresh: number;
	/** Questions about the own requests and their volumes that wait for an answer. */
	questions: number;
}

export interface Edition {
	id: number;
	asin: string | null;
	title: string;
	subtitle: string | null;
	language: Language;
	abridged: boolean | null;
	kind: EditionKind;
	narrators: string[];
	runtime_minutes: number | null;
	release_date: string | null;
	publisher: string | null;
	cover_url: string | null;
}

/** What a waiting wish can be changed to (AP-181). */
export interface WishChoices {
	/** Editions of the book; empty for a series wish. */
	editions: Edition[];
	quality_profiles: { id: number; name: string; is_default: boolean }[];
}

/** Changes before approval. Only the fields given change. */
export interface WishChange {
	/** The book of this edition instead, for example in the other language. */
	edition_asin?: string;
	/** With `edition_asin`: only this edition. */
	pin_edition?: boolean;
	/** Only this edition of the book; `null`: any edition. */
	edition_id?: number | null;
	/** `null`: the default profile. */
	quality_profile_id?: number | null;
	/** `null`: the quality profile decides about abridged releases. */
	wanted_version?: WishVersion | null;
	/** `null`: any narrator. */
	wanted_narrator?: string | null;
}

export const openStatuses: readonly WishStatus[] = [
	'awaiting_approval',
	'pending',
	'searching',
	'not_found',
	'downloading',
	'importing',
	'needs_attention',
	'converting'
];

export type AudioFormat = 'm4b' | 'm4a' | 'mp3' | 'flac' | 'opus' | 'ogg' | 'other';

export interface ScorePart {
	points: number;
	reason: string;
}

/** A search hit of a wish. */
export interface Release {
	id: number;
	wish_id: number | null;
	indexer_name: string;
	/** Usenet hits are loaded by SABnzbd, torrents by qBittorrent. */
	protocol: 'torrent' | 'usenet';
	title: string;
	size_bytes: number | null;
	published_at: string | null;
	seeders: number | null;
	leechers: number | null;
	grabs: number | null;
	freeleech: boolean;
	info_url: string | null;
	language: Language | null;
	abridged: boolean | null;
	kind: EditionKind | null;
	audio_format: AudioFormat | null;
	bitrate_kbps: number | null;
	score: number | null;
	/** 0 to 1: how sure it is the wanted book. From 0.9 it may be picked without asking. */
	confidence: number;
	accepted: boolean;
	rejections: string[];
	reasons: ScorePart[];
	/** AudioARR started a download of this release. */
	downloaded: boolean;
	/** A collection release: the volume positions in it, empty when the name gives none. */
	pack?: string[] | null;
	/** Not for the wished book: the same work in this language. Downloading it switches the wish. */
	fallback_language?: Language | null;
}

function json(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	};
}

/** Which wishes a list or a count is about. */
export interface WishScope {
	/** One person; needs `view_requests` or `manage_requests`. */
	requestedBy?: string | null;
	/** Text in the title, the author, the series or the name of who asked. */
	text?: string | null;
}

function scopeParams(params: URLSearchParams, { requestedBy, text }: WishScope): void {
	if (requestedBy) params.set('requested_by', requestedBy);
	if (text?.trim()) params.set('q', text.trim());
}

/**
 * Newest first. Portal users get their own wishes only; with `view_requests` or
 * `manage_requests` `requestedBy` filters for one person. `sort: 'urgency'` puts first what
 * waits for approval, then what needs a decision, then what is being worked on.
 */
export function listWishes(
	statuses: readonly WishStatus[] = [],
	{
		sort,
		cause,
		limit = 500,
		...scope
	}: WishScope & { sort?: 'newest' | 'urgency'; cause?: WishCause | null; limit?: number } = {}
): Promise<Wish[]> {
	const params = new URLSearchParams({ limit: String(limit) });
	for (const status of statuses) params.append('status', status);
	scopeParams(params, scope);
	if (sort) params.set('sort', sort);
	if (cause) params.set('cause', cause);
	return apiRequest<Wish[]>(`/wishes?${params}`);
}

/** How many wishes need attention for which cause, for the same people and text as the list. */
export function wishCauses(scope: WishScope = {}): Promise<WishCauses> {
	const params = new URLSearchParams();
	scopeParams(params, scope);
	const query = params.toString();
	return apiRequest<WishCauses>(query ? `/wishes/causes?${query}` : '/wishes/causes');
}

/** Counts per status for the same people and the same text as the list. */
export function countWishes(scope: WishScope = {}): Promise<WishCounts> {
	const params = new URLSearchParams();
	scopeParams(params, scope);
	const query = params.toString();
	return apiRequest<WishCounts>(query ? `/wishes/counts?${query}` : '/wishes/counts');
}

/** Counts for the navigation of the admin area. */
export function wishSummary(): Promise<WishSummary> {
	return apiRequest<WishSummary>('/wishes/summary');
}

/** Counts of the own wishes, for the navigation of the request app. */
export function ownWishSummary(): Promise<OwnWishSummary> {
	return apiRequest<OwnWishSummary>('/wishes/mine');
}

/** The person looked at their requests: what arrived until now leaves `fresh`. */
export function markMineSeen(): Promise<void> {
	return apiRequest<void>('/wishes/mine/seen', { method: 'POST' });
}

export function getWish(id: number): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}`);
}

export function createWish(wish: NewWish): Promise<Wish> {
	return apiRequest<Wish>('/wishes', json('POST', wish));
}

/** Portal users: withdraw the own request as long as nothing is downloaded (409 after that). */
export function cancelWish(id: number): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}`, { method: 'DELETE' });
}

/**
 * Take back the own request right after making it ("Rückgängig", 30 seconds): it goes as if it
 * had never been made. 409 with a message when that is no longer possible.
 */
export function undoWish(id: number): Promise<void> {
	return apiRequest<void>(`/wishes/${id}/undo`, { method: 'POST' });
}

/** Take back the own withdrawal within 30 seconds: the request stands where it stood. 409 after that. */
export function restoreWish(id: number): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}/restore`, { method: 'POST' });
}

export function retryWish(id: number): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}/retry`, { method: 'POST' });
}

/** Admins: approve the wish of a portal user, the search starts. */
export function approveWish(id: number): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}/approve`, { method: 'POST' });
}

/** Admins: turn the wish of a portal user down. The reason is shown to them. */
export function rejectWish(id: number, reason?: string): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}/reject`, json('POST', { reason: reason || null }));
}

/** Admins: take or refuse the edition in the fallback language the AI suggested. */
export function decideFallback(id: number, accept: boolean): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}/fallback`, json('POST', { accept }));
}

/** Approve several wishes at once (AP-181). */
export function approveWishes(ids: number[]): Promise<BulkResult> {
	return apiRequest<BulkResult>('/wishes/approve', json('POST', { ids }));
}

/** Try several wishes again at once: failed or cancelled ones, and imports that stopped. */
export function retryWishes(ids: number[]): Promise<BulkResult> {
	return apiRequest<BulkResult>('/wishes/retry', json('POST', { ids }));
}

/** Cancel several open wishes at once. The server insists on `confirm`. */
export function cancelWishes(ids: number[]): Promise<BulkResult> {
	return apiRequest<BulkResult>('/wishes/cancel', json('POST', { ids, confirm: true }));
}

/** Turn several wishes down at once, with one optional reason. */
export function rejectWishes(ids: number[], reason?: string): Promise<BulkResult> {
	return apiRequest<BulkResult>('/wishes/reject', json('POST', { ids, reason: reason || null }));
}

export function getWishChoices(id: number): Promise<WishChoices> {
	return apiRequest<WishChoices>(`/wishes/${id}/choices`);
}

/** Change a wish before approval: book or edition, language, quality profile, version, narrator. */
export function changeWish(id: number, change: WishChange): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${id}`, json('PATCH', change));
}

export function listReleases(wishId: number): Promise<Release[]> {
	return apiRequest<Release[]>(`/wishes/${wishId}/releases`);
}

/** Search Prowlarr now. Returns all hits of the wish, best first, and picks nothing. */
export function searchReleases(wishId: number, query?: string): Promise<Release[]> {
	return apiRequest<Release[]>(`/wishes/${wishId}/search`, json('POST', query ? { query } : {}));
}

/**
 * Download this release for its wish, picked by hand. `replace`: a finished download of the wish
 * waits for a decision about its import, and this release takes its place (the old one is
 * blocked and, where that is safe, removed).
 */
export function grabRelease(releaseId: number, replace = false): Promise<Download> {
	return apiRequest<Download>(
		`/releases/${releaseId}/grab`,
		replace
			? {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ replace: true })
				}
			: { method: 'POST' }
	);
}

/** Title of a wish: the book, or the series for a series wish. */
export function wishTitle(wish: Wish): string {
	return wish.book?.title ?? wish.series?.name ?? `#${wish.id}`;
}

export function isOpen(status: WishStatus): boolean {
	return openStatuses.includes(status);
}
