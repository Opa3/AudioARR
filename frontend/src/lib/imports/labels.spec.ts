import { describe, expect, it } from 'vitest';
import type { ImportProblem } from '#lib/api/imports.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';
import { problemText, stepText } from './labels';

function problem(values: Partial<ImportProblem>): ImportProblem {
	return {
		code: 'order_unclear',
		text: 'Reihenfolge der Dateien unklar (CD1)',
		detail: '',
		rel_path: '',
		overridable: true,
		...values
	};
}

describe('problemText', () => {
	it('translates known codes and names the detail or file', () => {
		i18n.locale = 'en';
		expect(problemText(problem({ detail: 'CD1' }))).toBe('Order of the files unclear (CD1)');
		expect(problemText(problem({ rel_path: 'a/b.mp3' }))).toBe(
			'Order of the files unclear (a/b.mp3)'
		);
		expect(problemText(problem({}))).toBe('Order of the files unclear');
	});

	it('falls back to the text of the backend for unknown codes', () => {
		i18n.locale = 'en';
		expect(problemText(problem({ code: 'something_new', text: 'Etwas Neues' }))).toBe(
			'Etwas Neues'
		);
	});
});

describe('stepText', () => {
	it('translates step and status, and keeps unknown ones', () => {
		i18n.locale = 'de';
		expect(stepText({ name: 'transfer', status: 'done', at: '2026-11-18T12:00:00Z' })).toBe(
			'In die Bibliothek legen: erledigt'
		);
		expect(stepText({ name: 'convert', status: 'queued', at: '2026-11-18T12:00:00Z' })).toBe(
			'convert: queued'
		);
	});
});
