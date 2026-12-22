import { apiRequest } from './client';
import type { Wish } from './wishes';

/** Shapes follow backend/src/audioarr/api/v1/personal.py (AP-192). */

export type PersonalEvent =
	| 'approved'
	| 'rejected'
	| 'downloading'
	| 'available'
	| 'problem_reply'
	| 'watchlist'
	| 'question';

export const personalEvents: readonly PersonalEvent[] = [
	'approved',
	'rejected',
	'downloading',
	'available',
	'problem_reply',
	'watchlist',
	'question'
];

export type Way = 'push' | 'email' | 'both';

export type Weekday =
	'monday' | 'tuesday' | 'wednesday' | 'thursday' | 'friday' | 'saturday' | 'sunday';

export const weekdays: readonly Weekday[] = [
	'monday',
	'tuesday',
	'wednesday',
	'thursday',
	'friday',
	'saturday',
	'sunday'
];

/** Once a week one message: what is new, what is stuck and what waits for the person. */
export interface WeeklySummary {
	enabled: boolean;
	day: Weekday;
	/** `HH:MM`, in the time zone of the server (`OwnNotifications.timezone`). */
	time: string;
}

/** What sending a summary by hand did. */
export interface SummaryResult {
	sent: number;
	/** Channel and error per message that did not arrive. */
	failed: string[];
	/** Why nothing was sent: no way to the person, or no admin channel switched on. */
	skipped: 'no_way' | 'no_channel' | string | null;
}

export interface Device {
	id: number;
	/** Name from the browser, e.g. "Firefox on Android". */
	device: string | null;
	/** Host of the push service. */
	service: string;
	created_at: string;
	last_success_at: string | null;
	last_error: string | null;
}

export interface NotificationChoice {
	events: PersonalEvent[];
	way: Way;
	/** For people who approve: a push for every request waiting for approval. */
	new_requests: boolean;
	language: 'de' | 'en';
	/** Left out: the weekly summary stays as it is. */
	summary?: WeeklySummary;
}

export interface OwnNotifications extends NotificationChoice {
	summary: WeeklySummary;
	/** When the next weekly summary is due, `null` while it is off. */
	summary_next_at: string | null;
	/** Time zone of the server, e.g. `Europe/Berlin`. */
	timezone: string;
	/** `false`: nothing chosen yet, these are the defaults. */
	stored: boolean;
	can_approve: boolean;
	email: string | null;
	/** Whether the admin lets AudioARR send mails to people at all. */
	email_enabled: boolean;
	/** `applicationServerKey` for `pushManager.subscribe`. */
	push_public_key: string;
	devices: Device[];
}

export interface NewDevice {
	endpoint: string;
	keys: { p256dh: string; auth: string };
	device: string | null;
	language: 'de' | 'en';
}

export interface TestResult {
	sent: number;
	failed: string[];
}

export function getOwnNotifications(): Promise<OwnNotifications> {
	return apiRequest<OwnNotifications>('/me/notifications');
}

export function saveOwnNotifications(choice: NotificationChoice): Promise<OwnNotifications> {
	return apiRequest<OwnNotifications>('/me/notifications', { method: 'PUT', json: choice });
}

/** Send the own weekly summary now, to try it out. */
export function sendOwnSummary(): Promise<SummaryResult> {
	return apiRequest<SummaryResult>('/me/notifications/summary', { method: 'POST' });
}

export function addDevice(device: NewDevice): Promise<Device> {
	return apiRequest<Device>('/me/push-subscriptions', { method: 'POST', json: device });
}

/** Sign off the browser that asks; it knows its own endpoint. */
export function removeThisDevice(endpoint: string): Promise<void> {
	return apiRequest<void>('/me/push-subscriptions/remove', {
		method: 'POST',
		json: { endpoint }
	});
}

export function removeDevice(id: number): Promise<void> {
	return apiRequest<void>(`/me/push-subscriptions/${id}`, { method: 'DELETE' });
}

export function testDevices(): Promise<TestResult> {
	return apiRequest<TestResult>('/me/push-subscriptions/test', { method: 'POST' });
}

/** "Notify me" on a request. Volumes switch their series. */
export function setNotifyMe(wishId: number, notify: boolean): Promise<Wish> {
	return apiRequest<Wish>(`/wishes/${wishId}/notify`, { method: 'PUT', json: { notify } });
}
