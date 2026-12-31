import type { AiTask, LibraryCandidate, LibraryCheckAdvice } from '#lib/api/ai.ts';
import { describe, expect, it } from 'vitest';
import {
	canLink,
	candidateFacts,
	hours,
	nextToCheck,
	orderedCandidates,
	readingLine
} from './libraryCheck';

const candidate = (overrides: Partial<LibraryCandidate>): LibraryCandidate => ({
	asin: 'B000000001',
	title: 'Drohende Schatten',
	subtitle: null,
	authors: ['Robert Jordan'],
	narrators: [],
	series: null,
	position: null,
	language: 'de',
	runtime_minutes: null,
	abridged: null,
	kind: null,
	release_date: null,
	cover_url: null,
	linked: false,
	...overrides
});

const advice = (overrides: Partial<LibraryCheckAdvice>): LibraryCheckAdvice => ({
	library_item_id: 3,
	path: 'Robert Jordan/Drohende Schatten',
	folder: {
		found: true,
		file_names: ['a.mp3'],
		files: 1,
		audio_files: 1,
		duration_minutes: 900,
		tags: {}
	},
	catalog: null,
	doubts: [],
	reading: {
		title: 'Drohende Schatten',
		authors: ['Robert Jordan'],
		series: 'Das Rad der Zeit',
		position: '1',
		language: 'de',
		narrators: ['Helmut Krauss'],
		abridged: null,
		dramatized: null,
		linked: 'none',
		queries: [],
		reason: ''
	},
	verdict: 'identified',
	reason: 'Ordnername und Tags passen.',
	candidates: [],
	best_asin: null,
	confidence: 'high',
	choice_reason: null,
	position: null,
	problems: [],
	linked_automatically: false,
	model: 'claude-opus-5-5',
	call_ids: [1],
	...overrides
});

const task = (status: AiTask<LibraryCheckAdvice>['status']): AiTask<LibraryCheckAdvice> => ({
	id: 1,
	kind: 'ai.library_check',
	status,
	created_at: '2026-11-19T18:00:00Z',
	finished_at: null,
	ok: null,
	error: null,
	value: null
});

describe('AI check of the library', () => {
	it('writes runtimes as hours and minutes', () => {
		expect(hours(630)).toBe('10:30 h');
		expect(hours(5)).toBe('0:05 h');
		expect(hours(59.6)).toBe('1:00 h');
	});

	it('puts the pick of the model first, then the linked entry', () => {
		const ordered = orderedCandidates(
			advice({
				best_asin: 'B3',
				candidates: [
					candidate({ asin: 'B1' }),
					candidate({ asin: 'B2', linked: true }),
					candidate({ asin: 'B3' }),
					candidate({ asin: 'B4' })
				]
			})
		);

		expect(ordered.map((entry) => entry.asin)).toEqual(['B3', 'B2', 'B1', 'B4']);
	});

	it('offers to link every hit but the linked one', () => {
		expect(canLink(candidate({}))).toBe(true);
		expect(canLink(candidate({ linked: true }))).toBe(false);
	});

	it('sums up a hit without its title', () => {
		const words = {
			volume: (position: string) => `Band ${position}`,
			abridged: 'gekürzt',
			drama: 'Hörspiel'
		};
		expect(
			candidateFacts(
				candidate({
					series: 'Das Rad der Zeit',
					position: '1',
					runtime_minutes: 1290,
					abridged: true,
					kind: 'audio_drama',
					narrators: ['Helmut Krauss']
				}),
				words
			)
		).toEqual([
			'Robert Jordan',
			'Das Rad der Zeit · Band 1',
			'DE',
			'21:30 h',
			'gekürzt',
			'Hörspiel',
			'Helmut Krauss'
		]);
		expect(candidateFacts(candidate({ authors: [], language: null }), words)).toEqual([]);
	});

	it('shows what the model read from the folder', () => {
		expect(readingLine(advice({}))).toBe(
			'Drohende Schatten · Robert Jordan · Das Rad der Zeit 1 · DE · Helmut Krauss'
		);
	});

	it('picks folders never checked, in page order', () => {
		const checks = { 2: task('succeeded'), 4: task('running') };
		expect(nextToCheck([1, 2, 3, 4, 5], checks, 2)).toEqual([1, 3]);
		expect(nextToCheck([2, 4], checks, 10)).toEqual([]);
	});
});
