import { describe, expect, it } from 'vitest';
import { portalDe } from './portal.de.ts';
import { portalEn } from './portal.en.ts';

/*
 * The fixed words of the request app (docs/oberflaeche.md#stand-in-worten): "Wunsch" and
 * "wünschen" stay in the admin area, and no text names the parts of a browser or a server.
 */
describe('the texts of the request app', () => {
	it('never speak of wishes', () => {
		for (const [key, text] of Object.entries(portalDe)) {
			expect(text, key).not.toMatch(/wunsch|wünsch/i);
		}
		for (const [key, text] of Object.entries(portalEn)) {
			expect(text, key).not.toMatch(/\bwish/i);
		}
	});

	it('name no part of a browser or a server', () => {
		for (const [key, text] of [...Object.entries(portalDe), ...Object.entries(portalEn)]) {
			expect(text, key).not.toMatch(/https|service worker|vapid|\bapi\b|\bm4b\b/i);
		}
	});
});
