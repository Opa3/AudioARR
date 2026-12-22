import { API_BASE, ApiError, CSRF_COOKIE, CSRF_HEADER, apiRequest, readCookie } from './client';

/** Shapes follow backend/src/audioarr/api/v1/lists.py (UP-20). */

export type ListSource = 'goodreads' | 'goodreads_export' | 'hardcover' | 'audible';
export type ListAction = 'request' | 'watch';
export type ListItemState =
	| 'pending'
	| 'unmatched'
	| 'requested'
	| 'wished'
	| 'watched'
	| 'owned'
	| 'skipped'
	| 'ignored'
	| 'not_allowed'
	| 'limit'
	| 'failed';

export const LIST_SOURCES: ListSource[] = ['goodreads', 'goodreads_export', 'hardcover', 'audible'];
export type AudibleMarketplace = 'de' | 'us' | 'uk';
export const AUDIBLE_MARKETPLACES: AudibleMarketplace[] = ['de', 'us', 'uk'];
export const ITEM_STATES: ListItemState[] = [
	'unmatched',
	'requested',
	'wished',
	'watched',
	'owned',
	'pending',
	'limit',
	'not_allowed',
	'failed',
	'skipped',
	'ignored'
];

export interface ImportList {
	id: number;
	name: string;
	source: ListSource;
	owner: string;
	owner_name: string | null;
	action: ListAction;
	language: 'de' | 'en' | null;
	effective_language: 'de' | 'en';
	quality_profile_id: number | null;
	enabled: boolean;
	interval_hours: number;
	only_new: boolean;
	synced_at: string | null;
	sync_error: string | null;
	next_sync_at: string | null;
	syncing: boolean;
	counts: Partial<Record<ListItemState, number>>;
	removed: number;
	goodreads: { user_id: string; shelf: string; has_key: boolean; url: string } | null;
	hardcover: {
		status: number;
		list_id: number | null;
		list_name: string | null;
		has_token: boolean;
	} | null;
	export: {
		shelf: string;
		file_name: string | null;
		imported_at: string | null;
		entries: number;
	} | null;
	audible: {
		marketplace: AudibleMarketplace;
		/** A device is registered; before that the list waits for the login at Amazon. */
		connected: boolean;
		customer_name: string | null;
		device_name: string | null;
		connected_at: string | null;
	} | null;
	created_at: string;
}

export interface ListCandidate {
	asin: string;
	title: string;
	subtitle: string | null;
	authors: string[];
	narrators: string[];
	language: string | null;
	abridged: boolean | null;
	runtime_minutes: number | null;
	release_date: string | null;
	cover_url: string | null;
	series: { name: string; position: string | null }[];
}

export interface ListItem {
	id: number;
	external_id: string;
	title: string;
	authors: string[];
	isbn: string | null;
	url: string | null;
	cover_url: string | null;
	added_at: string | null;
	state: ListItemState;
	detail: string | null;
	edition_asin: string | null;
	matched_by: 'source' | 'search' | 'manual' | null;
	book_id: number | null;
	wish_id: number | null;
	wish_status: string | null;
	candidates: ListCandidate[];
	removed: boolean;
	handled_at: string | null;
}

export interface GoodreadsInput {
	link: string;
	shelf?: string | null;
}

export interface HardcoverInput {
	status: 1 | 2;
	list_id: number | null;
	list_name: string | null;
	/** Leave out to keep, `""` to remove. */
	token?: string;
}

export interface ListDraft {
	name: string;
	source: ListSource;
	owner: string;
	action: ListAction;
	language: 'de' | 'en' | '';
	quality_profile_id: number | null;
	enabled: boolean;
	interval_hours: number;
	only_new: boolean;
	goodreads_link: string;
	goodreads_shelf: string;
	hardcover_status: 1 | 2;
	hardcover_list_id: number | null;
	hardcover_list_name: string | null;
	hardcover_token: string;
	export_shelf: string;
	audible_marketplace: AudibleMarketplace;
}

export function newListDraft(): ListDraft {
	return {
		name: '',
		source: 'goodreads',
		owner: '',
		action: 'request',
		language: '',
		quality_profile_id: null,
		enabled: true,
		interval_hours: 6,
		only_new: false,
		goodreads_link: '',
		goodreads_shelf: '',
		hardcover_status: 1,
		hardcover_list_id: null,
		hardcover_list_name: null,
		hardcover_token: '',
		export_shelf: 'to-read',
		audible_marketplace: 'de'
	};
}

export function draftOfList(list: ImportList): ListDraft {
	return {
		...newListDraft(),
		name: list.name,
		source: list.source,
		owner: list.owner,
		action: list.action,
		language: list.language ?? '',
		quality_profile_id: list.quality_profile_id,
		enabled: list.enabled,
		interval_hours: list.interval_hours,
		only_new: list.only_new,
		goodreads_link: list.goodreads?.user_id ?? '',
		goodreads_shelf: list.goodreads?.shelf ?? '',
		hardcover_status: list.hardcover?.status === 2 ? 2 : 1,
		hardcover_list_id: list.hardcover?.list_id ?? null,
		hardcover_list_name: list.hardcover?.list_name ?? null,
		export_shelf: list.export?.shelf ?? 'to-read',
		audible_marketplace: list.audible?.marketplace ?? 'de'
	};
}

