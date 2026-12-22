import { describe, expect, it } from 'vitest';
import { recapDe } from './recap.de.ts';
import { recapEn } from './recap.en.ts';

/*
 * The texts of "Seit deinem letzten Besuch" keep the fixed words of the request app
 * (docs/oberflaeche.md#stand-in-worten): no "Wunsch", no part of a browser or a server, and words
 * instead of symbols.
 */
const texts = [...Object.entries(recapDe), ...Object.entries(recapEn)];

describe('the texts of the recap', () => {
	it('never speak of wishes', () => {
		for (const [key, text] of Object.entries(recapDe)) {
			expect(text, key).not.toMatch(/wunsch|wünsch/i);
		}
		for (const [key, text] of Object.entries(recapEn)) {
			expect(text, key).not.toMatch(/\bwish/i);
		}
	});

	it('name no part of a browser or a server', () => {
		for (const [key, text] of texts) {
			expect(text, key).not.toMatch(/https|service worker|\bapi\b|\bm4b\b|\bcursor\b/i);
		}
	});

	it('say things in words, not in symbols', () => {
		for (const [key, text] of texts) {
			expect(text, key).not.toMatch(/[→←✓✔×✕+]/u);
		}
	});

	it('keep the volume number with its word', () => {
		expect(recapDe['recap.offer.volume']).toContain('Band {position}');
		expect(recapEn['recap.offer.volume']).toContain('volume {position}');
	});
});
