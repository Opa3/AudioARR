import type { CatalogHit, WishStatus } from '#lib/api/catalog.ts';
import type { Ebook, EbookStatus } from '#lib/api/ebooks.ts';

/*
 * The arithmetic of the bookshelf (docs/portal.md): how a spine looks, how many fit a shelf,
 * and how far a request has come.
 */

export type Media = 'audio' | 'ebook';

/** How many flat spine colours `routes/layout.css` has (`--spine-1` …), for books without a cover. */
export const SPINE_COLOURS = 8;
/** Pixels between two books. */
export const GAP = 5;

function hash(text: string): number {
	let value = 2166136261;
	for (let index = 0; index < text.length; index++) {
		value ^= text.charCodeAt(index);
		value = Math.imul(value, 16777619);
	}
	return value >>> 0;
}

/** The measures of the books on a shelf, in pixels. */
export interface Measures {
	/** Width of a book that faces out, with the edge of its spine. */
	front: number;
	/** How much of its spine still shows then. */
	edge: number;
	/** The thinnest and the thickest spine. */
	spine: readonly [number, number];
	/** The lowest and the tallest spine. */
	height: readonly [number, number];
}

/** Below this width the shelf has the measures of a phone. */
const NARROW = 560;

export function isNarrow(width: number): boolean {
	return width < NARROW;
}

/** An upright cover is this much taller than wide. */
const UPRIGHT = 1.5;

/**
 * The measures for a shelf with `width` pixels for its books. The covers of audiobooks are
 * square, those of e-books upright: as tall as the tallest spine.
 */
export function measuresFor(width: number, media: Media = 'audio'): Measures {
	const measures: Measures = isNarrow(width)
		? {
				front: Math.min(150, Math.floor(width * 0.42)),
				edge: 5,
				spine: [34, 45],
				height: [158, 196]
			}
		: { front: 222, edge: 6, spine: [36, 50], height: [204, 268] };
	if (media === 'audio') return measures;
	const front = Math.round(measures.height[1] / UPRIGHT) + measures.edge;
	return { ...measures, front: Math.min(measures.front, front) };
}

export interface Spine {
	/** 1 to `SPINE_COLOURS`. */
	colour: number;
	width: number;
	height: number;
}

/** Books of this many minutes and fewer are the thinnest, of this many and more the thickest. */
const THICKNESS = [240, 1440] as const;

/**
 * The spine of a book: the longer the book, the thicker. The rest follows from its ASIN, so it
 * looks the same on every shelf.
 */
export function spineOf(
	book: Pick<CatalogHit, 'asin' | 'runtime_minutes'>,
	{ spine, height }: Measures
): Spine {
	const value = hash(book.asin);
	const [thin, thick] = THICKNESS;
	const share =
		book.runtime_minutes === null
			? ((value >>> 8) % 100) / 99
			: Math.min(1, Math.max(0, (book.runtime_minutes - thin) / (thick - thin)));
	return {
		colour: (value % SPINE_COLOURS) + 1,
		width: Math.round(spine[0] + share * (spine[1] - spine[0])),
		height: height[0] + ((value >>> 16) % (height[1] - height[0] + 1))
	};
}

/** What a letter takes on a spine, in pixels. */
const LETTER = { title: 7, author: 7.5 } as const;
/** The lines at the head of a spine and the air between its parts. */
const SPINE_AIR = 30;

/**
 * How title and author share a spine: the title comes first, the author stands below it where
 * both fit in one line, and the letters are smaller when the title is long or one of its words
 * is. An estimate by the number of letters; a title that turns out longer takes another line.
 */
export function wordsOf(
	title: string,
	author: string,
	{ width, height }: Spine
): { author: boolean; small: boolean } {
	const room = height - SPINE_AIR - width;
	const line = title.length * LETTER.title;
	const longest = Math.max(...title.split(/[\s-]+/).map((word) => word.length));
	return {
		author: line + 8 + author.length * LETTER.author <= room,
		small: line > room * 1.6 || longest * LETTER.title > room
	};
}

/** One book in this many pixels faces out on a full shelf. */
const FRONT_EVERY = 470;

/** How many books a full shelf holds: some with the cover to the front, the others beside them. */
export function perShelf(width: number, { front, spine }: Measures): number {
	const fronts = Math.max(1, Math.round(width / FRONT_EVERY));
	const rest = width + GAP - fronts * (front + GAP);
	return fronts + Math.max(2, Math.floor(rest / (spine[1] + GAP)));
}

/** How many of `count` books on one shelf can face out: as many as fit, at least one. */
export function frontsOf(count: number, width: number, { front, spine }: Measures): number {
	const spare = width + GAP - count * (spine[1] + GAP);
	return Math.min(count, Math.max(1, Math.floor(spare / (front - spine[1]))));
}

/** How many shelves `count` books fill. */
export function shelfCount(count: number, size: number): number {
	return Math.max(1, Math.ceil(count / size));
}

/** The books on shelf `page` (from 0). */
export function shelfOf<T>(books: readonly T[], page: number, size: number): T[] {
	return books.slice(page * size, (page + 1) * size);
}

/**
 * The books of one shelf in `fronts` groups of neighbours, about equally many in each. One book
 * of every group faces out, so the shelf stays full whichever it is.
 */
export function groupsOf<T>(books: readonly T[], fronts: number): T[][] {
	const groups: T[][] = [];
	let from = 0;
	for (let left = Math.min(fronts, books.length); left > 0; left--) {
		const size = Math.ceil((books.length - from) / left);
		groups.push(books.slice(from, from + size));
		from += size;
	}
	return groups;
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
