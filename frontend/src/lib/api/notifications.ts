import { apiRequest } from './client';
import type { SummaryResult } from './personal';

/** Shapes follow backend/src/audioarr/api/v1/notifications.py. */

export type DeliveryChannel = 'email' | 'matrix' | 'ntfy' | 'webhook' | 'push' | 'hermes';

export interface Delivery {
	id: number;
	/** `0` for the weekly summary, which reports no single event. */
	history_id: number;
	event_type: string;
	channel: DeliveryChannel;
	/** `admins`, `agent` (the chat agent), the login of a person, or `login:device` for Web Push. */
	recipient: string;
	title: string;
	/** `gone`: the device was no longer signed up for push and has been removed. */
	status: 'sent' | 'failed' | 'gone';
	/** Why the last attempt failed (English text from the channel). */
	error: string | null;
	attempts: number;
	updated_at: string;
}

export function listDeliveries(
	filter: { status?: 'sent' | 'failed'; limit?: number } = {}
): Promise<Delivery[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 20) });
	if (filter.status) params.set('status', filter.status);
	return apiRequest<Delivery[]>(`/notifications/deliveries?${params}`);
}

/** Send the weekly summary of the admins now, over every channel that is switched on. */
export function sendAdminSummary(): Promise<SummaryResult> {
	return apiRequest<SummaryResult>('/notifications/summary', { method: 'POST' });
}
