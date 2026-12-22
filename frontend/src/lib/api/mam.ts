import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/mam.py (UP-21, docs/mam.md). */

export interface MamAccount {
	username: string;
	class_name: string | null;
	ratio: number | null;
	/** Nothing downloaded yet: the ratio is infinite. */
	ratio_infinite: boolean;
	uploaded_bytes: number | null;
	downloaded_bytes: number | null;
	bonus_points: number | null;
	/** More bonus points than this are lost. */
	bonus_cap: number;
	wedges: number | null;
	vip_until: string | null;
	unsatisfied: number | null;
	unsatisfied_limit: number | null;
	hit_and_runs: number | null;
}

export interface MamUnsatisfied {
	count: number;
	limit: number;
	reserve: number;
	/** `false`: AudioARR's own downloads against the limit in the settings. */
	from_account: boolean;
	/** Automatic downloads of MyAnonamouse wait. */
	paused: boolean;
}

export interface SeedRisk {
	download_id: number;
	wish_id: number | null;
	name: string;
	/** German text from the backend. */
	warning: string;
	since: string | null;
	seeding_seconds: number | null;
	min_seed_seconds: number | null;
	deadline: string | null;
}

export interface MamStatus {
	/** A session of AudioARR's own is set. */
	configured: boolean;
	checked_at: string | null;
	error: string | null;
	account: MamAccount | null;
	unsatisfied: MamUnsatisfied;
	min_ratio: number | null;
	/** Below the minimum ratio: only freeleech or with a wedge. */
	ratio_low: boolean;
	at_risk: SeedRisk[];
}

export function getMamStatus(): Promise<MamStatus> {
	return apiRequest<MamStatus>('/mam');
}

/** Read the account now instead of waiting up to 30 minutes. */
export function refreshMam(): Promise<MamStatus> {
	return apiRequest<MamStatus>('/mam/refresh', { method: 'POST' });
}
