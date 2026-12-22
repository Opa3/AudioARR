import { beforeEach, describe, expect, it } from 'vitest';
import type { CatalogHit } from '#lib/api/catalog.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { editionFacts } from './facts.ts';

function hit(values: Partial<CatalogHit> = {}): CatalogHit {
	return {
		asin: 'B0SCHWARM1',
		title: 'Der Schwarm',
		subtitle: null,
		authors: ['Frank Schätzing'],
		narrators: [],
		series: [],
		language: 'de',
		abridged: false,
		kind: 'reading',
		runtime_minutes: 90,
		release_date: '2004-03-01',
		cover_url: null,
		book_id: null,
		wish: null,
		owned: false,
		source: 'audible',
		...values
	};
}

describe('editionFacts', () => {
	beforeEach(() => {
		i18n.locale = 'de';
	});

	it('leaves a reading unsaid', () => {
		expect(editionFacts(hit())).toEqual(['ungekürzt', '1 Std 30 Min', '2004']);
	});

	it('says when it is an audio drama', () => {
		expect(editionFacts(hit({ kind: 'audio_drama', abridged: null }), { year: false })).toEqual([
			'Hörspiel',
			'1 Std 30 Min'
		]);
	});
});
