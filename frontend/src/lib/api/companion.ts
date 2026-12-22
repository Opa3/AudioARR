import { apiRequest } from './client';

/**
 * Settings that are entered once for both apps (backend/src/audioarr/api/v1/companion.py,
 * docs/einstellungen-teilen.md): how Filmarr's values compare with this app's, and taking them
 * over. Admins only.
 */

export type TransferGroup = 'ai' | 'channels' | 'downloads';

export const TRANSFER_GROUPS: readonly TransferGroup[] = ['ai', 'channels', 'downloads'];

/** `ok`, or why Filmarr's values are missing. */
export type TransferState =
	'ok' | 'off' | 'not_set_up' | 'unreachable' | 'refused' | 'outdated' | 'invalid';

export type RowStatus = 'new' | 'same' | 'different';

export interface TransferRow {
	section: string;
	field: string;
	/** A secret is compared but never shown: `own` and `other` are `null`. */
	secret: boolean;
	status: RowStatus;
	own: unknown;
	other: unknown;
}

export interface TransferPreview {
	state: TransferState;
	/** What went wrong, in English, from the connection. */
	message: string | null;
	/** Filmarr's version. */
	version: string | null;
	rows: TransferRow[];
}

export interface TransferResult {
	/** How many fields were written. */
	applied: number;
	/** Sections that could not be taken over, with the reason. */
	errors: Record<string, string>;
}

export interface Transferred {
	result: TransferResult;
	preview: TransferPreview;
}

export function previewTransfer(group: TransferGroup): Promise<TransferPreview> {
	return apiRequest<TransferPreview>(`/companion/transfer/${group}`);
}

export function takeOver(group: TransferGroup, overwrite: boolean): Promise<Transferred> {
	return apiRequest<Transferred>(`/companion/transfer/${group}`, {
		method: 'POST',
		json: { overwrite }
	});
}
