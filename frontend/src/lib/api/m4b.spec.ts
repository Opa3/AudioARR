import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	canCancel,
	canRetry,
	chapterTime,
	convertGroup,
	hasConversion,
	listCandidates,
	listConversions,
	mergeable,
	namesToSave,
	planGroup,
	retryConversion,
	type Conversion,
	type PlanEntry
} from './m4b';

function stubFetch(body: unknown = []): ReturnType<typeof vi.fn> {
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

function entry(action: PlanEntry['action']): PlanEntry {
	return {
		library_item_id: 1,
		rel_path: 'A/B',
		title: 'B',
		engine: 'audiobookshelf',
		action,
		reason: '',
		files: 3,
		codecs: ['AAC'],
		source_bytes: 3,
		needed_bytes: 3,
		linked_files: 0,
		copies_first: false,
		chapters: 3,
		chapter_source: 'files',
		all_generic: false,
		active_conversion_id: null
	};
}

function conversion(status: Conversion['status']): Conversion {
	return {
		id: 1,
		status,
		message: null,
		error: null,
		abs_item_id: 'li_1',
		import_job_id: null,
		library_item_id: 1,
		book_id: 1,
		rel_path: null,
		engine: 'audiobookshelf',
		mode: null,
		encode_options: null,
		progress: null,
		chapter_count: null,
		chapter_source: null,
		chapters_confirmed: false,
		allow_reencode: false,
		requested_by: 'system',
		steps: [],
		result: null,
		wait_until: null,
		created_at: '2026-11-18T12:00:00Z',
		started_at: null,
		encode_started_at: null,
		finished_at: null
	};
}

describe('m4b', () => {
	it('offers the actions the backend allows', () => {
		expect(canCancel(conversion('encoding'))).toBe(true);
		expect(canCancel(conversion('failed'))).toBe(false);
		expect(canRetry(conversion('waiting'))).toBe(true);
		expect(canRetry(conversion('completed'))).toBe(false);
	});

	it('starts nothing twice', () => {
		expect(hasConversion([])).toBe(false);
		expect(hasConversion([conversion('failed'), conversion('skipped')])).toBe(false);
		expect(hasConversion([conversion('failed'), conversion('review')])).toBe(true);
		expect(hasConversion([conversion('completed')])).toBe(true);
	});

	it('shows positions in the book', () => {
		expect(chapterTime(0)).toBe('0:00');
		expect(chapterTime(65.9)).toBe('1:05');
		expect(chapterTime(3725)).toBe('1:02:05');
	});

	it('sends only complete names', () => {
		expect(namesToSave([' Prolog ', 'Der Wolf'])).toEqual(['Prolog', 'Der Wolf']);
		expect(namesToSave(['Prolog', '  '])).toBeNull();
	});

	it('counts only the books the dry run would merge', () => {
		const plan = {
			entries: [entry('copy'), entry('skip'), entry('encode'), entry('blocked')],
			free_bytes: 10,
			needed_bytes: 6,
			fits: true
		};
		expect(mergeable(plan).map((found) => found.action)).toEqual(['copy', 'encode']);
	});
});

describe('m4b API', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('asks for the candidates and the conversions started by hand', async () => {
		const fetchMock = stubFetch({ total: 0, items: [], max_group: 20 });
		await listCandidates({ q: 'rad', format: 'mp3', managed: false, offset: 100 });
		await listCandidates();
		await listConversions({ byHand: true, limit: 50 });

		expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
			'/api/v1/m4b/library?limit=100&q=rad&format=mp3&managed=false&offset=100',
			'/api/v1/m4b/library?limit=100',
			'/api/v1/m4b/conversions?limit=50&by_hand=true'
		]);
	});

	it('sends the group with its options', async () => {
		const fetchMock = stubFetch({});
		await planGroup([3, 4]);
		await convertGroup([3], { allowReencode: true, engine: 'ffmpeg' });
		await retryConversion(7, undefined, 'ffmpeg');

		expect(fetchMock.mock.calls.map((call) => [call[0], call[1].body])).toEqual([
			['/api/v1/m4b/library/plan', '{"library_item_ids":[3,4],"allow_reencode":false}'],
			[
				'/api/v1/m4b/library/convert',
				'{"library_item_ids":[3],"allow_reencode":true,"engine":"ffmpeg"}'
			],
			['/api/v1/m4b/conversions/7/retry', '{"engine":"ffmpeg"}']
		]);
	});
});