function sourceFields(draft: ListDraft, creating: boolean): Record<string, unknown> {
	switch (draft.source) {
		case 'goodreads':
			return draft.goodreads_link.trim()
				? {
						goodreads: {
							link: draft.goodreads_link.trim(),
							shelf: draft.goodreads_shelf.trim() || null
						}
					}
				: {};
		case 'hardcover': {
			const hardcover: Record<string, unknown> = {
				status: draft.hardcover_status,
				list_id: draft.hardcover_list_id,
				list_name: draft.hardcover_list_name
			};
			if (draft.hardcover_token.trim() || creating) hardcover.token = draft.hardcover_token.trim();
			return { hardcover };
		}
		case 'goodreads_export':
			return { export_shelf: draft.export_shelf.trim() || 'to-read' };
		case 'audible':
			// The shop is set once: the device registered there belongs to it.
			return creating ? { audible: { marketplace: draft.audible_marketplace } } : {};
		default:
			return {};
	}
}

/** The body for `POST /lists` and `POST /lists/test`. */
export function createBody(draft: ListDraft): Record<string, unknown> {
	return {
		name: draft.name.trim(),
		source: draft.source,
		owner: draft.owner || null,
		action: draft.action,
		language: draft.language || null,
		quality_profile_id: draft.quality_profile_id,
		enabled: draft.enabled,
		interval_hours: draft.interval_hours,
		only_new: draft.only_new,
		...sourceFields(draft, true)
	};
}

/** The body for `PATCH /lists/{id}`: everything but owner, source and "only new". */
export function updateBody(draft: ListDraft): Record<string, unknown> {
	return {
		name: draft.name.trim(),
		action: draft.action,
		language: draft.language || null,
		clear_language: !draft.language,
		quality_profile_id: draft.quality_profile_id,
		clear_quality_profile: draft.quality_profile_id === null,
		enabled: draft.enabled,
		interval_hours: draft.interval_hours,
		...sourceFields(draft, false)
	};
}

export function listLists(mine = false): Promise<ImportList[]> {
	return apiRequest<ImportList[]>(mine ? '/lists?mine=true' : '/lists');
}

export function getList(id: number): Promise<ImportList> {
	return apiRequest<ImportList>(`/lists/${id}`);
}

export function createList(draft: ListDraft): Promise<ImportList> {
	return apiRequest<ImportList>('/lists', { method: 'POST', json: createBody(draft) });
}

export function updateList(id: number, draft: ListDraft): Promise<ImportList> {
	return apiRequest<ImportList>(`/lists/${id}`, { method: 'PATCH', json: updateBody(draft) });
}

export function deleteList(id: number): Promise<void> {
	return apiRequest<void>(`/lists/${id}`, { method: 'DELETE' });
}

export function syncList(id: number): Promise<{ queued: boolean }> {
	return apiRequest<{ queued: boolean }>(`/lists/${id}/sync`, { method: 'POST' });
}

export interface ListTest {
	ok: boolean;
	message: string;
	entries: number;
	sample: string[];
}

export function testList(draft: ListDraft): Promise<ListTest> {
	return apiRequest<ListTest>('/lists/test', { method: 'POST', json: createBody(draft) });
}

export interface ItemQuery {
	state?: ListItemState[];
	removed?: boolean;
	offset?: number;
	limit?: number;
}

export function listItems(
	id: number,
	query: ItemQuery = {}
): Promise<{ items: ListItem[]; total: number }> {
	const params = new URLSearchParams();
	for (const state of query.state ?? []) params.append('state', state);
	if (query.removed) params.set('removed', 'true');
	if (query.offset) params.set('offset', String(query.offset));
	if (query.limit) params.set('limit', String(query.limit));
	const search = params.toString();
	return apiRequest(`/lists/${id}/items${search ? `?${search}` : ''}`);
}

export function matchItem(listId: number, itemId: number, asin: string): Promise<ListItem> {
	return apiRequest<ListItem>(`/lists/${listId}/items/${itemId}/match`, {
		method: 'POST',
		json: { asin }
	});
}

export function ignoreItem(listId: number, itemId: number): Promise<ListItem> {
	return apiRequest<ListItem>(`/lists/${listId}/items/${itemId}/ignore`, { method: 'POST' });
}

export function retryItem(listId: number, itemId: number): Promise<ListItem> {
	return apiRequest<ListItem>(`/lists/${listId}/items/${itemId}/retry`, { method: 'POST' });
}

export interface HardcoverListChoice {
	id: number;
	name: string;
	books_count: number;
}

export function hardcoverLists(
	token: string | null,
	listId: number | null = null
): Promise<HardcoverListChoice[]> {
	return apiRequest<HardcoverListChoice[]>('/lists/hardcover/lists', {
		method: 'POST',
		json: { token: token || null, list_id: listId }
	});
}

/** Step 1 of connecting the Audible wishlist: the Amazon login to open in the browser. */
export function audibleLogin(id: number): Promise<{ url: string }> {
	return apiRequest<{ url: string }>(`/lists/${id}/audible/login`, { method: 'POST' });
}

/** Step 2: the address the browser ended on after the login. */
export function audibleConnect(id: number, url: string): Promise<ImportList> {
	return apiRequest<ImportList>(`/lists/${id}/audible/connect`, {
		method: 'POST',
		json: { url }
	});
}

/** Upload a Goodreads export (the CSV file as it is) into a list of that source. */
export async function uploadExport(
	id: number,
	file: File
): Promise<{ entries: number; added: number; removed: number }> {
	const headers: Record<string, string> = {
		Accept: 'application/json',
		'Content-Type': 'text/csv'
	};
	const csrf = readCookie(CSRF_COOKIE);
	if (csrf) headers[CSRF_HEADER] = csrf;
	let response: Response;
	try {
		response = await fetch(
			`${API_BASE}/lists/${id}/import?file_name=${encodeURIComponent(file.name)}`,
			{ method: 'POST', body: file, headers }
		);
	} catch {
		throw new ApiError(null);
	}
	const body: unknown = await response.json().catch(() => undefined);
	if (!response.ok) throw new ApiError(response.status, body);
	return body as { entries: number; added: number; removed: number };
}
