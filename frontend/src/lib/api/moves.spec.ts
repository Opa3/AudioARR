import { afterEach, describe, expect, it, vi } from 'vitest';
import { canPropose, planMoves, runBusy, startMoves, undoRun, type Move, type Run } from './moves';
import type { ReviewItem } from './review';

function stubFetch(body: unknown = {}): ReturnType<typeof vi.fn> {
	const fetchMock = vi.fn(
		async () =>
			new Response(JSON.stringify(body), {
				status: 200,
				headers: { 'Content-Type': 'application/json' }
			})
	);
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

afterEach(() => {
	vi.unstubAllGlobals();
});

function item(overrides: Partial<ReviewItem> = {}): ReviewItem {
	return {
		library_item_id: 1,
		path: 'Jordan/Rad/01 - Schatten',
		expected_path: 'Jordan/Rad (DE)/01 - Schatten',
		status: 'misplaced',
		sure: true,
		findings: [],
		identity: null,
		book_id: null,
		managed: false,
		new: false,
		abs_item_id: null,
		ignored: false,
		ignored_by: null,
		approved: false,
		checked_at: '2026-11-19T18:00:00Z',
		...overrides
	};
}

function move(overrides: Partial<Move> = {}): Move {
	return {
		id: 1,
		run_id: 'r1',
		library_item_id: 1,
		book_id: null,
		from_path: 'a',
		to_path: 'b',
		status: 'done',
		error_code: null,
		error: null,
		warnings: [],
		created_dirs: [],
		removed_dirs: [],
		files: 1,
		linked_files: 0,
		abs_item_id: null,
		abs_state: 'kept',
		undo_of: null,
		auto: false,
		requested_by: 'alex',
		started_at: null,
		finished_at: null,
		created_at: '2026-11-19T18:00:00Z',
		...overrides
	};
}

function run(moves: Move[]): Run {
	return {
		run_id: 'r1',
		requested_by: 'alex',
		auto: false,
		undo: false,
		created_at: '2026-11-19T18:00:00Z',
		finished_at: null,
		total: moves.length,
		counts: {},
		can_undo: 0,
		moves,
		refused: []
	};
}

describe('what can be moved', () => {
	it('offers books with a proposal elsewhere', () => {
		expect(canPropose(item())).toBe(true);
		expect(canPropose(item({ status: 'review' }))).toBe(true);
	});

	it('leaves out books without one', () => {
		expect(canPropose(item({ status: 'ok' }))).toBe(false);
		expect(canPropose(item({ status: 'unidentified', expected_path: null }))).toBe(false);
		expect(canPropose(item({ status: 'review', expected_path: null }))).toBe(false);
		expect(canPropose(item({ expected_path: 'Jordan/Rad/01 - Schatten' }))).toBe(false);
	});
});

describe('runs', () => {
	it('are busy while moves are open or Audiobookshelf is still looking', () => {
		expect(runBusy(run([move({ status: 'pending' })]))).toBe(true);
		expect(runBusy(run([move({ status: 'moving' })]))).toBe(true);
		expect(runBusy(run([move({ abs_state: 'waiting' })]))).toBe(true);
		expect(runBusy(run([move({ abs_state: 'scan' })]))).toBe(true);
	});

	it('are settled once everything has an outcome', () => {
		expect(runBusy(run([move(), move({ status: 'failed', abs_state: null })]))).toBe(false);
		expect(runBusy(run([move({ abs_state: 'not_found' })]))).toBe(false);
	});
});

describe('requests', () => {
	it('send the picked books for the dry run and the run', async () => {
		const fetchMock = stubFetch({ steps: [], movable: 0, refused: 0 });
		await planMoves([3, 5]);
		await startMoves([3]);
		const [planUrl, planInit] = fetchMock.mock.calls[0] as [string, RequestInit];
		expect(planUrl).toBe('/api/v1/library/moves/plan');
		expect(planInit.method).toBe('POST');
		expect(JSON.parse(String(planInit.body))).toEqual({ item_ids: [3, 5] });
		const [startUrl, startInit] = fetchMock.mock.calls[1] as [string, RequestInit];
		expect(startUrl).toBe('/api/v1/library/moves');
		expect(JSON.parse(String(startInit.body))).toEqual({ item_ids: [3] });
	});

	it('undo a whole run or single moves', async () => {
		const fetchMock = stubFetch({});
		await undoRun('abc');
		await undoRun('abc', [7]);
		const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
		expect(url).toBe('/api/v1/library/moves/runs/abc/undo');
		expect(JSON.parse(String(init.body))).toEqual({ move_ids: null });
		const [, second] = fetchMock.mock.calls[1] as [string, RequestInit];
		expect(JSON.parse(String(second.body))).toEqual({ move_ids: [7] });
	});
});
