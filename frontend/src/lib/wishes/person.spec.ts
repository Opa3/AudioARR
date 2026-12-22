import { personTone } from './person';
import { describe, expect, it } from 'vitest';

describe('personTone', () => {
	it('gives the same name the same colour, however it is written', () => {
		expect(personTone('Lena')).toBe(personTone('lena '));
		expect(personTone('Lena')).toMatch(/^bg-person-[1-4]$/);
	});

	it('spreads names over the colours', () => {
		const used = new Set(['anna', 'bert', 'alex', 'jonas', 'lena', 'mira', 'tom'].map(personTone));
		expect(used.size).toBeGreaterThan(1);
	});
});
