import { describe, expect, it } from 'vitest';
import { applySuggestions } from './chapterNames';

describe('applySuggestions', () => {
	it('fills in the suggestions for the names they were made for', () => {
		const result = applySuggestions(
			['Kapitel 1', 'Kapitel 2', 'Epilog'],
			[
				{ index: 1, current: 'Kapitel 1', suggested: 'Prolog' },
				{ index: 2, current: 'Kapitel 2', suggested: 'Der Wolf' }
			]
		);

		expect(result).toEqual({ titles: ['Prolog', 'Der Wolf', 'Epilog'], indexes: [1, 2] });
	});

	it('keeps what a person typed and ignores chapters that do not exist', () => {
		const result = applySuggestions(
			['Mein Name', 'Kapitel 2'],
			[
				{ index: 1, current: 'Kapitel 1', suggested: 'Prolog' },
				{ index: 5, current: 'Kapitel 5', suggested: 'Weg' }
			]
		);

		expect(result).toEqual({ titles: ['Mein Name', 'Kapitel 2'], indexes: [] });
	});
});
