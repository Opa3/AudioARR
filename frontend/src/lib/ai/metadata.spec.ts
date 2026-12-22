import type { BookSuggestion, MetadataField } from '#lib/api/ai.ts';
import { describe, expect, it } from 'vitest';
import { hostOf, requestsFor } from './metadata';

const suggestion: BookSuggestion = {
	book_id: 7,
	title: 'Die Jagd beginnt',
	position: '2',
	changes: [
		{ field: 'position', current: '2', suggested: '2.5' },
		{ field: 'subtitle', current: null, suggested: 'Das Rad der Zeit 2' },
		{ field: 'release_date', current: null, suggested: '1993-05-01' }
	],
	reason: 'Laut Wiki.',
	sources: []
};

describe('requestsFor', () => {
	it('splits the picked changes into book fields and the locked volume number', () => {
		const picked = new Set<MetadataField>(['position', 'release_date']);

		expect(requestsFor(suggestion, picked)).toEqual({
			book: { release_date: '1993-05-01' },
			position: { position: '2.5', locked: true }
		});
	});

	it('sends nothing for what was not picked', () => {
		expect(requestsFor(suggestion, new Set())).toEqual({ book: null, position: null });
		expect(requestsFor(suggestion, new Set<MetadataField>(['subtitle']))).toEqual({
			book: { subtitle: 'Das Rad der Zeit 2' },
			position: null
		});
	});
});

describe('hostOf', () => {
	it('shortens an address to its host', () => {
		expect(hostOf('https://www.wiki.test/a/b?c')).toBe('wiki.test');
		expect(hostOf('kein Link')).toBe('kein Link');
	});
});
