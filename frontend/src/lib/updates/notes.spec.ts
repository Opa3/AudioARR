import { describe, expect, it } from 'vitest';
import { inline, releaseNotes, safeHref } from './notes.ts';

describe('safeHref', () => {
	it('follows http and https only', () => {
		expect(safeHref('https://github.com/Opa3/AudioARR')).toBe('https://github.com/Opa3/AudioARR');
		expect(safeHref('http://audioarr.lan:8585/system')).toBe('http://audioarr.lan:8585/system');
		expect(safeHref('javascript:alert(1)')).toBeNull();
		expect(safeHref('data:text/html,<script>alert(1)</script>')).toBeNull();
		expect(safeHref('/system')).toBeNull();
		expect(safeHref('')).toBeNull();
	});
});

describe('inline', () => {
	it('reads bold, italic, code and links', () => {
		expect(inline('Das **ist** `wichtig`, *nicht* [hier](https://example.org/a).')).toEqual([
			{ kind: 'text', text: 'Das ' },
			{ kind: 'bold', children: [{ kind: 'text', text: 'ist' }] },
			{ kind: 'text', text: ' ' },
			{ kind: 'code', text: 'wichtig' },
			{ kind: 'text', text: ', ' },
			{ kind: 'italic', children: [{ kind: 'text', text: 'nicht' }] },
			{ kind: 'text', text: ' ' },
			{
				kind: 'link',
				href: 'https://example.org/a',
				children: [{ kind: 'text', text: 'hier' }]
			},
			{ kind: 'text', text: '.' }
		]);
	});

	it('keeps a link with a dangerous address as the text it was', () => {
		expect(inline('[klick](javascript:alert(1))')).toEqual([
			{ kind: 'text', text: '[klick](javascript:alert(1))' }
		]);
	});

	it('never produces markup: tags stay text', () => {
		const out = inline('<img src=x onerror=alert(1)> und <b>fett</b>');
		expect(out).toEqual([{ kind: 'text', text: '<img src=x onerror=alert(1)> und <b>fett</b>' }]);
	});

	it('leaves unclosed marks and stray stars alone', () => {
		expect(inline('2 * 3 = 6, **offen')).toEqual([{ kind: 'text', text: '2 * 3 = 6, **offen' }]);
		expect(inline('`offen')).toEqual([{ kind: 'text', text: '`offen' }]);
	});

	it('does not look into code', () => {
		expect(inline('`**kein fett**`')).toEqual([{ kind: 'code', text: '**kein fett**' }]);
	});
});

describe('releaseNotes', () => {
	it('splits headings, paragraphs and lists like the notes of a release', () => {
		const notes = [
			'Image: `ghcr.io/opa3/audioarr:0.13.0` (auch `0.13`).',
			'Zweite Zeile desselben Absatzes.',
			'',
			'## Neu',
			'',
			'- **Systemseite wie in Filmarr:** alle Karten',
			'  untereinander.',
			'- **Übersicht:** die Dienste oben.',
			'',
			'## Nach dem Update',
			'',
			'1. Im Compose-Eintrag eintragen.',
			'2. `yams start audioarr`.'
		].join('\n');

		const blocks = releaseNotes(notes);

		expect(blocks.map((block) => block.kind)).toEqual([
			'paragraph',
			'heading',
			'list',
			'heading',
			'list'
		]);
		expect(blocks[0]).toMatchObject({
			children: [
				{ kind: 'text', text: 'Image: ' },
				{ kind: 'code', text: 'ghcr.io/opa3/audioarr:0.13.0' },
				{ kind: 'text', text: ' (auch ' },
				{ kind: 'code', text: '0.13' },
				{ kind: 'text', text: '). Zweite Zeile desselben Absatzes.' }
			]
		});
	});
});
