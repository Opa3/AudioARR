import type { FullCheck, FullCheckBook, FullCheckCode } from '#lib/api/fullCheck.ts';
import type { MessageKey } from '#lib/i18n/translate.ts';

export const codeLabel: Record<FullCheckCode, MessageKey> = {
	wrong_book: 'fullCheck.code.wrong_book',
	unsure: 'fullCheck.code.unsure',
	no_book: 'fullCheck.code.no_book',
	runtime: 'fullCheck.code.runtime',
	language: 'fullCheck.code.language',
	narrator: 'fullCheck.code.narrator',
	abridged: 'fullCheck.code.abridged',
	dramatized: 'fullCheck.code.dramatized',
	position: 'fullCheck.code.position',
	sorting: 'fullCheck.code.sorting',
	chapters: 'fullCheck.code.chapters',
	duplicate: 'fullCheck.code.duplicate'
};

/** Findings that mean the book may not be what the library says; the others are tidying. */
export const seriousCodes: ReadonlySet<FullCheckCode> = new Set<FullCheckCode>([
	'wrong_book',
	'runtime',
	'language',
	'abridged',
	'dramatized'
]);

/** What a run of all books would cost, and whether the daily limit stops it for a while. */
export function estimate(check: FullCheck): { tokens: number; waits: boolean } {
	const tokens = check.books * check.tokens_per_check;
	const room =
		check.max_tokens_per_day === null ? Infinity : check.max_tokens_per_day - check.tokens_24h;
	return { tokens, waits: tokens > room };
}

export type Filter = FullCheckCode | 'failed' | null;

export function filterBooks(books: readonly FullCheckBook[], filter: Filter): FullCheckBook[] {
	if (filter === null) return [...books];
	if (filter === 'failed') return books.filter((book) => book.error !== null);
	return books.filter((book) => book.findings.some((finding) => finding.code === filter));
}

export type Destination = 'sorting' | 'chapters' | 'duplicates' | 'unmatched';

const destinations: Partial<Record<FullCheckCode, Destination>> = {
	sorting: 'sorting',
	chapters: 'chapters',
	duplicate: 'duplicates',
	no_book: 'unmatched'
};

/** The pages where what stands out about a book is put right. What the model found is
 * handled on the card itself. */
export function destinationsOf(book: FullCheckBook): Destination[] {
	return [...new Set(book.findings.flatMap((finding) => destinations[finding.code] ?? []))];
}

/** The model has something to show for this book. */
export function hasAdvice(book: FullCheckBook): boolean {
	return (
		book.error !== null ||
		book.findings.some((finding) => !['sorting', 'chapters', 'duplicate'].includes(finding.code))
	);
}
