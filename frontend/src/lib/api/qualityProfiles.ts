import { ApiError, apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/quality_profiles.py. */

export const audioFormats = ['m4b', 'm4a', 'mp3', 'flac', 'opus', 'ogg', 'other'] as const;
export type AudioFormat = (typeof audioFormats)[number];
export type Mp3Policy = 'keep' | 'convert' | 'reject';
export type EditionKind = 'reading' | 'audio_drama';
export type Language = 'de' | 'en';

export interface QualityProfileFields {
	preferred_language: Language | null;
	prefer_unabridged: boolean;
	allow_abridged: boolean;
	preferred_kind: EditionKind | null;
	/** Accepted formats, best first. Formats that are not listed are rejected. */
	formats: AudioFormat[];
	min_bitrate_kbps: number | null;
	mp3_policy: Mp3Policy;
	convert_to_m4b: boolean;
	allow_upgrades: boolean;
	/**
	 * Cutoff for upgrades: this format or one further up in `formats` is good enough. `null`:
	 * only the first format.
	 */
	upgrade_until_format: AudioFormat | null;
	/** Good enough from this bitrate on. `null`: `min_bitrate_kbps`. */
	upgrade_until_bitrate_kbps: number | null;
}

export interface QualityProfile extends QualityProfileFields {
	id: number;
	name: string;
	is_default: boolean;
}

export type QualityProfileDraft = Omit<QualityProfile, 'id'>;

/** The values a new profile starts with, the same as the backend defaults. */
export function newProfileDraft(): QualityProfileDraft {
	return {
		name: '',
		is_default: false,
		preferred_language: null,
		prefer_unabridged: true,
		allow_abridged: false,
		preferred_kind: null,
		formats: ['m4b', 'm4a', 'mp3'],
		min_bitrate_kbps: null,
		mp3_policy: 'keep',
		convert_to_m4b: true,
		allow_upgrades: false,
		upgrade_until_format: null,
		upgrade_until_bitrate_kbps: null
	};
}

/** The editable fields of a stored profile. */
export function draftOf(profile: QualityProfile): QualityProfileDraft {
	// A JSON copy, because reactive state (a proxy) cannot be passed to structuredClone.
	const draft: Partial<QualityProfile> = JSON.parse(JSON.stringify(profile));
	delete draft.id;
	return draft as QualityProfileDraft;
}

function json(method: string, body: unknown): RequestInit {
	return {
		method,
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	};
}

export function listQualityProfiles(): Promise<QualityProfile[]> {
	return apiRequest<QualityProfile[]>('/quality-profiles');
}

export function createQualityProfile(draft: QualityProfileDraft): Promise<QualityProfile> {
	return apiRequest<QualityProfile>('/quality-profiles', json('POST', draft));
}

export function updateQualityProfile(
	id: number,
	changes: Partial<QualityProfileDraft>
): Promise<QualityProfile> {
	return apiRequest<QualityProfile>(`/quality-profiles/${id}`, json('PATCH', changes));
}

export function deleteQualityProfile(id: number): Promise<void> {
	return apiRequest<void>(`/quality-profiles/${id}`, { method: 'DELETE' });
}

/** Fields of the draft that differ from the stored profile. */
export function profileChanges(
	stored: QualityProfile,
	draft: QualityProfileDraft
): Partial<QualityProfileDraft> {
	const changes: Record<string, unknown> = {};
	for (const key of Object.keys(draft) as (keyof QualityProfileDraft)[]) {
		if (JSON.stringify(draft[key]) !== JSON.stringify(stored[key])) changes[key] = draft[key];
	}
	return changes as Partial<QualityProfileDraft>;
}

/** The message of a refused request: the profile API answers in German with `detail` text. */
export function refusal(error: unknown): string | null {
	if (!(error instanceof ApiError) || error.status === null) return null;
	const detail = (error.detail as { detail?: unknown } | undefined)?.detail;
	if (typeof detail === 'string') return detail;
	if (Array.isArray(detail)) {
		const messages = detail
			.map((item) =>
				typeof item === 'object' && item !== null ? (item as { msg?: unknown }).msg : null
			)
			.filter((msg): msg is string => typeof msg === 'string');
		// Pydantic starts custom checks with "Value error, ", which says nothing to a reader.
		if (messages.length > 0)
			return messages.map((msg) => msg.replace(/^Value error, /, '')).join('; ');
	}
	return null;
}
