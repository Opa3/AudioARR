import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveConnection, matches, reloadOnLive, type SourceFactory } from './live';

class FakeSource {
	listeners = new Map<string, (message: MessageEvent<string>) => void>();
	closed = false;
	constructor(readonly url: string) {}
	addEventListener(type: string, listener: (message: MessageEvent<string>) => void): void {
		this.listeners.set(type, listener);
	}
	close(): void {
		this.closed = true;
	}
	fire(type: string, data: unknown): void {
		this.listeners.get(type)?.({ data: JSON.stringify(data) } as MessageEvent<string>);
	}
}

function connection(): { live: LiveConnection; sources: FakeSource[] } {
	const sources: FakeSource[] = [];
	const create: SourceFactory = (url) => {
		const source = new FakeSource(url);
		sources.push(source);
		return source;
	};
	return { live: new LiveConnection(create), sources };
}

const event = (id: number, event_type: string, wish_id: number | null = null) => ({
	id,
	occurred_at: '2026-11-18T17:00:00Z',
	event_type,
	wish_id
});

describe('matches', () => {
	it('takes full names and prefixes', () => {
		expect(matches('wish.created', ['wish.'])).toBe(true);
		expect(matches('wish.created', ['wish.created'])).toBe(true);
		expect(matches('wish.created', ['wish'])).toBe(false);
		expect(matches('import.failed', ['wish.', 'download.'])).toBe(false);
	});
});

describe('LiveConnection', () => {
	it('opens one stream for all listeners and closes it after the last', () => {
		const { live, sources } = connection();
		const stopA = live.subscribe(() => {});
		const stopB = live.subscribe(() => {});
		expect(sources).toHaveLength(1);
		expect(sources[0].url).toBe('/api/v1/events');
		stopA();
		expect(sources[0].closed).toBe(false);
		stopB();
		expect(sources[0].closed).toBe(true);
		expect(live.open).toBe(false);
	});

	it('hands events and resets to every listener', () => {
		const { live, sources } = connection();
		const seen: unknown[] = [];
		live.subscribe((item) => seen.push(item));
		sources[0].fire('history', event(7, 'import.completed', 3));
		sources[0].fire('reset', {});
		expect(seen).toEqual([event(7, 'import.completed', 3), null]);
	});
});

describe('reloadOnLive', () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});
	afterEach(() => {
		vi.useRealTimers();
	});

	it('reloads once for a burst of matching events', () => {
		const { live, sources } = connection();
		const reload = vi.fn();
		const stop = reloadOnLive(reload, { kinds: ['wish.'], connection: live, delay: 100 });
		sources[0].fire('history', event(1, 'wish.created'));
		sources[0].fire('history', event(2, 'wish.approved'));
		sources[0].fire('history', event(3, 'download.completed'));
		vi.advanceTimersByTime(100);
		expect(reload).toHaveBeenCalledTimes(1);
		stop();
	});

	it('filters, and always reloads after a reset', () => {
		const { live, sources } = connection();
		const reload = vi.fn();
		reloadOnLive(reload, { filter: (item) => item.wish_id === 5, connection: live, delay: 0 });
		sources[0].fire('history', event(1, 'import.completed', 4));
		vi.runAllTimers();
		expect(reload).not.toHaveBeenCalled();
		sources[0].fire('reset', {});
		vi.runAllTimers();
		expect(reload).toHaveBeenCalledTimes(1);
	});

	it('stops listening', () => {
		const { live, sources } = connection();
		const reload = vi.fn();
		const stop = reloadOnLive(reload, { connection: live, delay: 0 });
		stop();
		expect(sources[0].closed).toBe(true);
	});
});
