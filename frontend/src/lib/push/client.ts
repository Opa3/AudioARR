/**
 * Web Push in the page (AP-192): ask for permission, sign this browser up with AudioARR's key
 * and tell the server. The service worker (`src/service-worker/push.ts`) shows the messages.
 */
import { addDevice, removeThisDevice, type NewDevice } from '#lib/api/personal.ts';

export type PushSupport = 'supported' | 'unsupported' | 'needs_install' | 'insecure';

export class PushDeniedError extends Error {
	constructor() {
		super('Notifications are blocked for this site');
	}
}

export class NoServiceWorkerError extends Error {
	constructor() {
		super('No service worker');
	}
}

interface PushEnvironment {
	userAgent: string;
	standalone: boolean;
	secure: boolean;
	hasServiceWorker: boolean;
	hasPushManager: boolean;
}

function environment(): PushEnvironment | null {
	if (typeof window === 'undefined') return null;
	return {
		userAgent: navigator.userAgent,
		standalone:
			window.matchMedia?.('(display-mode: standalone)').matches ||
			(navigator as Navigator & { standalone?: boolean }).standalone === true,
		secure: window.isSecureContext,
		hasServiceWorker: 'serviceWorker' in navigator,
		hasPushManager: 'PushManager' in window && 'Notification' in window
	};
}

function isIos(userAgent: string): boolean {
	return /iPad|iPhone|iPod/.test(userAgent) || /Macintosh.*Mobile/.test(userAgent);
}

/** Whether this browser can get push, and if not, why. */
export function pushSupport(env: PushEnvironment | null = environment()): PushSupport {
	if (env === null) return 'unsupported';
	if (!env.secure) return 'insecure';
	// iPhone and iPad: only the app added to the home screen gets push.
	if (isIos(env.userAgent) && !env.standalone) return 'needs_install';
	return env.hasServiceWorker && env.hasPushManager ? 'supported' : 'unsupported';
}

/** "Firefox", "Android": the parts for a name like "Firefox on Android". */
export function describeBrowser(userAgent: string): { browser: string; system: string } {
	const browser = /Edg\//.test(userAgent)
		? 'Edge'
		: /Firefox\/|FxiOS/.test(userAgent)
			? 'Firefox'
			: /OPR\//.test(userAgent)
				? 'Opera'
				: /SamsungBrowser/.test(userAgent)
					? 'Samsung Internet'
					: /Chrome\/|CriOS/.test(userAgent)
						? 'Chrome'
						: /Safari\//.test(userAgent)
							? 'Safari'
							: 'Browser';
	const system = /Android/.test(userAgent)
		? 'Android'
		: isIos(userAgent)
			? /iPad/.test(userAgent)
				? 'iPad'
				: 'iPhone'
			: /Windows/.test(userAgent)
				? 'Windows'
				: /Mac OS X|Macintosh/.test(userAgent)
					? 'macOS'
					: /Linux/.test(userAgent)
						? 'Linux'
						: '';
	return { browser, system };
}

/** The base64url key from the server as bytes for `applicationServerKey`. */
export function keyBytes(key: string): Uint8Array<ArrayBuffer> {
	const base64 = key.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (key.length % 4)) % 4);
	const binary = atob(base64);
	const bytes = new Uint8Array(new ArrayBuffer(binary.length));
	for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
	return bytes;
}

function sameKey(subscription: PushSubscription, key: string): boolean {
	const own = subscription.options.applicationServerKey;
	if (!own) return false;
	const expected = keyBytes(key);
	const actual = new Uint8Array(own);
	return (
		actual.length === expected.length && actual.every((byte, index) => byte === expected[index])
	);
}

async function registration(timeoutMs = 10_000): Promise<ServiceWorkerRegistration> {
	const timeout = new Promise<never>((_, reject) =>
		setTimeout(() => reject(new NoServiceWorkerError()), timeoutMs)
	);
	return Promise.race([navigator.serviceWorker.ready, timeout]);
}

/** This browser's push subscription, if it has one. */
export async function currentSubscription(): Promise<PushSubscription | null> {
	if (pushSupport() !== 'supported') return null;
	const found = await navigator.serviceWorker.getRegistration();
	return found ? found.pushManager.getSubscription() : null;
}

function deviceOf(subscription: PushSubscription, name: string, language: 'de' | 'en'): NewDevice {
	const json = subscription.toJSON();
	return {
		endpoint: subscription.endpoint,
		keys: { p256dh: json.keys?.p256dh ?? '', auth: json.keys?.auth ?? '' },
		device: name,
		language
	};
}

/**
 * Ask for permission, sign up with AudioARR's key and tell the server. A subscription made
 * with another key (an older installation) is replaced. Returns the endpoint.
 */
export async function enablePush(
	publicKey: string,
	name: string,
	language: 'de' | 'en'
): Promise<string> {
	const permission = await Notification.requestPermission();
	if (permission !== 'granted') throw new PushDeniedError();
	const worker = await registration();
	let subscription = await worker.pushManager.getSubscription();
	if (subscription && !sameKey(subscription, publicKey)) {
		await subscription.unsubscribe();
		subscription = null;
	}
	subscription ??= await worker.pushManager.subscribe({
		userVisibleOnly: true,
		applicationServerKey: keyBytes(publicKey)
	});
	await addDevice(deviceOf(subscription, name, language));
	return subscription.endpoint;
}

/** Sign this browser off, at the server and at the push service. */
export async function disablePush(): Promise<void> {
	const subscription = await currentSubscription();
	if (!subscription) return;
	await removeThisDevice(subscription.endpoint);
	await subscription.unsubscribe();
}

/**
 * Tell the server this browser's subscription again, if it has one and permission is still
 * granted. Push services change subscriptions now and then; calling this on start keeps the
 * server up to date. Never asks for permission.
 */
export async function syncPush(name: string, language: 'de' | 'en'): Promise<void> {
	if (pushSupport() !== 'supported' || Notification.permission !== 'granted') return;
	const subscription = await currentSubscription();
	if (subscription) await addDevice(deviceOf(subscription, name, language));
}
