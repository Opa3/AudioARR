import { describe, expect, it } from 'vitest';
import { ApiError } from './client';
import {
	draftOf,
	newProfileDraft,
	profileChanges,
	refusal,
	type QualityProfile
} from './qualityProfiles';

const stored: QualityProfile = { id: 1, ...newProfileDraft(), name: 'Standard', is_default: true };

describe('quality profiles', () => {
	it('edits a copy without the id', () => {
		const draft = draftOf(stored);
		draft.formats.push('flac');

		expect('id' in draft).toBe(false);
		expect(stored.formats).toEqual(['m4b', 'm4a', 'mp3']);
	});

	it('sends only changed fields', () => {
		const draft = draftOf(stored);
		expect(profileChanges(stored, draft)).toEqual({});

		draft.formats = ['m4b', 'mp3'];
		draft.min_bitrate_kbps = 64;
		expect(profileChanges(stored, draft)).toEqual({
			formats: ['m4b', 'mp3'],
			min_bitrate_kbps: 64
		});
	});

	it('reads the reason of a refusal', () => {
		expect(
			refusal(new ApiError(409, { detail: 'Das Standardprofil lässt sich nicht löschen' }))
		).toBe('Das Standardprofil lässt sich nicht löschen');
		expect(
			refusal(new ApiError(422, { detail: [{ loc: ['body', 'name'], msg: 'too short' }] }))
		).toBe('too short');
		expect(refusal(new ApiError(null))).toBeNull();
	});
});
