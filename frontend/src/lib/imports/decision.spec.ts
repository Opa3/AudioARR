import { describe, expect, it } from 'vitest';
import type { ImportJob, ImportProblem, ImportReview } from '#lib/api/imports.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { comparison, confirmableCodes, seededText } from './decision';
import { detailText, problemText } from './labels';

function problem(values: Partial<ImportProblem>): ImportProblem {
	return {
		code: 'runtime_mismatch',
		text: 'Die Laufzeit weicht stark vom Katalog ab',
		detail: 'expected 1496 min, found 804 min',
		rel_path: '',
		overridable: true,
		...values
	};
}

function review(values: Partial<ImportReview> = {}): ImportReview {
	return {
		import_id: 1,
		catalog: {
			title: 'Die Rache der Zwerge',
			subtitle: null,
			authors: ['Markus Heitz'],
			narrators: ['Johannes Steck'],
			series: 'Die Zwerge',
			series_position: '3',
			language: 'de',
			runtime_minutes: 1496,
			abridged: false,
			asin: null
		},
		found: {
			files: 1,
			bytes: 701_000_000,
			duration_seconds: 804 * 60,
			formats: ['m4b'],
			bitrate_kbps: 116,
			tag_title: null,
			tag_language: null
		},
		runtime_deviation: -0.463,
		download: null,
		replaceable: true,
		...values
	};
}

describe('detailText', () => {
	it('words the fixed sentences of the importer, with the file they concern', () => {
		i18n.locale = 'de';
		expect(
			detailText(problem({ code: 'unreadable_audio', detail: 'empty', rel_path: '01.mp3' }))
		).toBe('01.mp3: leere Datei');
		expect(
			detailText(problem({ code: 'target_exists', detail: 'folder is not empty', rel_path: '' }))
		).toBe('der Ordner ist nicht leer');
		expect(
			detailText(
				problem({ code: 'chapters_not_used', detail: 'chapters end at 3600 s, audio is 1800 s' })
			)
		).toBe('Kapitel bis 1 Std, Ton 30 Min');
	});

	it('words the runtime of the planner in the UI language', () => {
		i18n.locale = 'de';
		expect(detailText(problem({}))).toBe('Katalog 24 Std 56 Min, Download 13 Std 24 Min');
		i18n.locale = 'en';
		expect(detailText(problem({}))).toBe('catalog 24 h 56 min, download 13 h 24 min');
	});

	it('words a language clash and leaves other details alone', () => {
		i18n.locale = 'de';
		expect(
			detailText(
				problem({
					code: 'language_mismatch',
					detail: 'tags say en, catalog says de'
				})
			)
		).toBe('Tags: en, Katalog: de');
		expect(detailText(problem({ code: 'duplicate_position', detail: '', rel_path: 'a/b' }))).toBe(
			'a/b'
		);
		expect(problemText(problem({}))).toBe(
			'Die Laufzeit weicht stark vom Katalog ab (Katalog 24 Std 56 Min, Download 13 Std 24 Min)'
		);
	});
});

describe('confirmableCodes', () => {
	it('lists each overridable code once, without those confirmed before', () => {
		const job = {
			problems: [
				problem({}),
				problem({ detail: 'again' }),
				problem({ code: 'archive', overridable: false }),
				problem({ code: 'language_mismatch' })
			],
			accepted: ['language_mismatch']
		} as unknown as ImportJob;

		expect(confirmableCodes(job)).toEqual(['runtime_mismatch']);
	});
});

describe('comparison', () => {
	it('sets the catalog against the download and marks a runtime that is far off', () => {
		i18n.locale = 'de';
		const rows = comparison(review(), [problem({})]);

		const runtime = rows.find((row) => row.key === 'runtime');
		expect(runtime).toMatchObject({
			catalog: '24 Std 56 Min',
			found: '13 Std 24 Min',
			tone: 'danger',
			note: '46 % kürzer'
		});
		expect(rows.find((row) => row.key === 'narrators')?.catalog).toBe('Johannes Steck');
		expect(rows.find((row) => row.key === 'files')?.found).toContain('1 × M4B');
	});

	it('leaves out what neither side knows and keeps a runtime that fits unmarked', () => {
		i18n.locale = 'de';
		const rows = comparison(
			review({
				catalog: null,
				found: {
					files: 2,
					bytes: 10,
					duration_seconds: null,
					formats: [],
					bitrate_kbps: null,
					tag_title: null,
					tag_language: null
				},
				runtime_deviation: null
			}),
			[]
		);

		expect(rows.map((row) => row.key)).toEqual(['files']);
		const fits = comparison(review({ runtime_deviation: 0.01 }), []);
		expect(fits.find((row) => row.key === 'runtime')?.tone).toBeUndefined();
	});

	it('flags a language in the tags that differs', () => {
		i18n.locale = 'de';
		const base = review();
		const rows = comparison(review({ found: { ...base.found!, tag_language: 'en' } }), [
			problem({ code: 'language_mismatch', detail: '' })
		]);

		expect(rows.find((row) => row.key === 'language')).toMatchObject({
			catalog: 'Deutsch',
			found: 'Englisch (laut Tags)',
			tone: 'danger'
		});
	});
});

describe('seededText', () => {
	const download = {
		stage: 'seeding',
		client: 'qbittorrent',
		seeding_seconds: 12 * 3600,
		min_seed_seconds: 72 * 3600
	} as unknown as NonNullable<ImportReview['download']>;

	it('says how long it seeded and must seed, only for torrents that seed', () => {
		i18n.locale = 'de';
		expect(seededText(download)).toBe('Seedet seit 12 Std (mindestens 3 T)');
		expect(seededText({ ...download, client: 'sabnzbd' })).toBeNull();
		expect(seededText({ ...download, stage: 'downloading' })).toBeNull();
	});
});
