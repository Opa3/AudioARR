import type { CatalogHit, WishStatus } from '#lib/api/catalog.ts';
import type { Ebook, EbookStatus } from '#lib/api/ebooks.ts';

/*
 * The arithmetic of the bookshelf (docs/portal.md): how a spine looks, how many fit a shelf,
 * and how far a request has come.
 */

export type Media = 'audio' | 'ebook';

/** How many flat spine colours `routes/layout.css` has (`--spine-1` …). */
export const SPINE_COLOURS = 8;
/** Spines are this wide at least and at most, in pixels; a shelf counts with the widest. */
export const SPINE_WIDTH = { min: 36, max: 52 } as const;
export const SPINE_GAP = 4;

function hash(text: string): number {
	let value = 2166136261;
	for (let index = 0; index < text.length; index++) {
		value ^= text.charCodeAt(index);
		value = Math.imul(value, 16777619);
	}
	return value >>> 0;
}

export interface Spine {
	/** 1 to `SPINE_COLOURS`. */
	colour: number;
	/** Pixels. */
	width: number;
	/** Share of the shelf's height, 0.78 to 1. */
	height: number;
}

/** The same book looks the same on every shelf: all of it follows from its `key`. */
export function spineOf(key: string): Spine {
	const value = hash(key);
	const span = SPINE_WIDTH.max - SPINE_WIDTH.min + 1;
	return {
		colour: (value % SPINE_COLOURS) + 1,
		width: SPINE_WIDTH.min + ((value >>> 8) % span),
		height: (78 + ((value >>> 16) % 23)) / 100
	};
}

/** How many spines stand beside a cover of `cover` pixels on a shelf of `width` pixels. */
export function spinesPerShelf(width: number, cover: number): number {
	const room = width - cover - SPINE_GAP * 3;
	return Math.max(3, Math.floor(room / (SPINE_WIDTH.max + SPINE_GAP)));
}

/** How many shelves `count` books fill when each holds the face-out cover and `spines`. */
export function shelfCount(count: number, spines: number): number {
	return Math.max(1, Math.ceil(count / (spines + 1)));
}

/** The books on shelf `page` (from 0): the first faces out, the others show their spine. */
export function shelfOf<T>(books: readonly T[], page: number, spines: number): T[] {
	const from = page * (spines + 1);
	return books.slice(from, from + spines + 1);
}

/** The surname for the foot of a spine. */
export function surname(author: string): string {
	const words = author.trim().split(/\s+/);
	return words[words.length - 1] ?? '';
}

/** The steps a request goes through, as the progress cards show them. */
export const STEPS = [
	'shelf.step.ask',
	'shelf.step.load',
	'shelf.step.file',
	'shelf.step.ready'
] as const;

/** At which step (0 to 3) an audiobook request is; null once it ended without the book. */
export function wishStep(status: WishStatus): number | null {
	switch (status) {
		case 'downloading':
			return 1;
		case 'importing':
		case 'converting':
		case 'needs_attention':
			return 2;
		case 'fulfilled':
			return 3;
		case 'rejected':
		case 'cancelled':
			return null;
		default:
			return 0;
	}
}

/** The same for an e-book request. */
export function ebookStep(status: EbookStatus): number | null {
	switch (status) {
		case 'downloading':
			return 1;
		// Loaded, but it could not be filed yet: someone has to look.
		case 'failed':
			return 2;
		case 'done':
			return 3;
		case 'rejected':
		case 'cancelled':
			return null;
		default:
			return 0;
	}
}

/** The e-book request of a catalog hit that still counts: by ASIN, the newest first. */
export function ebookOf(hit: Pick<CatalogHit, 'asin'>, own: readonly Ebook[]): Ebook | null {
	return (
		own.find(
			(ebook) =>
				ebook.asin === hit.asin && ebook.status !== 'cancelled' && ebook.status !== 'rejected'
		) ?? null
	);
}

/** Finished e-books stay with the progress cards for this long. */
export const DONE_SHOWN_MS = 7 * 24 * 60 * 60 * 1000;

/** The e-book requests the start page lists: the open ones and what just arrived. */
export function currentEbooks(own: readonly Ebook[], now: number): Ebook[] {
	return own.filter((ebook) => {
		if (ebook.status === 'cancelled') return false;
		if (ebook.status !== 'done' && ebook.status !== 'rejected') return true;
		const since = Date.parse(ebook.done_at ?? ebook.created_at);
		return now - since < DONE_SHOWN_MS;
	});
}
