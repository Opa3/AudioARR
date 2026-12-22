import { ApiError } from '#lib/api/client.ts';
import { problemOf } from '#lib/api/problems.ts';
import type { MessageKey, Params } from '#lib/i18n/translate.ts';
import {
	NoServiceWorkerError,
	PushDeniedError,
	describeBrowser,
	type PushSupport
} from './client.ts';

/*
 * Push on this device in words, for the page of the own notifications and the switch in the
 * profile of the request app.
 */

type Translate = (key: MessageKey, params?: Params) => string;

/** Why this browser cannot get push messages. */
export const pushSupportText: Record<Exclude<PushSupport, 'supported'>, MessageKey> = {
	unsupported: 'personal.push.unsupported',
	insecure: 'personal.push.insecure',
	needs_install: 'personal.push.needsInstall'
};

/**
 * The same in the profile of the request app, for people who cannot change the browser or the
 * server: no HTTPS, no service worker, what they can do if anything.
 */
export const portalPushSupportText: Record<Exclude<PushSupport, 'supported'>, MessageKey> = {
	unsupported: 'portal.push.unavailable',
	insecure: 'portal.push.unavailable',
	needs_install: 'portal.push.needsInstall'
};

/** The name of this device in the list of devices: its browser, and on which system. */
export function deviceName(userAgent: string, t: Translate): string {
	const { browser, system } = describeBrowser(userAgent);
	return system ? t('personal.deviceName', { browser, system }) : browser;
}

/** Why push could not be switched on or off. */
export function pushProblem(cause: unknown, t: Translate): string {
	if (cause instanceof PushDeniedError) return t('personal.push.denied');
	if (cause instanceof NoServiceWorkerError) return t('personal.push.noWorker');
	if (cause instanceof ApiError) return problemOf(cause).message ?? t('error.network');
	// The browser or its push service refused (e.g. "push service not available").
	return t('personal.push.failed', { message: String(cause) });
}

/** The same in the words of the request app: what to do, never what failed inside. */
export function portalPushProblem(cause: unknown, t: Translate): string {
	if (cause instanceof PushDeniedError) return t('portal.push.denied');
	if (cause instanceof NoServiceWorkerError) return t('portal.push.reload');
	return t('portal.push.failed');
}
