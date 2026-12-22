import { apiRequest } from './client';
import type { ReviewItem } from './review';

/** Shapes follow backend/src/audioarr/api/v1/library_moves.py (UP-25). */

export const moveCodes = [
	'source_missing',
	'target_exists',
	'unsafe_path',
	'other_filesystem',
	'no_permission',
	'busy',
	'duplicate_target',
	'not_proposed',
	'io_error'
] as const;
export type MoveCode = (typeof moveCodes)[number];
export type MoveWarning = 'linked_files' | 'unsure' | 'ignored';

export type MoveStatus = 'pending' | 'moving' | 'done' | 'failed' | 'undone';
export type AbsState =
	'scan' | 'waiting' | 'kept' | 'found' | 'new_item' | 'not_found' | 'not_checked';

export interface MoveNote {
	code: MoveCode | MoveWarning;
	detail: string;
}

export interface MoveStep {
	library_item_id: number;
	source: string;
	target: string;
	can_move: boolean;
	problems: MoveNote[];
	warnings: MoveNote[];
	/** Folders the move creates (author, series). */
	create: string[];
	files: number;
	/** Hardlinks, usually of a download that is still seeding. A rename keeps them. */
	linked_files: number;
}

export interface MovePlan {
	steps: MoveStep[];
	movable: number;
	refused: number;
}

export interface Move {
	id: number;
	run_id: string;
	library_item_id: number | null;
	book_id: number | null;
	from_path: string;
	to_path: string;
	status: MoveStatus;
	error_code: MoveCode | null;
	error: string | null;
	warnings: MoveNote[];
	created_dirs: string[];
	removed_dirs: string[];
	files: number;
	linked_files: number;
	abs_item_id: string | null;
	abs_state: AbsState | null;
	undo_of: number | null;
	auto: boolean;
	requested_by: string;
	started_at: string | null;
	finished_at: string | null;
	created_at: string;
}

export interface RunSummary {
	run_id: string;
	requested_by: string;
	auto: boolean;
	/** The run moves books back. */
	undo: boolean;
	created_at: string;
	/** `null` while moves are open. */
	finished_at: string | null;
	total: number;
	counts: Partial<Record<MoveStatus, number>>;
	/** Moves that are done and can be moved back. */
	can_undo: number;
}

export interface Run extends RunSummary {
	moves: Move[];
	/** Books of the request that were left out, with the reason. */
	refused: MoveStep[];
}

export interface RunPage {
	runs: RunSummary[];
	total: number;
}

/** Dry run: what would happen with these books. Changes nothing. */
export function planMoves(itemIds: number[]): Promise<MovePlan> {
	return apiRequest<MovePlan>('/library/moves/plan', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ item_ids: itemIds })
	});
}

/** Move these books. The server plans again and leaves out what may not be moved now. */
export function startMoves(itemIds: number[]): Promise<Run> {
	return apiRequest<Run>('/library/moves', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ item_ids: itemIds })
	});
}

export function listRuns(limit = 20, offset = 0): Promise<RunPage> {
	const params = new URLSearchParams({ limit: String(limit) });
	if (offset) params.set('offset', String(offset));
	return apiRequest<RunPage>(`/library/moves/runs?${params}`);
}

export function getRun(runId: string): Promise<Run> {
	return apiRequest<Run>(`/library/moves/runs/${encodeURIComponent(runId)}`);
}

/** Move the books of a run back, as a new run. */
export function undoRun(runId: string, moveIds?: number[]): Promise<Run> {
	return apiRequest<Run>(`/library/moves/runs/${encodeURIComponent(runId)}/undo`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ move_ids: moveIds ?? null })
	});
}

/** Whether the review page offers to move this book: it has a proposal elsewhere. */
export function canPropose(item: ReviewItem): boolean {
	return (
		(item.status === 'misplaced' || item.status === 'review') &&
		item.expected_path !== null &&
		item.expected_path !== item.path
	);
}

/** Moves are open, or Audiobookshelf has not shown all moved books yet: worth asking again. */
export function runBusy(run: Run): boolean {
	return run.moves.some(
		(move) =>
			move.status === 'pending' ||
			move.status === 'moving' ||
			(move.status === 'done' && (move.abs_state === 'scan' || move.abs_state === 'waiting'))
	);
}
