/**
 * Web Push in the service worker (AP-192): show the message AudioARR sent and open its page on
 * a click. The payload is JSON from `backend/src/audioarr/integrations/notify/webpush.py`
 * (`PushMessage`): title, body, url, tag.
 */

interface PushPayload {
	title?: string;
	body?: string;
	url?: string;
	tag?: string;
}

function readPayload(data: PushMessageData | null): PushPayload {
	if (!data) return {};
	try {
		const parsed: unknown = data.json();
		return typeof parsed === 'object' && parsed !== null ? (parsed as PushPayload) : {};
	} catch {
		return { body: data.text() };
	}
}

async function openPage(worker: ServiceWorkerGlobalScope, url: string): Promise<void> {
	const windows = await worker.clients.matchAll({ type: 'window', includeUncontrolled: true });
	const open = windows.find((client) => client.url === url);
	if (open) {
		await open.focus();
		return;
	}
	await worker.clients.openWindow(url);
}

export function installPush(worker: ServiceWorkerGlobalScope): void {
	worker.addEventListener('push', (event) => {
		const payload = readPayload(event.data);
		event.waitUntil(
			worker.registration.showNotification(payload.title ?? 'AudioARR', {
				body: payload.body ?? '',
				tag: payload.tag,
				data: { url: payload.url ?? '/' }
			})
		);
	});

	worker.addEventListener('notificationclick', (event) => {
		event.notification.close();
		const target = (event.notification.data as { url?: string } | null)?.url ?? '/';
		// Only pages of AudioARR itself: the address comes from the message.
		const url = new URL(target, worker.location.origin);
		const page = url.origin === worker.location.origin ? url.href : worker.location.origin;
		event.waitUntil(openPage(worker, page));
	});
}
