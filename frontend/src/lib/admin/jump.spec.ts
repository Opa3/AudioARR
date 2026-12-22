import { describe, expect, it } from 'vitest';
import { findTargets, fit, type JumpTarget } from './jump.ts';

const targets: JumpTarget[] = [
	{ id: 'overview', label: 'Übersicht', href: '/' },
	{ id: 'library', label: 'Bibliothek', href: '/library' },
	{ id: 'wishes', label: 'Wünsche', href: '/wishes' },
	{ id: 'review', label: 'Bibliothek prüfen', hint: 'Bibliothek', href: '/library/review' },
	{ id: 'set-library', label: 'Bibliothek', hint: 'Einstellungen', href: '/settings/library' },
	{ id: 'set-ai', label: 'KI und Websuche', hint: 'Einstellungen', href: '/settings/ai' }
];

function ids(query: string): string[] {
	return findTargets(targets, query).map((target) => target.id);
}

describe('findTargets', () => {
	it('shows everything in its order while nothing is typed', () => {
		expect(ids('')).toEqual(targets.map((target) => target.id));
		expect(ids('   ')).toHaveLength(targets.length);
	});

	it('finds a page by the beginning of its name', () => {
		expect(ids('wün')).toEqual(['wishes']);
		expect(ids('bib')).toEqual(['library', 'review', 'set-library']);
	});

	it('does not mind capitals and umlauts typed plainly', () => {
		expect(ids('UBER')).toEqual(['overview']);
		expect(ids('wunsche')).toEqual(['wishes']);
	});

	it('finds a word inside the name, after the names that begin with it', () => {
		expect(ids('websuche')).toEqual(['set-ai']);
		expect(ids('prüfen')).toEqual(['review']);
	});

	it('takes several words, in the name or in where it belongs', () => {
		expect(ids('einst bib')).toEqual(['set-library']);
		expect(ids('einstellungen')).toEqual(['set-library', 'set-ai']);
	});

	it('leaves out what does not fit', () => {
		expect(ids('xyz')).toEqual([]);
		expect(fit(targets[0], 'sicht')).toBeNull();
	});
});
