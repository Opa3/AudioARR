import { describe, expect, it } from 'vitest';
import { installPush } from './push';

type Handler = (event: unknown) => void;

function fakeWorker(windows: { url: string; focused: boolean }[] = []) {
	const handlers = new Map<string, Handler>();
	const shown: { title: string; options: NotificationOptions }[] = [];
	const opened: string[] = [];
	const worker = {
		location: { origin: 'https://audioarr.example.org' },
		addEventListener: (type: string, handler: Handler) => handlers.set(type, handler),
		registration: {
			showNotification: async (title: string, options: NotificationOptions) => {
				shown.push({ title, options });
			}
		},
		clients: {
			matchAll: async () =>
				windows.map((window) => ({
					url: window.url,
					focus: async () => {
						window.focused = true;
					}
				})),
			openWindow: async (url: string) => {
				opened.push(url);
			}
		}
	};
	installPush(worker as unknown as ServiceWorkerGlobalScope);
	async function fire(type: string, event: Record<string, unknown>): Promise<void> {
		let pending: Promise<unknown> = Promise.resolve();
		handlers.get(type)?.({
			...event,
			waitUntil: (promise: Promise<unknown>) => (pending = promise)
		});
		await pending;
	}
	return { fire, shown, opened };
}

function pushData(payload: unknown) {
	return {
		json: () => (typeof payload === 'string' ? JSON.parse(payload) : payload),
		text: () => String(payload)
	};
}

describe('installPush', () => {
	it('shows the message AudioARR sent', async () => {
		const worker = fakeWorker();
		await worker.fire('push', {
			data: pushData({
				title: '„Die Jagd“ ist da',
				body: 'Jetzt hören',
				url: '/wishes/1',
				tag: 'w-1'
			})
		});
		expect(worker.shown).toEqual([
			{
				title: '„Die Jagd“ ist da',
				options: { body: 'Jetzt hören', tag: 'w-1', data: { url: '/wishes/1' } }
			}
		]);
	});

	it('shows plain text and empty messages too', async () => {
		const worker = fakeWorker();
		await worker.fire('push', { data: pushData('not json') });
		await worker.fire('push', { data: null });
		expect(worker.shown.map((entry) => [entry.title, entry.options.body])).toEqual([
			['AudioARR', 'not json'],
			['AudioARR', '']
		]);
	});

	it('opens the page of the message on a click', async () => {
		const worker = fakeWorker();
		let closed = false;
		await worker.fire('notificationclick', {
			notification: { data: { url: '/wishes/7' }, close: () => (closed = true) }
		});
		expect(closed).toBe(true);
		expect(worker.opened).toEqual(['https://audioarr.example.org/wishes/7']);
	});

	it('focuses a window that shows the page already', async () => {
		const windows = [{ url: 'https://audioarr.example.org/wishes/7', focused: false }];
		const worker = fakeWorker(windows);
		await worker.fire('notificationclick', {
			notification: { data: { url: '/wishes/7' }, close: () => undefined }
		});
		expect(windows[0].focused).toBe(true);
		expect(worker.opened).toEqual([]);
	});

	it('never opens foreign pages', async () => {
		const worker = fakeWorker();
		await worker.fire('notificationclick', {
			notification: { data: { url: 'https://evil.example/' }, close: () => undefined }
		});
		expect(worker.opened).toEqual(['https://audioarr.example.org']);
	});
});
