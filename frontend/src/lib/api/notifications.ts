import { apiRequest } from './client';
import type { SummaryResult } from './personal';

/** Shapes follow backend/src/audioarr/api/v1/notifications.py. */

/** What a channel can tell the admins about, in the order of the backend (`SELECTABLE`). */
export const messageGroups = [
	'available',
	'approval',
	'attention',
	'report',
	'service',
	'error',
	'activity',
	'summary'
] as const;
export type MessageGroup = (typeof messageGroups)[number];

/** The channels of the admins, by their settings section. */
export const adminChannels = ['admin_push', 'email', 'matrix', 'ntfy', 'webhook'] as const;
export type AdminChannel = (typeof adminChannels)[number];

export type DeliveryChannel = 'email' | 'matrix' | 'ntfy' | 'webhook' | 'push' | 'hermes';

export interface Delivery {
	id: number;
	/** `0` for the weekly summary, which reports no single event. */
	history_id: number;
	event_type: string;
	channel: DeliveryChannel;
	/**
	 * `admins`, `agent` (the chat agent) or the login of a person; Web Push adds the device:
	 * `admins:login:device`, `login:device`.
	 */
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
	filter: { status?: Delivery['status']; limit?: number } = {}
): Promise<Delivery[]> {
	const params = new URLSearchParams({ limit: String(filter.limit ?? 20) });
	if (filter.status) params.set('status', filter.status);
	return apiRequest<Delivery[]>(`/notifications/deliveries?${params}`);
}

/** A device that gets the messages for the admins over Web Push. */
export interface AdminDevice {
	id: number;
	/** Who signed it up. */
	login: string;
	/** Name from the browser, e.g. "Firefox auf Android". */
	device: string | null;
	/** Host of the push service. */
	service: string;
	created_at: string;
	last_success_at: string | null;
	last_error: string | null;
}

export function listAdminDevices(): Promise<AdminDevice[]> {
	return apiRequest<AdminDevice[]>('/notifications/push-devices');
}

/** A test message to every device of the admins. */
export function testAdminDevices(): Promise<{ sent: number; failed: string[] }> {
	return apiRequest('/notifications/push-devices/test', { method: 'POST' });
}

/** Send the weekly summary of the admins now, over every channel that chose it. */
export function sendAdminSummary(): Promise<SummaryResult> {
	return apiRequest<SummaryResult>('/notifications/summary', { method: 'POST' });
}
