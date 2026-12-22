import { describe, expect, it } from 'vitest';
import { idOf } from './reveal.ts';

describe('idOf', () => {
	it('reads the id of an address', () => {
		expect(idOf('#qbittorrent-category')).toBe('qbittorrent-category');
		expect(idOf('#security-api-key')).toBe('security-api-key');
	});

	it('decodes it', () => {
		expect(idOf('#a%20b')).toBe('a b');
	});

	it('has nothing for no anchor or a broken one', () => {
		expect(idOf('')).toBeNull();
		expect(idOf('#')).toBeNull();
		expect(idOf('#%E0%A4%A')).toBeNull();
	});
});
