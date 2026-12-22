import { describe, expect, it } from 'vitest';
import { speakerOf } from './labels.ts';

describe('speakerOf', () => {
	const admin = { author: 'alex', from_admin: true };
	const reporter = { author: 'mara', from_admin: false };
	const audioarr = { author: 'system', from_admin: true };

	it('hides an admin name where names are hidden', () => {
		expect(speakerOf(admin, true)).toEqual({ kind: 'admin' });
	});

	it('names the admin where names may show', () => {
		expect(speakerOf(admin, false)).toEqual({ kind: 'person', name: 'alex' });
	});

	it('names the reporter either way', () => {
		expect(speakerOf(reporter, true)).toEqual({ kind: 'person', name: 'mara' });
		expect(speakerOf(reporter, false)).toEqual({ kind: 'person', name: 'mara' });
	});

	it('lets AudioARR speak as itself either way', () => {
		expect(speakerOf(audioarr, true)).toEqual({ kind: 'audioarr' });
		expect(speakerOf(audioarr, false)).toEqual({ kind: 'audioarr' });
	});
});
