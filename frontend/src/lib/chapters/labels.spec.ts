import { chapterViewCount, type ChapterProposal, type ChapterSummary } from '#lib/api/chapters.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import {
	bookLength,
	chapterViewFrom,
	chapterViewNames,
	findingText,
	offer,
	offerNotes
} from './labels';
import { beforeEach, describe, expect, it } from 'vitest';

function proposal(over: Partial<ChapterProposal> = {}): ChapterProposal {
	return {
		asin: 'B0RAD00002',
		fit: 'exact',
		chapters: 42,
		trimmed: false,
		difference: 0,
		source_runtime: 36_000,
		accurate: true,
		named: true,
		...over
	};
}

describe('chapter marks', () => {
	beforeEach(() => {
		i18n.locale = 'de';
	});

	it('counts the books of every view', () => {
		const summary: ChapterSummary = {
			checked: 100,
			ok: 70,
			missing: 9,
			broken: 5,
			tracks: 12,
			ignored: 4,
			repaired: 3,
			sure: 6,
			sure_tracks: 2,
			waiting: 0,
			checked_at: null
		};
		expect(chapterViewNames.map((name) => chapterViewCount(name, summary))).toEqual([
			14, 9, 5, 12, 3, 4, 100
		]);
	});

	it('reads the view from the address and falls back on nonsense', () => {
		expect(chapterViewFrom('tracks')).toBe('tracks');
		expect(chapterViewFrom('ok')).toBeNull();
		expect(chapterViewFrom(null)).toBeNull();
	});

	it('says what the check found', () => {
		expect(findingText({ code: 'none', count: null, seconds: null })).toBe(
			'Das Buch hat keine Kapitel.'
		);
		expect(findingText({ code: 'gap', count: 2, seconds: 95 })).toBe(
			'Strecken ohne Kapitel: 2, zusammen 1 Min 35 Sek'
		);
		expect(findingText({ code: 'ends_early', count: null, seconds: 3725 })).toBe(
			'Das letzte Kapitel endet 1 Std 2 Min vor dem Ende des Buchs.'
		);
	});

	it('gives the length of a book in hours, never in days', () => {
		expect(bookLength(26 * 3600 + 300)).toBe('26 Std 5 Min');
		expect(bookLength(36 * 3600)).toBe('36 Std');
		expect(bookLength(1500)).toBe('25 Min');
	});

	it('needs no words for chapters that fit exactly', () => {
		expect(offer(proposal())).toEqual({
			text: 'Audible hat 42 Kapitel, die Laufzeit passt genau.',
			tone: 'ok'
		});
		expect(offerNotes(proposal())).toEqual([]);
		expect(offer(null).tone).toBe('busy');
	});

	it('names what speaks against chapters that fit only roughly', () => {
		const rough = proposal({ fit: 'close', difference: -12.4, trimmed: true, named: false });
		expect(offer(rough).tone).toBe('warn');
		expect(offerNotes(rough)).toEqual([
			'Dein Buch ist 12 Sek kürzer als bei Audible.',
			'Ohne Audibles Vor- und Abspann gerechnet.',
			'Die Kapitel von Audible haben nur Nummern.'
		]);
		// Same length, but Audible does not vouch for its times.
		expect(offerNotes(proposal({ fit: 'close', difference: 0.4, accurate: false }))).toEqual([
			'Audible steht nicht für die Zeiten ein.'
		]);
	});

	it('only tells the difference of another recording', () => {
		const other = proposal({ fit: 'mismatch', chapters: 0, difference: 5400, named: false });
		expect(offer(other).tone).toBe('muted');
		expect(offerNotes(other)).toEqual(['Dein Buch ist 1 Std 30 Min länger als bei Audible.']);
	});
});
