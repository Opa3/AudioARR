import { apiRequest } from './client';

/** Shapes follow backend/src/audioarr/api/v1/hermes.py (docs/hermes.md). */

export interface HermesTool {
	name: string;
	title: string;
	/** English, written for the agent. */
	description: string;
	read_only: boolean;
	/** Takes something away that was there. */
	destructive: boolean;
	/** What has to be on for it (decisions, deleting, e-books), `null`: always there. */
	switch: 'decisions' | 'deletions' | 'ebooks' | null;
}

export interface HermesStatus {
	/** Where the agent connects, below the address of AudioARR. */
	mcp_path: string;
	token_set: boolean;
	/** The login requests of the agent count for. */
	login: string;
	tools: HermesTool[];
}

const PATH = '/hermes';

export function getHermesStatus(): Promise<HermesStatus> {
	return apiRequest<HermesStatus>(PATH);
}

/** A new token, shown only this once. The old one stops working. */
export async function createHermesToken(): Promise<string> {
	const result = await apiRequest<{ token: string }>(`${PATH}/token`, { method: 'POST' });
	return result.token;
}

export function deleteHermesToken(): Promise<void> {
	return apiRequest<void>(`${PATH}/token`, { method: 'DELETE' });
}
