import type { Ebook } from '#lib/api/ebooks.ts';
import { READY_DAYS } from '#lib/mine/groups.ts';
import { ebookStep } from '#lib/shelf/books.ts';

/*
 * The e-books of "Meine Hörbücher" (docs/ebooks.md): what can be read since a few days, what is
 * on its way, and what is older or ended.
 */

export interface MyEbooks {
	/** Finished in the last `READY_DAYS` days, newest first. */
	ready: Ebook[];
	/** Open, newest request first. */
	way: Ebook[];
	/** Finished longer ago, declined or withdrawn, newest first. */
	earlier: Ebook[];
}

/** Since when the e-book can be read; `null` before that. */
export function readableSince(ebook: Pick<Ebook, 'ready_at' | 'done_at'>): string | null {
	return ebook.ready_at ?? ebook.done_at;
}

function lastTime(ebook: Ebook): number {
	return Date.parse(readableSince(ebook) ?? ebook.created_at);
}

export function myEbooks(own: readonly Ebook[], now: number): MyEbooks {
	const since = now - READY_DAYS * 24 * 60 * 60 * 1000;
	const done = own.filter((ebook) => ebook.status === 'done');
	const ended = own.filter((ebook) => ebookStep(ebook.status) === null);
	const newest = (a: Ebook, b: Ebook) => lastTime(b) - lastTime(a);
	return {
		ready: done.filter((ebook) => lastTime(ebook) >= since).sort(newest),
		way: own.filter((ebook) => ebook.status !== 'done' && !ended.includes(ebook)).sort(newest),
		earlier: [...done.filter((ebook) => lastTime(ebook) < since), ...ended].sort(newest)
	};
}
