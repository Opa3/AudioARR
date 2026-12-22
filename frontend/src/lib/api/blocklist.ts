import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/blocklist.py. */

export interface Block {
	id: number;
	/** Release name as the indexer lists it. */
	title: string;
	indexer_name: string;
	reason: string;
	wish_id: number | null;
	book_id: number | null;
	book_title: string | null;
	release_id: number | null;
	download_id: number | null;
	created_by: string;
	created_at: string;
}

export interface BlockFilter {
	wishId?: number;
	bookId?: number;
	limit?: number;
	offset?: number;
}

/** Newest first. */
export function listBlocks(filter: BlockFilter = {}): Promise<Block[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 100) });
	if (filter.wishId !== undefined) params.set('wish_id', String(filter.wishId));
	if (filter.bookId !== undefined) params.set('book_id', String(filter.bookId));
	if (filter.offset) params.set('offset', String(filter.offset));
	return apiRequest<Block[]>(`/blocklist?${params}`);
}

/** Block a search hit by hand. Blocking it again returns the same block. */
export function blockRelease(releaseId: number, reason?: string): Promise<Block> {
	return apiRequest<Block>('/blocklist', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(reason ? { release_id: releaseId, reason } : { release_id: releaseId })
	});
}

/** Allow the release again; the next search can pick it. */
export function unblock(id: number): Promise<void> {
	return apiRequest<void>(`/blocklist/${id}`, { method: 'DELETE' });
}
