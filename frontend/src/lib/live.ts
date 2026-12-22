/**
 * Live events from `/api/v1/events` (Server-Sent Events, docs/oberflaeche.md#live-aktualisierung).
 *
 * One connection per browser tab, opened while at least one page listens and closed when the
 * last one stops. The browser reconnects by itself and the server then sends what was missed.
 * Pages reload their data when a matching event arrives, instead of asking every few seconds.
 */
import { API_BASE } from './api/client';

export interface LiveEvent {
	/** History ID. */
	id: number;
	occurred_at: string;
	/** Dotted name such as `wish.created` or `import.completed`. */
	event_type: string;
	wish_id: number | null;
	/** The fields below come only for admins. */
	actor?: string;
	message?: string | null;
	data?: Record<string, unknown>;
	book_id?: number | null;
	series_id?: number | null;
	download_id?: number | null;
	import_job_id?: number | null;
}

/** `null`: the connection missed too much, reload everything that is shown. */
export type LiveHandler = (event: LiveEvent | null) => void;

interface Source {
	addEventListener(type: string, listener: (message: MessageEvent<string>) => void): void;
	close(): void;
}

export type SourceFactory = (url: string) => Source;

const browserSource: SourceFactory = (url) => new EventSource(url);

export class LiveConnection {
	#source: Source | null = null;
	#handlers = new Set<LiveHandler>();
	readonly #create: SourceFactory | null;

	constructor(
		create: SourceFactory | null = typeof EventSource === 'undefined' ? null : browserSource
	) {
		this.#create = create;
	}

	get open(): boolean {
		return this.#source !== null;
	}

	/** Listen until the returned function is called. */
	subscribe(handler: LiveHandler): () => void {
		this.#handlers.add(handler);
		this.#connect();
		return () => {
			this.#handlers.delete(handler);
			if (this.#handlers.size === 0) this.#disconnect();
		};
	}

	#connect(): void {
		if (this.#source || !this.#create) return;
		const source = this.#create(`${API_BASE}/events`);
		source.addEventListener('history', (message) => {
			let event: LiveEvent;
			try {
				event = JSON.parse(message.data) as LiveEvent;
			} catch {
				return;
			}
			this.#emit(event);
		});
		source.addEventListener('reset', () => this.#emit(null));
		this.#source = source;
	}

	#disconnect(): void {
		this.#source?.close();
		this.#source = null;
	}

	#emit(event: LiveEvent | null): void {
		for (const handler of [...this.#handlers]) handler(event);
	}
}

export const live = new LiveConnection();

/** `kinds` holds full names (`wish.created`) or prefixes ending in a dot (`download.`). */
export function matches(eventType: string, kinds: readonly string[]): boolean {
	return kinds.some((kind) =>
		kind.endsWith('.') ? eventType.startsWith(kind) : eventType === kind
	);
}

export interface ReloadOptions {
	/** Event types or prefixes; leave out for every event. */
	kinds?: readonly string[];
	/** Only events this returns true for. */
	filter?: (event: LiveEvent) => boolean;
	/** Several events in a row cause one reload after this many milliseconds. */
	delay?: number;
	connection?: LiveConnection;
}

/**
 * Calls `reload` when a matching event arrives (and after a reset). Returns the function that
 * stops listening, so it fits `$effect(() => reloadOnLive(load, {...}))`.
 */
export function reloadOnLive(reload: () => void, options: ReloadOptions = {}): () => void {
	const { kinds, filter, delay = 300, connection = live } = options;
	let timer: ReturnType<typeof setTimeout> | null = null;
	const stop = connection.subscribe((event) => {
		if (event && kinds && !matches(event.event_type, kinds)) return;
		if (event && filter && !filter(event)) return;
		if (timer !== null) return;
		timer = setTimeout(() => {
			timer = null;
			reload();
		}, delay);
	});
	return () => {
		if (timer !== null) clearTimeout(timer);
		stop();
	};
}
