import { apiRequest } from './client';
import type { ReportReason } from './reports';
import type { Wish } from './wishes';

/** Shapes follow backend/src/audioarr/api/v1/overview.py. Admins only. */

export interface Approvals {
	count: number;
	/** Since when the one that waits longest does. */
	oldest_at: string | null;
	/** Who asked, the one waiting longest first. At most three logins. */
	people: string[];
}

export interface ReportRef {
	id: number;
	title: string;
	reason: ReportReason;
	reported_by: string;
}

export interface Waiting {
	approvals: Approvals;
	/** Wishes whose download or import needs a decision. */
	attention: number;
	reports: { count: number; latest: ReportRef | null };
	/** Proposals of the library check nobody decided on. */
	proposals: number;
}

export interface Storage {
	path: string;
	total_bytes: number;
	used_bytes: number;
	free_bytes: number;
	/** The audiobooks of the library, as the last scan measured them. */
	audiobook_bytes: number;
}

export interface AddedBook {
	book_id: number;
	title: string;
	cover_url: string | null;
	added_at: string;
}

export interface Overview {
	waiting: Waiting;
	/** What AudioARR works on: the first few wishes, the furthest first, and how many in all. */
	running: { total: number; wishes: Wish[] };
	/** `null` when the library folder cannot be measured. */
	storage: Storage | null;
	/** Books that came into the library last, the newest first. */
	added: AddedBook[];
}

export function getOverview(): Promise<Overview> {
	return apiRequest<Overview>('/overview');
}

/** How many tasks wait for a person: one per kind that has something. */
export function taskCount(waiting: Waiting): number {
	return [
		waiting.approvals.count,
		waiting.attention,
		waiting.reports.count,
		waiting.proposals
	].filter((count) => count > 0).length;
}
